"""수급 기반 단타(1~5일).
국내: 외국인·기관 동반 순매수 연속일수, 순매수 강도(5일 순매수대금/20일 평균 거래대금), 외인보유율 변화,
      거래량 급증, 종가 위치(고가 근접), 추격 과열 회피.
미국: 투자자별 데이터가 없으므로 거래량·OBV·종가강도 기반 '수급 프록시'."""
import numpy as np

from indicators import obv, streak
from .levels import clamp, plan


def score_kr(ctx: dict) -> dict | None:
    fl, df = ctx.get("flows"), ctx["df"]
    if fl is None or len(fl) < 10 or len(df) < 30:
        return None
    last = df.iloc[-1]
    c = last["close"]
    fl = fl.tail(40)
    both = (fl["foreign"] > 0) & (fl["inst"] > 0)
    combo = (fl["foreign"] + fl["inst"]) > 0
    st_both, st_combo = streak(both), streak(combo)
    val5 = float(((fl["foreign"] + fl["inst"]).tail(5) * fl["close"].tail(5)).sum())
    tv20 = float((df["close"] * df["volume"]).tail(20).mean()) or np.nan
    intensity = val5 / tv20 if tv20 == tv20 else 0  # 1.0 = 5일간 평소 하루 거래대금만큼 순매수
    f_val5 = float((fl["foreign"].tail(5) * fl["close"].tail(5)).sum())
    i_val5 = float((fl["inst"].tail(5) * fl["close"].tail(5)).sum())
    fr = fl["foreign_ratio"].dropna()
    fr_chg = float(fr.iloc[-1] - fr.iloc[-min(20, len(fr))]) if len(fr) > 1 else 0
    vr = df["volume"].iloc[-1] / last["vol20"] if last["vol20"] else 1
    chg1 = c / df["close"].iloc[-2] - 1
    chg5 = c / df["close"].iloc[-6] - 1
    pos = (c - last["low"]) / (last["high"] - last["low"]) if last["high"] > last["low"] else 0.5

    br = {"동반순매수 연속": min(st_both, 5) * 5, "합산순매수 연속": min(st_combo, 5) * 2,
          "순매수 강도": round(float(np.clip(intensity / 1.0, 0, 1)) * 20, 1),
          "외인보유율↑": 8 if fr_chg > 0.5 else 4 if fr_chg > 0.1 else 0,
          "거래량": 10 if 1.5 <= vr <= 5 else 5 if vr > 1.2 else 0,
          "종가강도": 8 if pos > 0.7 else 4 if pos > 0.5 else 0,
          "추세위치": 5 * (c > last["ma5"]) + 5 * (c > last["ma20"]),
          "추격과열 회피": 0 if chg5 < 0.15 and chg1 < 0.12 else -15}
    buy = clamp(sum(br.values()))

    sell_streak = streak((fl["foreign"] + fl["inst"]) < 0)
    sr = {"동반 순매도": min(sell_streak, 4) * 8, "5일선 이탈": 15 if c < last["ma5"] else 0,
          "윗꼬리 대량": 15 if vr > 2 and pos < 0.35 else 0, "RSI 과열": 15 if last["rsi"] > 80 else 0,
          "외인보유율↓": 10 if fr_chg < -0.5 else 0}
    sell = clamp(sum(sr.values()))
    tags = []
    if st_both >= 3: tags.append(f"외인·기관 {st_both}일 동반매수")
    if intensity > 0.5: tags.append(f"순매수강도 {intensity:.2f}")
    if vr > 2: tags.append(f"거래량 {vr:.1f}배")

    atr = last["atr"]
    entry = c
    stop = max(last["low"], entry - 1.2 * atr)
    target = entry + max(2 * (entry - stop), 1.5 * atr)
    p = plan("KR", entry, stop, target, "종가/익일 시가", "1~5일", max_risk=0.05, min_risk=0.02)
    signal = "매수" if buy >= 65 and sell < 25 else "관심" if buy >= 50 and sell < 35 else "매도" if sell >= 45 else "중립"
    return {"buy": round(buy, 1), "sell": round(sell, 1), "signal": signal, "tags": tags,
            "streak_both": st_both, "intensity": intensity, "foreign_val5": f_val5, "inst_val5": i_val5,
            "foreign_ratio_chg": fr_chg, "vol_ratio": vr, "chg1": chg1, "chg5": chg5,
            "buy_break": br, "sell_break": sr, **p}


def score_us(ctx: dict) -> dict | None:
    df = ctx["df"]
    if len(df) < 60:
        return None
    last = df.iloc[-1]
    c = last["close"]
    ob = obv(df.tail(120))
    obv_break = ob.iloc[-1] >= ob.tail(60).max()
    vr = df["volume"].iloc[-1] / last["vol20"] if last["vol20"] else 1
    up_days = int(((df["close"].diff() > 0) & (df["volume"] > df["vol20"])).tail(10).sum())
    pos = (c - last["low"]) / (last["high"] - last["low"]) if last["high"] > last["low"] else 0.5
    chg5 = c / df["close"].iloc[-6] - 1
    dv = c * df["volume"].iloc[-1]
    br = {"OBV 신고점": 18 if obv_break else 0, "거래량 급증": 18 if 1.8 <= vr <= 6 else 9 if vr > 1.3 else 0,
          "매집일(상승+대량)": min(up_days, 5) * 4, "종가강도": 12 if pos > 0.75 else 6 if pos > 0.5 else 0,
          "추세위치": 7 * (c > last["ma5"]) + 7 * (c > last["ma20"]),
          "상대강도": round(10 * ctx.get("rs_pct", 50) / 100, 1),
          "추격과열 회피": 0 if chg5 < 0.15 else -15}
    buy = clamp(sum(br.values()))
    dist_days = int(((df["close"].diff() < 0) & (df["volume"] > df["vol20"])).tail(10).sum())
    sr = {"분산일(하락+대량)": min(dist_days, 5) * 7, "5일선 이탈": 15 if c < last["ma5"] else 0,
          "윗꼬리 대량": 15 if vr > 2 and pos < 0.35 else 0, "RSI 과열": 15 if last["rsi"] > 80 else 0}
    sell = clamp(sum(sr.values()))
    tags = []
    if obv_break: tags.append("OBV 신고점")
    if vr > 2: tags.append(f"거래량 {vr:.1f}배")
    if up_days >= 4: tags.append(f"매집일 {up_days}/10")
    atr = last["atr"]
    stop = max(last["low"], c - 1.2 * atr)
    p = plan("US", c, stop, c + max(2 * (c - stop), 1.5 * atr), "종가/익일 시가", "1~5일", max_risk=0.05, min_risk=0.02)
    signal = "매수" if buy >= 65 and sell < 25 else "관심" if buy >= 50 and sell < 35 else "매도" if sell >= 45 else "중립"
    return {"buy": round(buy, 1), "sell": round(sell, 1), "signal": signal, "tags": tags, "vol_ratio": vr,
            "dollar_vol": dv, "chg5": chg5, "buy_break": br, "sell_break": sr, **p}
