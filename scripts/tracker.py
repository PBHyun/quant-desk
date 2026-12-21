"""신호 성과 추적: '매수' 신호를 기록하고, 신호 기준 봉 다음 봉부터 진입→목표/손절/만기 판정.
같은 날 고가가 목표, 저가가 손절을 모두 건드리면 보수적으로 손절 처리. 갭은 시가로 체결."""
import os

import numpy as np
import pandas as pd

import config as C
from util import read_json, write_json

LOG = os.path.join(C.STATE_DIR, "signals_log.json")
MAX_DAYS = {"trend": 40, "value": 250, "flow": 5, "oneil": 60}
WAIT_DAYS = 5  # 눌림 대기형 진입은 5거래일 안에 체결 안 되면 미체결


def _eval(sig: dict, df: pd.DataFrame) -> dict:
    """신호 기준 봉(asof) '다음' 봉부터 판정. 현재가형은 다음 봉 시가 체결, 눌림형은 지정가(갭 하락 시 시가) 체결.
    갭으로 손절·목표를 건너뛰면 시가로 청산."""
    d0 = pd.Timestamp(sig.get("asof") or sig["date"])
    after = df[df.index > d0]
    if after.empty:
        return sig
    s = dict(sig)
    entry, stop, target = sig["entry"], sig["stop"], sig["target"]
    fill_i, fill_px = None, None
    if sig["entry_type"] in ("현재가", "종가/익일 시가", "피벗 돌파 매수", "분할매수 1차", "현재가 (확신 시 집중)"):
        fill_i, fill_px = 0, float(after["open"].iloc[0])
    else:
        for i, (dt, b) in enumerate(after.head(WAIT_DAYS).iterrows()):
            if b["low"] <= entry:
                fill_i, fill_px = i, float(min(b["open"], entry))
                break
        if fill_i is None:
            if len(after) >= WAIT_DAYS:
                s.update(status="미체결", closed=str(after.index[WAIT_DAYS - 1].date()))
            return s
    bars = after.iloc[fill_i:]
    s["filled"], s["fill_px"] = str(bars.index[0].date()), round(fill_px, 4)
    if fill_px <= stop:  # 시가가 이미 손절선 아래로 갭 → 진입하지 않음
        s.update(status="진입취소(갭)", closed=s["filled"])
        return s
    res = walk(bars, fill_px, stop, target, sig.get("exit_mode", "fixed"), MAX_DAYS.get(sig["strategy"], 40))
    s.update(res)
    if s.get("exit"):
        s["ret"] = res.get("ret_blend", s["exit"] / fill_px - 1)
        s["r_mult"] = (s["ret"] * fill_px) / (fill_px - stop) if fill_px > stop else -1.0
    return s


TRAIL = {"k": 3.0, "part_r": 2.0, "max_days": 120}


def walk(bars: pd.DataFrame, fill_px: float, stop: float, target: float, mode: str = "fixed", max_days: int = 40) -> dict:
    """체결 이후 청산 판정. bars 첫 봉이 체결 봉.
    fixed: 고정 손절·목표·만기 (기존 방식)
    trail: 2R 도달 시 절반 익절 후 손절을 본전으로, 나머지는 '최고 종가 − 3ATR' 추적 손절, 최대 120일.
           큰 추세를 끝까지 따라가 이익 폭을 키우는 방식 (승률은 낮아질 수 있음)"""
    o, h, l, c = (bars[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    atr = bars["atr"].to_numpy(float) if "atr" in bars else np.full(len(bars), np.nan)
    idx = bars.index
    if mode == "fixed":
        for n in range(len(bars)):
            op = o[n] if n > 0 else fill_px
            if l[n] <= stop:
                return {"status": "손절", "exit": float(min(stop, op)), "closed": str(idx[n].date())}
            if h[n] >= target:
                return {"status": "목표달성", "exit": float(max(target, op)), "closed": str(idx[n].date())}
            if n + 1 >= max_days:
                return {"status": "만기청산", "exit": float(c[n]), "closed": str(idx[n].date())}
        return {"status": "보유중", "exit": float(c[-1])}
    if mode == "ma":
        return walk_ma(bars, fill_px, stop)
    risk = fill_px - stop
    part_px = fill_px + TRAIL["part_r"] * risk
    st, hi, half = stop, fill_px, None
    for n in range(len(bars)):
        op = o[n] if n > 0 else fill_px
        if l[n] <= st:
            px = float(min(st, op))
            ret = (0.5 * (half / fill_px - 1) + 0.5 * (px / fill_px - 1)) if half else px / fill_px - 1
            return {"status": "추적청산" if half or st > stop else "손절", "exit": px, "closed": str(idx[n].date()),
                    "ret_blend": ret, "partial": bool(half)}
        if half is None and h[n] >= part_px:
            half = float(max(part_px, op))
            st = max(st, fill_px)
        hi = max(hi, c[n])
        a = atr[n - 1] if n > 0 and atr[n - 1] == atr[n - 1] else (atr[n] if atr[n] == atr[n] else risk)
        st = max(st, hi - TRAIL["k"] * a)
        if n + 1 >= TRAIL["max_days"]:
            ret = (0.5 * (half / fill_px - 1) + 0.5 * (c[n] / fill_px - 1)) if half else c[n] / fill_px - 1
            return {"status": "만기청산", "exit": float(c[n]), "closed": str(idx[n].date()), "ret_blend": ret, "partial": bool(half)}
    ret = (0.5 * (half / fill_px - 1) + 0.5 * (c[-1] / fill_px - 1)) if half else c[-1] / fill_px - 1
    return {"status": "보유중", "exit": float(c[-1]), "ret_blend": ret, "partial": bool(half)}


MA_EXIT = {"first_ma": "ma20", "first_frac": 0.30, "final_ma": "ma50", "max_days": 250}


def walk_ma(bars: pd.DataFrame, fill_px: float, stop: float) -> dict:
    """이평선 추적 익절 (사용자 결정 2026-12-21): 고정 목표 없음.
    - 초기 손절선(진입 근거 훼손)은 그대로: 장중 저가가 닿으면 전량 손절
    - 종가가 20일선 아래로 처음 마감 → 다음 날 시가에 30% 매도
    - 종가가 50일선 아래로 마감 → 다음 날 시가에 남은 전량 매도
    - 최대 250거래일 (넘으면 종가 청산)
    큰 추세의 꼬리 수익을 자르지 않는 대신, 청산이 늦어 되돌림을 일부 내주는 구조."""
    o, l, c = (bars[k].to_numpy(float) for k in ("open", "low", "close"))
    m1 = bars[MA_EXIT["first_ma"]].to_numpy(float) if MA_EXIT["first_ma"] in bars else np.full(len(bars), np.nan)
    m2 = bars[MA_EXIT["final_ma"]].to_numpy(float) if MA_EXIT["final_ma"] in bars else np.full(len(bars), np.nan)
    idx = bars.index
    f1 = MA_EXIT["first_frac"]
    sold1 = None          # 20일선 이탈로 판 가격
    pend1 = pend2 = False  # 전날 종가 기준 이탈 → 오늘 시가 체결 대기
    for n in range(len(bars)):
        op = o[n] if n > 0 else fill_px
        rest = 1 - f1 if sold1 is not None else 1.0
        if pend2:
            px = float(op)
            ret = (f1 * (sold1 / fill_px - 1) if sold1 is not None else 0) + rest * (px / fill_px - 1)
            return {"status": "추적청산", "exit": px, "closed": str(idx[n].date()), "ret_blend": ret, "partial": sold1 is not None,
                    "exit_reason": "50일선 이탈"}
        if pend1 and sold1 is None:
            sold1 = float(op)
            pend1 = False
            rest = 1 - f1
        if l[n] <= stop:
            px = float(min(stop, op))
            ret = (f1 * (sold1 / fill_px - 1) if sold1 is not None else 0) + rest * (px / fill_px - 1)
            return {"status": "손절" if sold1 is None else "추적청산", "exit": px, "closed": str(idx[n].date()), "ret_blend": ret,
                    "partial": sold1 is not None, "exit_reason": "초기 손절선"}
        if m2[n] == m2[n] and c[n] < m2[n]:
            pend2 = True
        elif sold1 is None and m1[n] == m1[n] and c[n] < m1[n]:
            pend1 = True
        if n + 1 >= MA_EXIT["max_days"]:
            ret = (f1 * (sold1 / fill_px - 1) if sold1 is not None else 0) + rest * (c[n] / fill_px - 1)
            return {"status": "만기청산", "exit": float(c[n]), "closed": str(idx[n].date()), "ret_blend": ret, "partial": sold1 is not None}
    rest = 1 - f1 if sold1 is not None else 1.0
    ret = (f1 * (sold1 / fill_px - 1) if sold1 is not None else 0) + rest * (c[-1] / fill_px - 1)
    return {"status": "보유중", "exit": float(c[-1]), "ret_blend": ret, "partial": sold1 is not None}


def update(new_signals: list[dict], prices: dict, today: str) -> dict:
    log = read_json(LOG, []) or []
    open_keys = {(s["strategy"], s["market"], s["code"]) for s in log if s.get("status") in (None, "대기", "보유중")}
    for s in new_signals:
        k = (s["strategy"], s["market"], s["code"])
        if k in open_keys or not (s.get("entry") and s.get("stop") and s.get("target")):
            continue
        log.append({**s, "date": today, "status": "대기"})
        open_keys.add(k)
    out = []
    for s in log:
        if s.get("status") in ("대기", "보유중", None):
            df = prices.get((s["market"], s["code"]))
            if df is not None:
                s = _eval(s, df)
        out.append(s)
    out = out[-1500:]
    write_json(LOG, out)

    summary = {}
    for strat in sorted({s["strategy"] for s in out}):
        rows = [s for s in out if s["strategy"] == strat]
        closed = [s for s in rows if s.get("status") in ("손절", "목표달성", "만기청산", "추적청산")]
        wins = [s for s in closed if (s.get("ret") or 0) > 0]
        summary[strat] = {
            "signals": len(rows), "closed": len(closed), "open": sum(s.get("status") in ("대기", "보유중") for s in rows),
            "win_rate": len(wins) / len(closed) if closed else None,
            "avg_ret": float(np.mean([s["ret"] for s in closed])) if closed else None,
            "avg_r": float(np.mean([s["r_mult"] for s in closed])) if closed else None,
        }
    return {"summary": summary, "recent": list(reversed(out))[:300]}
