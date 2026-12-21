"""국내 수급현황 (status_kr) + 예전 수급단타 점수식(frame_kr/score_kr, 참고용으로 남김).
수급현황은 매수·매도 '신호'를 내지 않고, 외국인·기관 순매수/순매도 강도가 큰 종목을 관심 종목으로 보여줌.
국내: 외국인·기관 동반 순매수 연속일수, 순매수 강도(5일 순매수대금/20일 평균 거래대금), 외인보유율 변화,
      순매수대금은 KRX 실제 금액(원)을 쓰고, 없는 날만 순매수량 × 종가로 추정,
      거래량 급증, 종가 위치(고가 근접), 추격 과열 회피.
"""
import numpy as np
import pandas as pd

import config as C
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


def _amt(fl: pd.DataFrame, col: str, qty: pd.Series, c: pd.Series) -> pd.Series:
    """KRX 순매수대금이 있으면 그 값, 없으면 순매수량 × 종가 (예전 캐시·네이버 경로)."""
    est = qty.fillna(0) * c
    if col not in fl:
        return est
    return pd.to_numeric(fl[col], errors="coerce").where(lambda x: x.notna(), est).fillna(0)


def frame_kr(df: pd.DataFrame, fl: pd.DataFrame, buy_cut: float | None = None) -> pd.DataFrame:
    fl = fl.reindex(df.index)
    c, h, l = df["close"], df["high"], df["low"]
    fo, ins = fl["foreign"], fl["inst"]
    has = fo.notna() & ins.notna()
    both = (fo > 0) & (ins > 0)
    combo = (fo.fillna(0) + ins.fillna(0)) > 0
    st_both, st_combo = _run_length(both & has), _run_length(combo & has)
    fo_val = _amt(fl, "foreign_amt", fo, c)     # 외국인 순매수대금(원)
    ins_val = _amt(fl, "inst_amt", ins, c)      # 기관 순매수대금(원)
    net_val = fo_val + ins_val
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
    out["foreign_val5"] = fo_val.rolling(5).sum()
    out["inst_val5"] = ins_val.rolling(5).sum()
    _plan_cols(out, c, l, df["atr"])
    out["liquid"] = tv20 >= C.MIN_TRADING_VALUE["KR"]
    cut = buy_cut if buy_cut is not None else 65.0
    ok = has & out["liquid"]
    out["signal"] = np.select([(out["buy"] >= cut) & (out["sell"] < 25) & ok, (out["buy"] >= 50) & (out["sell"] < 35), out["sell"] >= 45],
                              ["매수", "관심", "매도"], "중립")
    out["candidate"] = (out["buy"] >= 50) & (out["sell"] < 35) & ok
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


def status_kr(ctx: dict) -> dict | None:
    """국내 수급현황 한 줄: 외국인·기관 순매수대금(5·20일), 순매수 강도, 동반 연속일, 외인보유율 변화.
    강도 = 순매수대금 ÷ 20일 평균 거래대금 (하루 거래대금의 몇 배를 순매수했는지). 매수·매도 신호는 만들지 않음."""
    fl, df = ctx.get("flows"), ctx["df"]
    if fl is None or len(fl) < 5 or len(df) < 25:
        return None
    fl = fl.reindex(df.index)
    fo, ins = fl["foreign"], fl["inst"]
    has = fo.notna() & ins.notna()
    if not bool(has.iloc[-1]) and len(has) > 1 and bool(has.iloc[-2]):
        # 장중 수동 실행: 오늘 일봉은 있는데 오늘 수급은 장 마감 후 나옴 → 수급이 있는 마지막 날 기준으로 계산
        df, fl = df.iloc[:-1], fl.iloc[:-1]
        fo, ins, has = fo.iloc[:-1], ins.iloc[:-1], has.iloc[:-1]
    if not bool(has.iloc[-1]):
        return None
    c = df["close"]
    fv, iv = _amt(fl, "foreign_amt", fo, c), _amt(fl, "inst_amt", ins, c)
    tv20 = float((c * df["volume"]).rolling(20).mean().iloc[-1])
    if not tv20 or tv20 != tv20:
        return None
    s5 = lambda x: float(x.tail(5).sum())
    s20 = lambda x: float(x.tail(20).sum())
    f5, i5, f20, i20 = s5(fv), s5(iv), s20(fv), s20(iv)
    both_buy = _run_length((fo > 0) & (ins > 0) & has)
    both_sell = _run_length((fo < 0) & (ins < 0) & has)
    f_run = _run_length((fo > 0) & has) - _run_length((fo < 0) & has)    # +: 외국인 연속 순매수일, -: 연속 순매도일
    i_run = _run_length((ins > 0) & has) - _run_length((ins < 0) & has)
    fr = fl["foreign_ratio"].ffill()
    frc = fr.iloc[-1] - fr.iloc[-20] if len(fr.dropna()) >= 2 and fr.iloc[-20] == fr.iloc[-20] else None
    num = lambda v: None if v is None or v != v else round(float(v), 4)
    sub = {}
    for key, col in (("p", "pension_amt"), ("t", "trust_amt"), ("s", "pe_amt")):   # 기관 세부: 연기금·투신·사모 (KRX 대금만)
        if col in fl and fl[col].notna().any():
            x = pd.to_numeric(fl[col], errors="coerce")
            sub[f"{key}_val5"], sub[f"{key}_val20"] = float(x.tail(5).sum(skipna=True)), float(x.tail(20).sum(skipna=True))
            sub[f"{key}_run"] = int(_run_length((x > 0) & x.notna()).iloc[-1]) - int(_run_length((x < 0) & x.notna()).iloc[-1])
    return {"f_val5": f5, "i_val5": i5, "f_val20": f20, "i_val20": i20,
            "int5": num((f5 + i5) / tv20), "int20": num((f20 + i20) / tv20),
            "f_int5": num(f5 / tv20), "i_int5": num(i5 / tv20),
            "both_run": int(both_buy.iloc[-1]) - int(both_sell.iloc[-1]),
            "f_run": int(f_run.iloc[-1]), "i_run": int(i_run.iloc[-1]),
            "fr": num(fr.iloc[-1]), "fr_chg20": num(frc), "tv20": tv20,
            "chg5": num(c.iloc[-1] / c.iloc[-6] - 1) if len(c) > 6 else None,
            "flow_asof": fl.index[has][-1].strftime("%Y-%m-%d"), **sub}
