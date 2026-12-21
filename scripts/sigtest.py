"""신호 검증 엔진: 추세추종 점수를 과거 일봉에 날짜별로 재계산해 '점수가 실제로 돈이 되는가'를 측정.
- 실시간과 같은 코드(trend.frame / flow.frame_*)로 계산 → 검증 결과와 실제 신호가 어긋나지 않음
- 체결: 신호 봉의 다음 봉 시가 (tracker._eval), 왕복 비용 차감
- 같은 종목은 앞선 거래가 끝나기 전 새 신호를 받지 않음 (실제 매매와 동일)
- 기간을 앞 60%(기준점 찾기) / 뒤 40%(검증)로 나눠 과최적화를 걸러냄
- 뒤 40% 에서도 기대값이 양수일 때만 그 기준점을 실시간 '매수' 기준으로 자동 적용
- [v2] 지수 대비 초과수익(같은 보유기간 지수 수익 차감)과 개선안 비교:
  추적 손절 / 넓은 손절+추적 / 시장 필터(지수 200일선 위에서만) / 점수 상한(과열 제외) 을
  같은 신호에 적용해 앞 60%·뒤 40% 모두에서 기본안보다 나을 때만 '추천'으로 표시하고 실시간에 반영"""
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
VERSION = 3   # v3: 기본 청산을 이평선 추적 익절(config.TREND_EXIT)로
VARIANTS = {   # 이름: (청산 방식, 넓은 손절, 시장 필터, 점수 상한)
    "base": ("fixed", False, False, None),
    "ma": ("ma", False, False, None),
    "ma_mkt": ("ma", False, True, None),
    "trail": ("trail", False, False, None),
    "wide_trail": ("trail", True, False, None),
    "base_mkt": ("fixed", False, True, None),
    "trail_mkt": ("trail", False, True, None),
    "wide_trail_mkt": ("trail", True, True, None),
    "band": ("fixed", False, False, 15),
    "band_trail_mkt": ("trail", False, True, 15),
}
VAR_NAME = {"ma": "20일선 30%·50일선 전량 (현재 적용)", "ma_mkt": "20·50일선 청산+시장 필터", "base": "고정 목표·40일 (이전 방식)", "trail": "추적 손절", "wide_trail": "넓은 손절+추적", "base_mkt": "기본+시장 필터",
            "trail_mkt": "추적+시장 필터", "wide_trail_mkt": "넓은 손절+추적+시장 필터", "band": "점수 상한(기준~+15점)",
            "band_trail_mkt": "점수 상한+추적+시장 필터"}


def _rs_series(closes: pd.DataFrame) -> pd.DataFrame:
    return (closes / closes.shift(63) - 1).rank(axis=1, pct=True) * 100


def _candidates(strategy: str, market: str, dfs: dict, flows: dict | None, rs: pd.DataFrame, mem: dict | None = None) -> list[dict]:
    """mem(시점별 지수 구성종목)이 있으면 그날 지수에 없던 종목의 신호는 버린다(생존자 편향 제거)."""
    out = []
    if mem:
        import pit_universe as PIT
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
            return []   # 미국 수급 대용치는 폐지
        B = fr.attrs["B"]
        fr = fr.iloc[WARMUP:]
        mask = fr["candidate"] & (fr["sell"] < SELL_MAX[strategy])
        cand = fr[mask]
        parts = B.loc[cand.index]
        for (d, r), (_, pr) in zip(cand.iterrows(), parts.iterrows()):
            if mem and PIT.member_on(mem, code, d) is False:
                continue
            out.append({"code": code, "date": d, "buy": float(r["buy"]), "entry": float(r["entry"]), "stop": float(r["stop"]),
                        "target": float(r["target"]), "entry_type": r["entry_type"], "parts": pr.to_dict(),
                        "atr": float(df.at[d, "atr"]) if "atr" in df else None})
    return out


def _evaluate(strategy: str, market: str, cands: list[dict], dfs: dict) -> list[dict]:
    res = []
    for cd in cands:
        sig = {"strategy": strategy, "market": market, "code": cd["code"], "entry": cd["entry"], "stop": cd["stop"],
               "target": cd["target"], "entry_type": cd["entry_type"], "asof": cd["date"].strftime("%Y-%m-%d"), "date": cd["date"],
               "exit_mode": C.TREND_EXIT if strategy == "trend" else "fixed"}
        e = tracker._eval(sig, dfs[cd["code"]])
        if e.get("status") not in ("손절", "목표달성", "만기청산", "추적청산"):
            continue
        fill = e["fill_px"]
        ret = e["ret"] - COST[market]
        risk = (fill - cd["stop"]) / fill if fill > cd["stop"] else np.nan
        res.append({"parts": cd.get("parts", {}), "code": cd["code"], "date": cd["date"], "buy": cd["buy"], "ret": ret,
                    "r": ret / risk if risk and risk == risk else np.nan, "status": e["status"],
                    "filled": pd.Timestamp(e["filled"]), "closed": pd.Timestamp(e["closed"]),
                    "days": (pd.Timestamp(e["closed"]) - pd.Timestamp(e["filled"])).days})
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
            "target_rate": float(np.mean([bool(t["status"] == "목표달성" or t.get("partial")) for t in ts])),
            "payoff": float(wins.mean() / -losses.mean()) if len(wins) and len(losses) and losses.mean() < 0 else None,
            **({"avg_excess": float(np.mean(ex)), "beat": float(np.mean(np.array(ex) > 0))}
               if (ex := [t["excess"] for t in ts if t.get("excess") is not None]) else {})}


def _bench_ret(bench: pd.Series | None, t0, t1):
    """체결 전날 종가 → 청산일 종가 지수 수익률 (같은 보유기간)."""
    if bench is None:
        return None
    a = bench[bench.index < t0]
    b = bench[bench.index <= t1]
    if not len(a) or not len(b):
        return None
    return float(b.iloc[-1] / a.iloc[-1] - 1)


def _variant_trades(cands, dfs, market, cut, spec, bench, above200):
    """개선안: 기준점 이상 신호를 날짜순으로 보며, 같은 종목 보유 중이면 건너뛰고(실매매와 동일) 그때그때 평가."""
    mode, wide, mkt, band = spec
    hi = cut + band if band else 1e9
    out, busy = [], {}
    for cd in sorted((x for x in cands if cut <= x["buy"] < hi), key=lambda x: x["date"]):
        if cd["date"] <= busy.get(cd["code"], pd.Timestamp.min):
            continue
        if mkt and above200 is not None:
            ok = above200[above200.index <= cd["date"]]
            if len(ok) and not bool(ok.iloc[-1]):
                continue
        stop = cd["stop"]
        if wide and cd.get("atr"):
            rp = float(np.clip(2.5 * cd["atr"] / cd["entry"], 0.04, 0.15))
            stop = min(stop, cd["entry"] * (1 - rp))
        sig = {"strategy": "trend", "market": market, "code": cd["code"], "entry": cd["entry"], "stop": stop,
               "target": cd["target"], "entry_type": cd["entry_type"], "asof": cd["date"].strftime("%Y-%m-%d"), "exit_mode": mode}
        e = tracker._eval(sig, dfs[cd["code"]])
        if e.get("status") not in ("손절", "목표달성", "만기청산", "추적청산"):
            continue
        fill = e["fill_px"]
        ret = e["ret"] - COST[market]
        risk = (fill - stop) / fill if fill > stop else np.nan
        t0, t1 = pd.Timestamp(e["filled"]), pd.Timestamp(e["closed"])
        br = _bench_ret(bench, t0, t1)
        out.append({"code": cd["code"], "date": cd["date"], "buy": cd["buy"], "ret": ret, "r": ret / risk if risk == risk and risk else np.nan,
                    "status": e["status"], "partial": e.get("partial"), "closed": t1, "days": (t1 - t0).days,
                    "excess": (ret - br) if br is not None else None})
        busy[cd["code"]] = t1
    return out


def run_strategy(strategy: str, market: str, dfs: dict, flows: dict | None = None, bench: pd.Series | None = None,
                 mem: dict | None = None) -> dict | None:
    t0 = time.time()
    closes = pd.DataFrame({c: d["close"] for c, d in dfs.items()})
    rs = _rs_series(closes)
    cands = _candidates(strategy, market, dfs, flows, rs, mem)
    if not cands:
        return None
    trades = _evaluate(strategy, market, cands, dfs)
    for t in trades:   # 지수 대비 초과수익
        br = _bench_ret(bench, t["filled"], t["closed"])
        t["excess"] = (t["ret"] - br) if br is not None else None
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
    # 개선안 비교 (추세추종만): 같은 기준점, 같은 신호로 청산·필터 규칙만 바꿔 비교
    variants, rec = [], ("ma" if C.TREND_EXIT == "ma" else "base")
    if strategy == "trend":
        cut_v = best["cut"] if apply else default
        above = None
        if bench is not None and len(bench) > 200:
            above = bench > bench.rolling(200).mean()
        for name, spec in VARIANTS.items():
            if spec[2] and above is None:
                continue
            tv = _variant_trades(cands, dfs, market, cut_v, spec, bench, above)
            variants.append({"name": name, "label": VAR_NAME[name], "all": _stats(tv),
                             "is": _stats([t for t in tv if t["date"] < split]), "oos": _stats([t for t in tv if t["date"] >= split])})
        key = "avg_excess" if bench is not None else "avg_ret"
        live_name = "ma" if C.TREND_EXIT == "ma" else "base"
        base_v = next((v for v in variants if v["name"] == live_name), None)
        def better(v):
            if v["name"] == live_name or not base_v:
                return False
            i, o, bi, bo = v["is"], v["oos"], base_v["is"], base_v["oos"]
            if i.get("n", 0) < 100 or o.get("n", 0) < 60:   # 필터로 거래가 너무 줄어든 안은 우연일 수 있어 제외
                return False
            return ((o.get("avg_ret") or 0) > 0 and (i.get("avg_ret") or 0) > 0 and
                    (i.get(key) or -9) > (bi.get(key) or -9) + 0.002 and (o.get(key) or -9) > (bo.get(key) or -9) + 0.002)
        good = [v for v in variants if better(v)]
        if good:
            rec = max(good, key=lambda v: v["oos"].get(key) or -9)["name"]
    log.info("신호검증 %s/%s: 후보 %d, 거래 %d, 최적 %s, 적용 %s, 추천안 %s (%.0fs)", strategy, market, len(cands), len(trades),
             best and best["cut"], apply, rec, time.time() - t0)
    return {"strategy": strategy, "market": market, "start": dates[0].strftime("%Y-%m-%d"), "end": dates[-1].strftime("%Y-%m-%d"),
            "split": split.strftime("%Y-%m-%d"), "n_stocks": len(dfs), "n_candidates": len(cands), "n_trades": len(trades),
            "sweep": sweep, "buckets": buckets, "years": years, "parts": parts_rep, "default_cut": default,
            "best_cut": best["cut"] if best else None, "apply": apply, "live_cut": best["cut"] if apply else default,
            "cost": COST[market], "variants": variants, "rec_variant": rec, "rec_spec": list(VARIANTS[rec]),
            "bench": bench is not None, "pit": bool(mem)}


def run(kr_px: dict, us_px: dict, kr_flows: dict, bench: dict | None = None, pit: dict | None = None) -> dict:
    """pit = {"mem": 구성종목 기록, "info": 수집 범위·가격 확보율} — 국내만. 기록이 완전할 때만 생존자 편향 제거판으로 계산."""
    out = {"generated": now_kst().strftime("%Y-%m-%d %H:%M"), "results": {}, "version": VERSION,
           "survivorship": {"KR": "제거(시점별 구성종목)" if pit and pit.get("mem") else "있음(현재 구성종목 기준)",
                            "US": "있음(현재 구성종목 기준)"}, "pit_info": (pit or {}).get("info")}
    for mk, px in (("KR", kr_px), ("US", us_px)):
        dfs = {c: enrich(d) for c, d in px.items() if d is not None and len(d) > WARMUP + 60}
        if len(dfs) < 20:
            continue
        for strat in ("trend",):   # 수급은 '현황'으로 바뀌어 매수 신호 검증 대상이 아님
            r = run_strategy(strat, mk, dfs, kr_flows if mk == "KR" else None, (bench or {}).get(mk),
                             (pit or {}).get("mem") if mk == "KR" else None)
            if r:
                out["results"][f"{strat}_{mk}"] = r
    out["cuts"] = {k: v.get("live_cut") for k, v in out["results"].items() if v.get("live_cut")}
    out["variants"] = {k: v.get("rec_variant") for k, v in out["results"].items() if v.get("rec_variant")}
    return out
