"""수급 기반 단타(1~5일). frame_kr/frame_us 는 일자별 계산(검증 엔진과 공용), score_* 는 마지막 날.
국내: 외국인·기관 동반 순매수 연속일수, 순매수 강도(5일 순매수대금/20일 평균 거래대금), 외인보유율 변화,
      거래량 급증, 종가 위치(고가 근접), 추격 과열 회피.
미국: 투자자별 데이터가 없으므로 거래량·OBV·종가강도 기반 '수급 프록시'."""
import numpy as np
import pandas as pd

import config as C
from indicators import obv
from .levels import plan
from .trend import _run_length


def _plan_cols(out, c, low, atr):
    stop = np.maximum(low, c - 1.2 * atr)
    rp = ((c - stop) / c).clip(0.02, 0.05)     # 손절폭 2~5%
    stop = c * (1 - rp)
    out["entry"], out["stop"] = c, stop
    out["target"] = c + np.maximum(2 * (c - stop), 1.5 * atr)
    out["entry_type"] = "종가/익일 시가"
    out["rr"] = (out["target"] - c) / (c - stop)


def frame_kr(df: pd.DataFrame, fl: pd.DataFrame, buy_cut: float | None = None) -> pd.DataFrame:
    fl = fl.reindex(df.index)
    c, h, l = df["close"], df["high"], df["low"]
    fo, ins = fl["foreign"], fl["inst"]
    has = fo.notna() & ins.notna()
    both = (fo > 0) & (ins > 0)
    combo = (fo.fillna(0) + ins.fillna(0)) > 0
    st_both, st_combo = _run_length(both & has), _run_length(combo & has)
    net_val = (fo.fillna(0) + ins.fillna(0)) * c
    val5 = net_val.rolling(5).sum()
    tv20 = (c * df["volume"]).rolling(20).mean()
    intensity = (val5 / tv20).fillna(0)
    fr = fl["foreign_ratio"].ffill()
    fr_chg = (fr - fr.shift(19)).fillna(0)
    vr = df["volume"] / df["vol20"]
    chg1, chg5 = c.pct_change(), c / c.shift(5) - 1
    pos = ((c - l) / (h - l)).where(h > l, 0.5)

    B = pd.DataFrame(index=df.index)
    B["동반순매수 연속"] = st_both.clip(upper=5) * 5
    B["합산순매수 연속"] = st_combo.clip(upper=5) * 2
    B["순매수 강도"] = (intensity.clip(0, 1) * 20).round(1)
    B["외인보유율↑"] = np.select([fr_chg > 0.5, fr_chg > 0.1], [8, 4], 0)
    B["거래량"] = np.select([(vr >= 1.5) & (vr <= 5), vr > 1.2], [10, 5], 0)
    B["종가강도"] = np.select([pos > 0.7, pos > 0.5], [8, 4], 0)
    B["추세위치"] = 5 * (c > df["ma5"]) + 5 * (c > df["ma20"])
    B["추격과열 회피"] = np.where((chg5 < 0.15) & (chg1 < 0.12), 0, -15)
    S = pd.DataFrame(index=df.index)
    S["동반 순매도"] = _run_length(((fo.fillna(0) + ins.fillna(0)) < 0) & has).clip(upper=4) * 8
    S["5일선 이탈"] = 15 * (c < df["ma5"])
    S["윗꼬리 대량"] = 15 * ((vr > 2) & (pos < 0.35))
    S["RSI 과열"] = 15 * (df["rsi"] > 80)
    S["외인보유율↓"] = 10 * (fr_chg < -0.5)

    out = pd.DataFrame(index=df.index)
    out["buy"], out["sell"] = B.sum(axis=1).clip(0, 100), S.sum(axis=1).clip(0, 100)
    out["streak_both"], out["intensity"], out["fr_chg"], out["vol_ratio"] = st_both, intensity, fr_chg, vr
    out["chg1"], out["chg5"], out["tv20"], out["has_flow"] = chg1, chg5, tv20, has
    out["foreign_val5"] = (fo.fillna(0) * c).rolling(5).sum()
    out["inst_val5"] = (ins.fillna(0) * c).rolling(5).sum()
    _plan_cols(out, c, l, df["atr"])
    out["liquid"] = tv20 >= C.MIN_TRADING_VALUE["KR"]
    cut = buy_cut if buy_cut is not None else 65.0
    ok = has & out["liquid"]
    out["signal"] = np.select([(out["buy"] >= cut) & (out["sell"] < 25) & ok, (out["buy"] >= 50) & (out["sell"] < 35), out["sell"] >= 45],
                              ["매수", "관심", "매도"], "중립")
    out["candidate"] = (out["buy"] >= 50) & (out["sell"] < 35) & ok
    out.attrs["B"], out.attrs["S"] = B, S
    return out


def frame_us(df: pd.DataFrame, rs_pct: pd.Series | None = None, buy_cut: float | None = None) -> pd.DataFrame:
    c, h, l = df["close"], df["high"], df["low"]
    ob = obv(df)
    obv_break = ob >= ob.rolling(60, min_periods=20).max()
    vr = df["volume"] / df["vol20"]
    up_days = ((c.diff() > 0) & (df["volume"] > df["vol20"])).astype(int).rolling(10).sum()
    dist_days = ((c.diff() < 0) & (df["volume"] > df["vol20"])).astype(int).rolling(10).sum()
    pos = ((c - l) / (h - l)).where(h > l, 0.5)
    chg5 = c / c.shift(5) - 1
    rs = (rs_pct if rs_pct is not None else pd.Series(50.0, index=df.index)).reindex(df.index).fillna(50)
    B = pd.DataFrame(index=df.index)
    B["OBV 신고점"] = 18 * obv_break
    B["거래량 급증"] = np.select([(vr >= 1.8) & (vr <= 6), vr > 1.3], [18, 9], 0)
    B["매집일(상승+대량)"] = up_days.clip(upper=5) * 4
    B["종가강도"] = np.select([pos > 0.75, pos > 0.5], [12, 6], 0)
    B["추세위치"] = 7 * (c > df["ma5"]) + 7 * (c > df["ma20"])
    B["상대강도"] = (10 * rs / 100).round(1)
    B["추격과열 회피"] = np.where(chg5 < 0.15, 0, -15)
    S = pd.DataFrame(index=df.index)
    S["분산일(하락+대량)"] = dist_days.clip(upper=5) * 7
    S["5일선 이탈"] = 15 * (c < df["ma5"])
    S["윗꼬리 대량"] = 15 * ((vr > 2) & (pos < 0.35))
    S["RSI 과열"] = 15 * (df["rsi"] > 80)
    out = pd.DataFrame(index=df.index)
    out["buy"], out["sell"] = B.sum(axis=1).clip(0, 100), S.sum(axis=1).clip(0, 100)
    out["vol_ratio"], out["chg5"], out["up_days"], out["obv_break"] = vr, chg5, up_days, obv_break
    tv20 = (c * df["volume"]).rolling(20).mean()
    out["tv20"], out["dollar_vol"] = tv20, c * df["volume"]
    _plan_cols(out, c, l, df["atr"])
    out["liquid"] = tv20 >= C.MIN_TRADING_VALUE["US"]
    cut = buy_cut if buy_cut is not None else 65.0
    out["signal"] = np.select([(out["buy"] >= cut) & (out["sell"] < 25) & out["liquid"], (out["buy"] >= 50) & (out["sell"] < 35), out["sell"] >= 45],
                              ["매수", "관심", "매도"], "중립")
    out["candidate"] = (out["buy"] >= 50) & (out["sell"] < 35) & out["liquid"]
    out.attrs["B"], out.attrs["S"] = B, S
    return out


def _finish(ctx, fr, market, extra, tags):
    r = fr.iloc[-1]
    if not r["liquid"]:
        tags.append("유동성 부족")
    p = plan(market, float(r["entry"]), float(r["stop"]), float(r["target"]), "종가/익일 시가", "1~5일", max_risk=0.05, min_risk=0.02)
    return {"buy": round(float(r["buy"]), 1), "sell": round(float(r["sell"]), 1), "signal": str(r["signal"]), "tags": tags,
            "vol_ratio": float(r["vol_ratio"]) if r["vol_ratio"] == r["vol_ratio"] else None, "tv20": float(r["tv20"]),
            "buy_break": {k: float(v) for k, v in fr.attrs["B"].iloc[-1].items()},
            "sell_break": {k: float(v) for k, v in fr.attrs["S"].iloc[-1].items()}, **extra, **p}


def score_kr(ctx: dict, buy_cut: float | None = None) -> dict | None:
    fl, df = ctx.get("flows"), ctx["df"]
    if fl is None or len(fl) < 10 or len(df) < 30:
        return None
    fr = frame_kr(df, fl, buy_cut)
    r = fr.iloc[-1]
    if not r["has_flow"]:
        return None
    tags = []
    if r["streak_both"] >= 3: tags.append(f"외인·기관 {int(r['streak_both'])}일 동반매수")
    if r["intensity"] > 0.5: tags.append(f"순매수강도 {r['intensity']:.2f}")
    if r["vol_ratio"] > 2: tags.append(f"거래량 {r['vol_ratio']:.1f}배")
    extra = {"streak_both": int(r["streak_both"]), "intensity": float(r["intensity"]), "foreign_val5": float(r["foreign_val5"]),
             "inst_val5": float(r["inst_val5"]), "foreign_ratio_chg": float(r["fr_chg"]), "chg1": float(r["chg1"]), "chg5": float(r["chg5"])}
    return _finish(ctx, fr, "KR", extra, tags)


def score_us(ctx: dict, buy_cut: float | None = None) -> dict | None:
    df = ctx["df"]
    if len(df) < 60:
        return None
    fr = frame_us(df, ctx.get("rs_series"), buy_cut)
    r = fr.iloc[-1]
    tags = []
    if r["obv_break"]: tags.append("OBV 신고점")
    if r["vol_ratio"] > 2: tags.append(f"거래량 {r['vol_ratio']:.1f}배")
    if r["up_days"] >= 4: tags.append(f"매집일 {int(r['up_days'])}/10")
    return _finish(ctx, fr, "US", {"dollar_vol": float(r["dollar_vol"]), "chg5": float(r["chg5"])}, tags)
