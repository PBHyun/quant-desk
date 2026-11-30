"""신호 성과 추적: '매수' 신호를 기록하고, 이후 일봉으로 진입→목표/손절/만기 결과를 판정.
같은 날 고가가 목표, 저가가 손절을 모두 건드리면 보수적으로 손절 처리."""
import os

import numpy as np
import pandas as pd

import config as C
from util import read_json, write_json

LOG = os.path.join(C.STATE_DIR, "signals_log.json")
MAX_DAYS = {"trend": 40, "value": 250, "flow": 5, "oneil": 60}
WAIT_DAYS = 5  # 눌림 대기형 진입은 5거래일 안에 체결 안 되면 미체결


def _eval(sig: dict, df: pd.DataFrame) -> dict:
    d0 = pd.Timestamp(sig["date"])
    after = df[df.index > d0]
    if after.empty:
        return sig
    s = dict(sig)
    filled_at = d0 if sig["entry_type"] in ("현재가", "종가/익일 시가") else None
    bars = after
    if filled_at is None:
        for i, (dt, b) in enumerate(after.head(WAIT_DAYS).iterrows()):
            if b["low"] <= sig["entry"]:
                filled_at = dt
                bars = after[after.index >= dt]
                break
        if filled_at is None:
            if len(after) >= WAIT_DAYS:
                s.update(status="미체결", closed=str(after.index[WAIT_DAYS - 1].date()))
            return s
    s["filled"] = str(pd.Timestamp(filled_at).date())
    for n, (dt, b) in enumerate(bars.iterrows(), 1):
        if b["low"] <= sig["stop"]:
            s.update(status="손절", exit=sig["stop"], closed=str(dt.date()))
            break
        if b["high"] >= sig["target"]:
            s.update(status="목표달성", exit=sig["target"], closed=str(dt.date()))
            break
        if n >= MAX_DAYS.get(sig["strategy"], 40):
            s.update(status="만기청산", exit=float(b["close"]), closed=str(dt.date()))
            break
    else:
        s.update(status="보유중", exit=float(bars["close"].iloc[-1]))
    if s.get("exit"):
        s["ret"] = s["exit"] / sig["entry"] - 1
        s["r_mult"] = (s["exit"] - sig["entry"]) / (sig["entry"] - sig["stop"])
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
