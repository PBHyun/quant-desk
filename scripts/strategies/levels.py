"""진입가·손절가·목표가 공통 유틸 (국내 호가단위 반올림 포함)."""
import math

import numpy as np


def kr_tick(p: float) -> int:
    # 2023.1 개편 후 코스피·코스닥 공통 호가단위
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if p < lim:
            return t
    return 1000


def rnd(p: float, market: str, mode: str = "near") -> float:
    if p is None or not math.isfinite(p) or p <= 0:
        return np.nan
    if market == "US":
        return round(p, 2)
    t = kr_tick(p)
    f = {"near": round, "down": math.floor, "up": math.ceil}[mode]
    return float(f(p / t) * t)


def plan(market: str, entry: float, stop: float, target: float, entry_type: str, horizon: str,
         max_risk: float = 0.12, min_risk: float = 0.02) -> dict:
    """리스크 폭을 [min_risk, max_risk] 로 제한하고 손익비 계산."""
    if not (entry and stop and target) or entry <= 0:
        return {}
    risk = (entry - stop) / entry
    if risk > max_risk:
        stop = entry * (1 - max_risk)
    elif risk < min_risk:
        stop = entry * (1 - min_risk)
    entry, stop, target = rnd(entry, market), rnd(stop, market, "down"), rnd(target, market, "up")
    rr = (target - entry) / (entry - stop) if entry > stop else np.nan
    return {"entry": entry, "stop": stop, "target": target, "rr": rr,
            "risk_pct": (entry - stop) / entry, "reward_pct": (target - entry) / entry,
            "entry_type": entry_type, "horizon": horizon}


def clamp(x, lo=0.0, hi=100.0):
    return float(max(lo, min(hi, x)))
