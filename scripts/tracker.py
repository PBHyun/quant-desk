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
    if True:
        for n, (dt, b) in enumerate(bars.iterrows(), 1):
            o = b["open"] if n > 1 else fill_px
            if b["low"] <= stop:
                s.update(status="손절", exit=float(min(stop, o)), closed=str(dt.date()))
                break
            if b["high"] >= target:
                s.update(status="목표달성", exit=float(max(target, o)), closed=str(dt.date()))
                break
            if n >= MAX_DAYS.get(sig["strategy"], 40):
                s.update(status="만기청산", exit=float(b["close"]), closed=str(dt.date()))
                break
        else:
            s.update(status="보유중", exit=float(bars["close"].iloc[-1]))
    if s.get("exit"):
        s["ret"] = s["exit"] / fill_px - 1
        s["r_mult"] = (s["exit"] - fill_px) / (fill_px - stop) if fill_px > stop else -1.0
    return s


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
        closed = [s for s in rows if s.get("status") in ("손절", "목표달성", "만기청산")]
        wins = [s for s in closed if (s.get("ret") or 0) > 0]
        summary[strat] = {
            "signals": len(rows), "closed": len(closed), "open": sum(s.get("status") in ("대기", "보유중") for s in rows),
            "win_rate": len(wins) / len(closed) if closed else None,
            "avg_ret": float(np.mean([s["ret"] for s in closed])) if closed else None,
            "avg_r": float(np.mean([s["r_mult"] for s in closed])) if closed else None,
        }
    return {"summary": summary, "recent": list(reversed(out))[:300]}
