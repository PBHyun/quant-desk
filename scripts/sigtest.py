"""신호 검증 엔진: 추세추종·수급단타 점수를 과거 일봉에 날짜별로 재계산해 '점수가 실제로 돈이 되는가'를 측정.
- 실시간과 같은 코드(trend.frame / flow.frame_*)로 계산 → 검증 결과와 실제 신호가 어긋나지 않음
- 체결: 신호 봉의 다음 봉 시가 (tracker._eval), 왕복 비용 차감
- 같은 종목은 앞선 거래가 끝나기 전 새 신호를 받지 않음 (실제 매매와 동일)
- 기간을 앞 60%(기준점 찾기) / 뒤 40%(검증)로 나눠 과최적화를 걸러냄
- 뒤 40% 에서도 기대값이 양수일 때만 그 기준점을 실시간 '매수' 기준으로 자동 적용"""
import time

import numpy as np
import pandas as pd

import config as C
import tracker
from indicators import enrich
from strategies import flow, trend
from util import log, now_kst

COST = {"KR": 0.0033, "US": 0.0012}     # 왕복: 수수료·매도세·스프레드
CUTS = [55, 60, 65, 70, 75, 80, 85, 90]
SELL_MAX = {"trend": 30, "flow": 25}
MIN_N = {"is": 40, "oos": 20}
WARMUP = 130


def _rs_series(closes: pd.DataFrame) -> pd.DataFrame:
    return (closes / closes.shift(63) - 1).rank(axis=1, pct=True) * 100


def _candidates(strategy: str, market: str, dfs: dict, flows: dict | None, rs: pd.DataFrame) -> list[dict]:
    out = []
    for code, df in dfs.items():
        if len(df) < WARMUP + 30:
            continue
        rss = rs[code] if code in rs else None
        if strategy == "trend":
            fr = trend.frame(df, rss, market)
        elif market == "KR":
            fl = (flows or {}).get(code)
            if fl is None or len(fl) < 25:
                continue
            fr = flow.frame_kr(df, fl)
        else:
            fr = flow.frame_us(df, rss)
        B = fr.attrs["B"]
        fr = fr.iloc[WARMUP:]
        mask = fr["candidate"] & (fr["sell"] < SELL_MAX[strategy])
        cand = fr[mask]
        parts = B.loc[cand.index]
        for (d, r), (_, pr) in zip(cand.iterrows(), parts.iterrows()):
            out.append({"code": code, "date": d, "buy": float(r["buy"]), "entry": float(r["entry"]), "stop": float(r["stop"]),
                        "target": float(r["target"]), "entry_type": r["entry_type"], "parts": pr.to_dict()})
    return out


def _evaluate(strategy: str, market: str, cands: list[dict], dfs: dict) -> list[dict]:
    res = []
    for cd in cands:
        sig = {"strategy": strategy, "market": market, "code": cd["code"], "entry": cd["entry"], "stop": cd["stop"],
               "target": cd["target"], "entry_type": cd["entry_type"], "asof": cd["date"].strftime("%Y-%m-%d"), "date": cd["date"]}
        e = tracker._eval(sig, dfs[cd["code"]])
        if e.get("status") not in ("손절", "목표달성", "만기청산"):
            continue
        fill = e["fill_px"]
        ret = e["ret"] - COST[market]
        risk = (fill - cd["stop"]) / fill if fill > cd["stop"] else np.nan
        res.append({"parts": cd.get("parts", {}), "code": cd["code"], "date": cd["date"], "buy": cd["buy"], "ret": ret,
                    "r": ret / risk if risk and risk == risk else np.nan, "status": e["status"],
                    "closed": pd.Timestamp(e["closed"]), "days": (pd.Timestamp(e["closed"]) - pd.Timestamp(e["filled"])).days})
    return res


def _dedupe(trades: list[dict], cut: float) -> list[dict]:
    """같은 종목은 앞 거래 청산 전 새 진입 금지."""
    taken, busy = [], {}
    for t in sorted((t for t in trades if t["buy"] >= cut), key=lambda t: t["date"]):
        if t["date"] <= busy.get(t["code"], pd.Timestamp.min):
            continue
        taken.append(t)
        busy[t["code"]] = t["closed"]
    return taken


def _stats(ts: list[dict]) -> dict:
    if not ts:
        return {"n": 0}
    r = np.array([t["ret"] for t in ts])
    rr = np.array([t["r"] for t in ts if t["r"] == t["r"]])
    wins, losses = r[r > 0], r[r <= 0]
    return {"n": len(ts), "win": float((r > 0).mean()), "avg_ret": float(r.mean()), "med_ret": float(np.median(r)),
            "avg_r": float(rr.mean()) if len(rr) else None,
            "pf": float(wins.sum() / -losses.sum()) if len(losses) and losses.sum() < 0 else None,
            "avg_days": float(np.mean([t["days"] for t in ts])),
            "target_rate": float(np.mean([t["status"] == "목표달성" for t in ts]))}


def run_strategy(strategy: str, market: str, dfs: dict, flows: dict | None = None) -> dict | None:
    t0 = time.time()
    closes = pd.DataFrame({c: d["close"] for c, d in dfs.items()})
    rs = _rs_series(closes)
    cands = _candidates(strategy, market, dfs, flows, rs)
    if not cands:
        return None
    trades = _evaluate(strategy, market, cands, dfs)
    if len(trades) < 30:
        return {"n_candidates": len(cands), "n_trades": len(trades), "note": "표본 부족"}
    dates = sorted(t["date"] for t in trades)
    split = dates[int(len(dates) * 0.6)]
    sweep = []
    for cut in CUTS:
        tk = _dedupe(trades, cut)
        sweep.append({"cut": cut, "all": _stats(tk), "is": _stats([t for t in tk if t["date"] < split]),
                      "oos": _stats([t for t in tk if t["date"] >= split])})
    ok = [s for s in sweep if s["is"].get("n", 0) >= MIN_N["is"] and (s["is"].get("avg_r") or 0) > 0
          and (s["is"].get("avg_ret") or 0) > 0]
    best = max(ok, key=lambda s: s["is"]["avg_r"]) if ok else None
    default = 70 if strategy == "trend" else 65
    base = next((s for s in sweep if s["cut"] == default), None)
    # 기본값보다 앞 60% 평균R 이 뚜렷하게(5%+0.01) 좋지 않으면 기본값 유지 → 잡음에 따른 잦은 변경 방지
    if best and base and base["is"].get("avg_r") is not None and best["cut"] != default and \
            best["is"]["avg_r"] < base["is"]["avg_r"] * 1.05 + 0.01 and base in ok:
        best = base
    apply = bool(best and best["oos"].get("n", 0) >= MIN_N["oos"] and (best["oos"].get("avg_ret") or 0) > 0)
    # 점수 구간별 (중복 허용, 순수 예측력)
    buckets = []
    for lo, hi in ((50, 60), (60, 70), (70, 80), (80, 90), (90, 101)):
        buckets.append({"range": f"{lo}~{min(hi, 100)}", **_stats([t for t in trades if lo <= t["buy"] < hi])})
    # 구성요소별 기여도: 각 점수 항목이 실제 성과(R)와 같은 방향으로 움직이는가 (앞 60% / 뒤 40%)
    from strategies.committee import spearman
    parts_rep = []
    names = list(trades[0]["parts"].keys()) if trades and trades[0].get("parts") else []
    for nm_ in names:
        row = {"part": nm_}
        for lab, sub in (("is", [x for x in trades if x["date"] < split]), ("oos", [x for x in trades if x["date"] >= split])):
            sub = [x for x in sub if x["r"] == x["r"]]
            v = np.array([x["parts"].get(nm_, 0) for x in sub], float)
            r_ = np.array([x["r"] for x in sub], float)
            row[f"ic_{lab}"] = spearman(v, r_) if len(sub) > 50 else None
            if len(v) and v.max() > v.min():
                hi = r_[v >= np.percentile(v, 70)]
                lo = r_[v <= np.percentile(v, 30)]
                row[f"hi_{lab}"] = float(hi.mean()) if len(hi) else None
                row[f"lo_{lab}"] = float(lo.mean()) if len(lo) else None
        parts_rep.append(row)
    years = []
    tk_live = _dedupe(trades, best["cut"] if apply else default)
    for y in sorted({t["date"].year for t in tk_live}):
        years.append({"year": int(y), **_stats([t for t in tk_live if t["date"].year == y])})
    log.info("신호검증 %s/%s: 후보 %d, 거래 %d, 최적 %s, 적용 %s (%.0fs)", strategy, market, len(cands), len(trades),
             best and best["cut"], apply, time.time() - t0)
    return {"strategy": strategy, "market": market, "start": dates[0].strftime("%Y-%m-%d"), "end": dates[-1].strftime("%Y-%m-%d"),
            "split": split.strftime("%Y-%m-%d"), "n_stocks": len(dfs), "n_candidates": len(cands), "n_trades": len(trades),
            "sweep": sweep, "buckets": buckets, "years": years, "parts": parts_rep, "default_cut": default,
            "best_cut": best["cut"] if best else None, "apply": apply, "live_cut": best["cut"] if apply else default,
            "cost": COST[market]}


def run(kr_px: dict, us_px: dict, kr_flows: dict) -> dict:
    out = {"generated": now_kst().strftime("%Y-%m-%d %H:%M"), "results": {}}
    for mk, px in (("KR", kr_px), ("US", us_px)):
        dfs = {c: enrich(d) for c, d in px.items() if d is not None and len(d) > WARMUP + 60}
        if len(dfs) < 20:
            continue
        for strat in (("trend", "flow") if mk == "KR" else ("trend",)):   # 미국 수급단타는 운용하지 않음
            r = run_strategy(strat, mk, dfs, kr_flows if mk == "KR" else None)
            if r:
                out["results"][f"{strat}_{mk}"] = r
    out["cuts"] = {k: v.get("live_cut") for k, v in out["results"].items() if v.get("live_cut")}
    return out
