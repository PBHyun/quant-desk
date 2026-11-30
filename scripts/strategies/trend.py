"""추세추종: 이동평균 5·10·20·60·120 정배열 '진입 구간' 포착.
매수점수 = 정배열 완성도 + 신선도 + 기울기 + 이격 적정성 + RSI + 거래량 + 상대강도 + 신고가 근접
매도점수 = 이평 이탈 + 데드크로스 + 정배열 붕괴 + 과열(RSI·이격·볼린저) + 고점대비 하락"""
import numpy as np

from .levels import clamp, plan


def _aligned(row):
    m = [row["ma5"], row["ma10"], row["ma20"], row["ma60"], row["ma120"]]
    return sum(1 for a, b in zip(m, m[1:]) if a > b)


def score(ctx: dict) -> dict | None:
    df = ctx["df"]
    if len(df) < 130 or np.isnan(df["ma120"].iloc[-1]):
        return None
    last = df.iloc[-1]
    c = last["close"]
    pairs_series = df.tail(60).apply(_aligned, axis=1)
    pairs = int(pairs_series.iloc[-1])
    full = (pairs_series == 4) & (df["close"].tail(60) > df["ma20"].tail(60))
    days = 0
    for v in reversed(full.tolist()):
        if v:
            days += 1
        else:
            break
    near_full = pairs == 3 and last["ma60"] <= last["ma120"] and last["ma60"] / last["ma120"] > 0.985 \
        and df["ma60"].iloc[-1] > df["ma60"].iloc[-6]

    tags, br = [], {}
    br["정배열"] = pairs * 7
    if days and days <= 10:
        br["신선도"] = 16; tags.append(f"정배열 진입 D+{days}")
    elif days and days <= 30:
        br["신선도"] = 8; tags.append(f"정배열 유지 {days}일")
    elif days > 30:
        br["신선도"] = 3; tags.append(f"정배열 장기 {days}일")
    elif near_full:
        br["신선도"] = 10; tags.append("정배열 임박(60↗120)")
    else:
        br["신선도"] = 0
    slope = lambda col, n=5: df[col].iloc[-1] > df[col].iloc[-1 - n]
    br["기울기"] = 5 * slope("ma20") + 5 * slope("ma60") + 4 * slope("ma120", 10)
    gap = c / last["ma20"] - 1
    br["이격"] = 10 if 0 <= gap <= 0.07 else 4 if 0.07 < gap <= 0.12 else -6 if gap > 0.15 else 0
    r = last["rsi"]
    br["RSI"] = 8 if 50 <= r <= 70 else 3 if 70 < r <= 78 else -5 if r > 80 else 0
    vr = df["volume"].tail(5).mean() / last["vol50"] if last["vol50"] else 1
    br["거래량"] = 6 if vr > 1.3 else 3 if vr > 1.1 else 0
    br["상대강도"] = round(12 * ctx.get("rs_pct", 50) / 100, 1)
    hi_gap = c / last["hi52"] - 1 if last["hi52"] else -1
    br["신고가근접"] = 7 if hi_gap > -0.05 else 4 if hi_gap > -0.12 else 0
    if hi_gap > -0.01:
        tags.append("52주 신고가권")
    buy = clamp(sum(br.values()))

    # ---- 매도 점수
    sr = {}
    sr["20일선 이탈"] = 20 if c < last["ma20"] else 0
    sr["60일선 이탈"] = 15 if c < last["ma60"] else 0
    dead = any(df["ma5"].iloc[-i] < df["ma20"].iloc[-i] and df["ma5"].iloc[-i - 1] >= df["ma20"].iloc[-i - 1] for i in range(1, 6))
    sr["5/20 데드크로스"] = 15 if dead else 0
    sr["정배열 붕괴"] = 15 if pairs <= 1 else 6 if pairs == 2 else 0
    sr["RSI 과열/약세"] = 12 if r > 80 else 8 if r < 40 else 0
    sr["이격 과열"] = 12 if gap > 0.15 else 0
    climax = c > last["bb_up"] and df["volume"].iloc[-1] > 3 * last["vol20"] and \
        (last["high"] - c) > 0.5 * (last["high"] - last["low"])
    sr["거래량 클라이맥스"] = 10 if climax else 0
    dd = c / df["close"].tail(20).max() - 1
    sr["단기 고점대비"] = 10 if dd < -0.15 else 5 if dd < -0.08 else 0
    sell = clamp(sum(sr.values()))
    if dead: tags.append("단기 데드크로스")
    if gap > 0.15: tags.append("이격 과열")

    # ---- 매매 계획: 10일선 근처면 현재가, 멀면 10일선 눌림 대기
    atr = last["atr"]
    if c / last["ma10"] - 1 <= 0.03:
        entry, et = c, "현재가"
    else:
        entry, et = max(last["ma10"], c - 1.5 * atr), "10일선 눌림 대기"
    stop = min(last["ma20"] - 0.5 * atr, df["low"].tail(10).min())
    risk = entry - stop
    resist = last["hi52"] if last["hi52"] > entry * 1.05 else np.nan
    target = resist if not np.isnan(resist) else entry + max(2.5 * risk, 3 * atr)
    target = max(target, entry + 1.5 * risk)
    p = plan(ctx["market"], entry, stop, target, et, "2~8주")

    fresh = (0 < days <= 30) or near_full
    signal = "매수" if buy >= 70 and sell < 30 and fresh else "관심" if buy >= 55 and sell < 40 else "매도" if sell >= 50 else "중립"
    return {"buy": round(buy, 1), "sell": round(sell, 1), "signal": signal, "tags": tags,
            "aligned_pairs": pairs, "aligned_days": days, "gap20": gap, "rsi": r, "vol_ratio": vr,
            "buy_break": br, "sell_break": sr, **p}
