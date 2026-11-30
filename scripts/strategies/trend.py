"""추세추종: 이동평균 5·10·20·60·120 정배열 '진입 구간' 포착.
frame(): 전체 기간을 일자별로 계산 (신호 검증 엔진과 실시간이 같은 코드를 사용)
score(): 마지막 날 값 + 점수 근거
매수점수 = 정배열 완성도 + 신선도 + 기울기 + 이격 적정성 + RSI + 거래량 + 상대강도 + 신고가 근접
매도점수 = 이평 이탈 + 데드크로스 + 정배열 붕괴 + 과열(RSI·이격·볼린저) + 고점대비 하락"""
import numpy as np
import pandas as pd

import config as C
from .levels import plan

BUY_PARTS = ["정배열", "신선도", "기울기", "이격", "RSI", "거래량", "상대강도", "신고가근접"]
SELL_PARTS = ["20일선 이탈", "60일선 이탈", "5/20 데드크로스", "정배열 붕괴", "RSI 과열/약세", "이격 과열", "거래량 클라이맥스", "단기 고점대비"]


def _run_length(mask: pd.Series) -> pd.Series:
    """True 가 연속된 일수 (오늘 포함)."""
    m = mask.astype(int)
    return m.groupby((m == 0).cumsum()).cumsum()


def frame(df: pd.DataFrame, rs_pct: pd.Series | None = None, market: str = "KR",
          buy_cut: float | None = None) -> pd.DataFrame:
    c, h, l = df["close"], df["high"], df["low"]
    m5, m10, m20, m60, m120 = (df[f"ma{n}"] for n in (5, 10, 20, 60, 120))
    pairs = (m5 > m10).astype(int) + (m10 > m20) + (m20 > m60) + (m60 > m120)
    full = (pairs == 4) & (c > m20)
    days = _run_length(full)
    near = (pairs == 3) & (m60 <= m120) & (m60 / m120 > 0.985) & (m60 > m60.shift(5))
    rsi, atr = df["rsi"], df["atr"]
    gap = c / m20 - 1
    vr = df["volume"].rolling(5).mean() / df["vol50"]
    rs = rs_pct if rs_pct is not None else pd.Series(50.0, index=df.index)
    rs = rs.reindex(df.index).fillna(50)
    hi_gap = c / df["hi52"] - 1

    B = pd.DataFrame(index=df.index)
    B["정배열"] = pairs * 7
    B["신선도"] = np.select([(days >= 1) & (days <= 10), (days > 10) & (days <= 30), days > 30, near], [16, 8, 3, 10], 0)
    B["기울기"] = 5 * (m20 > m20.shift(5)) + 5 * (m60 > m60.shift(5)) + 4 * (m120 > m120.shift(10))
    B["이격"] = np.select([(gap >= 0) & (gap <= 0.07), (gap > 0.07) & (gap <= 0.12), gap > 0.15], [10, 4, -6], 0)
    B["RSI"] = np.select([(rsi >= 50) & (rsi <= 70), (rsi > 70) & (rsi <= 78), rsi > 80], [8, 3, -5], 0)
    B["거래량"] = np.select([vr > 1.3, vr > 1.1], [6, 3], 0)
    B["상대강도"] = (12 * rs / 100).round(1)
    B["신고가근접"] = np.select([hi_gap > -0.05, hi_gap > -0.12], [7, 4], 0)

    S = pd.DataFrame(index=df.index)
    S["20일선 이탈"] = 20 * (c < m20)
    S["60일선 이탈"] = 15 * (c < m60)
    cross = (m5 < m20) & (m5.shift(1) >= m20.shift(1))
    dead = cross.astype(int).rolling(5, min_periods=1).max() > 0
    S["5/20 데드크로스"] = 15 * dead
    S["정배열 붕괴"] = np.select([pairs <= 1, pairs == 2], [15, 6], 0)
    S["RSI 과열/약세"] = np.select([rsi > 80, rsi < 40], [12, 8], 0)
    S["이격 과열"] = 12 * (gap > 0.15)
    climax = (c > df["bb_up"]) & (df["volume"] > 3 * df["vol20"]) & ((h - c) > 0.5 * (h - l))
    S["거래량 클라이맥스"] = 10 * climax
    dd20 = c / c.rolling(20).max() - 1
    S["단기 고점대비"] = np.select([dd20 < -0.15, dd20 < -0.08], [10, 5], 0)

    out = pd.DataFrame(index=df.index)
    out["buy"] = B.sum(axis=1).clip(0, 100)
    out["sell"] = S.sum(axis=1).clip(0, 100)
    out["pairs"], out["days"], out["near"], out["gap20"], out["rsi"], out["vol_ratio"] = pairs, days, near, gap, rsi, vr
    out["dead"] = dead

    # 매매 계획: 10일선 근처면 현재가, 멀면 10일선 눌림 대기
    near10 = c / m10 - 1 <= 0.03
    entry = np.where(near10, c, np.maximum(m10, c - 1.5 * atr))
    stop = np.minimum(m20 - 0.5 * atr, l.rolling(10).min())
    risk = entry - stop
    hi52 = df["hi52"]
    target = np.where(hi52 > entry * 1.05, hi52, entry + np.maximum(2.5 * risk, 3 * atr))
    target = np.maximum(target, entry + 1.5 * risk)
    rp = ((entry - stop) / entry).clip(0.02, 0.12)       # plan() 과 같은 손절폭 제한 2~12%
    stop = entry * (1 - rp)
    out["entry"], out["stop"], out["target"] = entry, stop, target
    out["entry_type"] = np.where(near10, "현재가", "10일선 눌림 대기")
    out["rr"] = (target - entry) / (entry - stop)

    # 유동성: 20일 평균 거래대금
    tv20 = (c * df["volume"]).rolling(20).mean()
    out["tv20"] = tv20
    liquid = tv20 >= C.MIN_TRADING_VALUE[market]
    out["liquid"] = liquid

    cut = buy_cut if buy_cut is not None else 70.0
    fresh = ((days > 0) & (days <= 30)) | near
    buy_ok = (out["buy"] >= cut) & (out["sell"] < 30) & fresh
    out["signal"] = np.select([buy_ok & liquid, (out["buy"] >= 55) & (out["sell"] < 40), out["sell"] >= 50],
                              ["매수", "관심", "매도"], "중립")
    out["candidate"] = (out["buy"] >= 55) & (out["sell"] < 40) & fresh & liquid   # 검증 엔진용 후보
    out.attrs["B"], out.attrs["S"] = B, S
    return out


def score(ctx: dict, buy_cut: float | None = None) -> dict | None:
    df = ctx["df"]
    if len(df) < 130 or np.isnan(df["ma120"].iloc[-1]):
        return None
    fr = frame(df, ctx.get("rs_series"), ctx["market"], buy_cut)
    r = fr.iloc[-1]
    if ctx.get("rs_series") is None:  # 마지막 날 상대강도 반영
        fr.attrs["B"].iloc[-1, fr.attrs["B"].columns.get_loc("상대강도")] = round(12 * ctx.get("rs_pct", 50) / 100, 1)
        r = r.copy()
        r["buy"] = float(np.clip(fr.attrs["B"].iloc[-1].sum(), 0, 100))
    last = df.iloc[-1]
    tags = []
    d, near = int(r["days"]), bool(r["near"])
    if 1 <= d <= 10: tags.append(f"정배열 진입 D+{d}")
    elif 10 < d <= 30: tags.append(f"정배열 유지 {d}일")
    elif d > 30: tags.append(f"정배열 장기 {d}일")
    elif near: tags.append("정배열 임박(60↗120)")
    if last["hi52"] and last["close"] / last["hi52"] - 1 > -0.01: tags.append("52주 신고가권")
    if r["dead"]: tags.append("단기 데드크로스")
    if r["gap20"] > 0.15: tags.append("이격 과열")
    if not r["liquid"]: tags.append("유동성 부족")
    buy, sell = float(r["buy"]), float(r["sell"])
    cut = buy_cut if buy_cut is not None else 70.0
    fresh = (0 < d <= 30) or near
    signal = "매수" if buy >= cut and sell < 30 and fresh and r["liquid"] else "관심" if buy >= 55 and sell < 40 else "매도" if sell >= 50 else "중립"
    p = plan(ctx["market"], float(r["entry"]), float(r["stop"]), float(r["target"]), r["entry_type"], "2~8주")
    return {"buy": round(buy, 1), "sell": round(sell, 1), "signal": signal, "tags": tags, "buy_cut": cut,
            "aligned_pairs": int(r["pairs"]), "aligned_days": d, "gap20": float(r["gap20"]), "rsi": float(r["rsi"]),
            "vol_ratio": float(r["vol_ratio"]) if r["vol_ratio"] == r["vol_ratio"] else None, "tv20": float(r["tv20"]),
            "buy_break": {k: float(v) for k, v in fr.attrs["B"].iloc[-1].items()},
            "sell_break": {k: float(v) for k, v in fr.attrs["S"].iloc[-1].items()}, **p}
