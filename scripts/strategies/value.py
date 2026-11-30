"""가치투자: 저PER·저PBR·고ROE + 적정가(정당 PBR = ROE / 자기자본비용) 대비 상승여력.
가치함정 방지를 위해 기술적 확인(60일선 회복·RSI 반등)을 가점, 120일선 하락 추세는 감점."""
import numpy as np

import config as C
from .levels import clamp, plan


def fair_value(price, pbr, roe, market):
    """BPS × clip(ROE/COE, 0.3, 4). roe 는 % 단위."""
    if not (pbr and pbr > 0 and roe and roe > 0):
        return np.nan
    bps = price / pbr
    return bps * float(np.clip(roe / 100 / C.COST_OF_EQUITY[market], 0.3, 4.0))


def score(ctx: dict, pct: dict) -> dict | None:
    """pct: 시장 내 백분위 {'per':..., 'pbr':..., 'roe':...} (0~100, 높을수록 '좋음')."""
    f = ctx["fund"]
    per, pbr, roe = f.get("per"), f.get("pbr"), f.get("roe")
    if not (per and per > 0 and roe and roe > 0) or (f.get("mcap") or 0) < C.MIN_MCAP[ctx["market"]]:
        return None
    df = ctx["df"]
    last = df.iloc[-1]
    c = last["close"]
    fv = fair_value(c, pbr, roe, ctx["market"])
    up = fv / c - 1 if fv == fv else np.nan
    br = {"저PER": round(25 * pct["per"] / 100, 1), "저PBR": round(15 * pct["pbr"] / 100, 1),
          "고ROE": round(20 * pct["roe"] / 100, 1),
          "적정가 여력": round(float(np.clip(up / 0.5, 0, 1)) * 20, 1) if up == up else 0}
    extra = 0
    if ctx["market"] == "US":
        eg, de, fcf, mc = f.get("eps_growth"), f.get("de"), f.get("fcf"), f.get("mcap")
        extra += 4 if eg and eg > 0 else 0
        extra += 3 if de is not None and de < 1 else 0
        extra += 3 if fcf and mc and fcf / mc > 0.05 else 0
    else:
        extra += 5 if ctx.get("foreign_ratio_chg", 0) > 0.3 else 0
        extra += 5 if (f.get("roe") or 0) >= 12 else 0
    br["질(재무/수급)"] = extra
    tech = 0
    if c > last["ma60"]:
        tech += 6
    if df["rsi"].tail(10).min() < 35 and last["rsi"] > df["rsi"].iloc[-6]:
        tech += 4
    if c < last["ma120"] and last["ma120"] < df["ma120"].iloc[-20]:
        tech -= 10
    br["기술적 확인"] = tech
    buy = clamp(sum(br.values()))

    sr = {"적정가 초과": 40 if up == up and up < 0 else 15 if up == up and up < 0.1 else 0,
          "고PER": 20 if pct["per"] < 20 else 0,
          "120일선 하락이탈": 20 if c < last["ma120"] and last["ma120"] < df["ma120"].iloc[-20] else 0,
          "RSI 과열": 20 if last["rsi"] > 75 else 0}
    sell = clamp(sum(sr.values()))
    tags = []
    if up == up and up > 0.3: tags.append(f"적정가 +{up * 100:.0f}%")
    if per and per < 8: tags.append("PER<8")
    if pbr and pbr < 0.8: tags.append("PBR<0.8")
    if roe >= 15: tags.append("ROE≥15")
    if tech < 0: tags.append("가치함정 주의")

    atr = last["atr"]
    entry, et = (c, "현재가") if c <= last["ma20"] * 1.05 else (last["ma20"], "20일선 대기")
    stop = max(entry - 2.5 * atr, last["lo52"] * 0.97 if last["lo52"] == last["lo52"] else 0)
    target = fv if fv == fv and fv > entry * 1.05 else entry * 1.15
    target = min(target, entry * 1.6)
    p = plan(ctx["market"], entry, stop, target, et, "3~12개월", max_risk=0.15, min_risk=0.06)
    signal = "매수" if buy >= 65 and sell < 30 else "관심" if buy >= 50 and sell < 40 else "매도" if sell >= 50 else "중립"
    return {"buy": round(buy, 1), "sell": round(sell, 1), "signal": signal, "tags": tags,
            "per": per, "pbr": pbr, "roe": roe, "fair": fv, "upside": up,
            "buy_break": br, "sell_break": sr, **p}
