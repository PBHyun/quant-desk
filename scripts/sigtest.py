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
VERSION = 4   # v4: 진입 방식 비교 추가 · v3: v3: 기본 청산을 이평선 추적 익절(config.TREND_EXIT)로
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
            "max_consec_loss": _max_run([t for t in sorted(ts, key=lambda t: t["date"])]),
            **({"avg_excess": float(np.mean(ex)), "beat": float(np.mean(np.array(ex) > 0))}
               if (ex := [t["excess"] for t in ts if t.get("excess") is not None]) else {})}


def _max_run(ts: list[dict]) -> int:
    """날짜순 거래에서 가장 길게 이어진 연속 손실 횟수."""
    best = cur = 0
    for t in ts:
        cur = cur + 1 if t["ret"] <= 0 else 0
        best = max(best, cur)
    return best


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
    out["entry_compare"] = {}
    for mk, px in (("KR", kr_px), ("US", us_px)):
        dfs = {c: enrich(d) for c, d in px.items() if d is not None and len(d) > WARMUP + 60}
        if len(dfs) >= 20:
            try:
                r = compare_entries(mk, dfs, (bench or {}).get(mk), (pit or {}).get("mem") if mk == "KR" else None)
                if r:
                    out["entry_compare"][mk] = r
            except Exception as e:  # noqa: BLE001
                log.warning("진입 비교 %s 실패: %s", mk, e)
    out["cuts"] = {k: v.get("live_cut") for k, v in out["results"].items() if v.get("live_cut")}
    out["variants"] = {k: v.get("rec_variant") for k, v in out["results"].items() if v.get("rec_variant")}
    return out


# ---------- 진입 방식 비교 (2026-12-21, 사용자 요청) ----------
# 질문: '정배열 완성' 진입이 늦어서 성과가 없는가? 같은 청산(config.TREND_EXIT)·같은 비용·같은 유동성 조건에서 진입만 바꿔 비교.
#   current  : 현재 추세추종 신호(정배열 완성 직후·점수 기준점 이상)
#   no_ext   : current 중 20일선 이격 ≤ 10% 만 (과열 진입 제외)
#   early_gc : 20일선이 60일선을 상향 돌파한 날 + 60일선 상승(5일 전보다 높음) + 종가 > 20일선
#   breakout : 종가가 직전 60일 최고가 돌파 + 거래량 ≥ 50일 평균 1.5배 + 종가 > 50일선 + 직전 60일 박스 폭 ≤ 35%
#   rescore  : 점수 재구성 — 앞 60%에서 IC 부호를 정해 (상대강도·거래량 가점, 이격·RSI 감점) 표준화 합,
#              기준선은 앞 60% 상위 30% 값으로 고정 → 뒤 40%에서 확인 (결과 보고 다시 고치지 않음)
ENTRY_NAME = {"current": "현재(정배열 완성)", "no_ext": "현재 + 과열 제외(20일선 이격 ≤10%)", "early_gc": "골든크로스 초입(20>60 상향돌파)",
              "breakout": "거래량 동반 60일 박스 돌파", "rescore": "점수 재구성(상대강도·거래량↑ 이격·RSI↓)"}


def _stop_for(df: pd.DataFrame, d, entry: float) -> float:
    """진입 방식과 무관하게 같은 손절 규칙: 10일 저점과 20일선−0.5ATR 중 낮은 값, 위험 4~15%로 제한."""
    row = df.loc[d]
    lo10 = float(df["low"].loc[:d].tail(10).min())
    s = min(lo10, float(row["ma20"]) - 0.5 * float(row["atr"]))
    rp = float(np.clip((entry - s) / entry, 0.04, 0.15))
    return entry * (1 - rp)


def _alt_candidates(kind: str, market: str, dfs: dict) -> list[dict]:
    out = []
    for code, df in dfs.items():
        if len(df) < WARMUP + 30:
            continue
        c, v = df["close"], df["volume"]
        tv20 = (c * v).rolling(20).mean()
        liquid = tv20 >= C.MIN_TRADING_VALUE[market]
        if kind == "early_gc":
            m = (df["ma20"] > df["ma60"]) & (df["ma20"].shift(1) <= df["ma60"].shift(1)) & (df["ma60"] > df["ma60"].shift(5)) & (c > df["ma20"])
        elif kind == "breakout":
            hi60 = df["high"].shift(1).rolling(60).max()
            lo60 = df["low"].shift(1).rolling(60).min()
            m = (c > hi60) & (v >= 1.5 * df["vol50"]) & (c > df["ma50"]) & ((hi60 - lo60) / hi60 <= 0.35)
        else:
            return []
        m = (m & liquid).iloc[WARMUP:]
        for d in m[m].index:
            e = float(c.loc[d])
            out.append({"code": code, "date": d, "buy": 100.0, "entry": e, "stop": _stop_for(df, d, e), "target": e * 1.5,
                        "entry_type": "현재가"})
    return out


def _z(x: np.ndarray) -> np.ndarray:
    s = np.nanstd(x)
    return (x - np.nanmean(x)) / s if s else x * 0


def compare_entries(market: str, dfs: dict, bench: pd.Series | None, mem: dict | None = None) -> dict | None:
    closes = pd.DataFrame({c: d["close"] for c, d in dfs.items()})
    rs = _rs_series(closes)
    cur = _candidates("trend", market, dfs, None, rs, mem)
    if len(cur) < 50:
        return None
    dates = sorted(x["date"] for x in cur)
    split = dates[int(len(dates) * 0.6)]
    cut = 70
    sets = {"current": [x for x in cur if x["buy"] >= cut]}
    def gap20(x):
        df = dfs[x["code"]]
        return float(df.at[x["date"], "close"] / df.at[x["date"], "ma20"] - 1)
    sets["no_ext"] = [x for x in sets["current"] if gap20(x) <= 0.10]
    for k in ("early_gc", "breakout"):
        cs = _alt_candidates(k, market, dfs)
        if mem:
            import pit_universe as PIT
            cs = [x for x in cs if PIT.member_on(mem, x["code"], x["date"]) is not False]
        sets[k] = cs
    # 점수 재구성: 현재 후보 전체(기준점 무관)에 대해 parts 로 새 점수
    keys = [("상대강도", +1), ("거래량", +1), ("이격", -1), ("RSI", -1)]
    have = [k for k, _ in keys if cur and k in (cur[0].get("parts") or {})]
    if have:
        is_tr = _evaluate("trend", market, [x for x in cur if x["date"] < split], dfs)
        sign = {}
        from strategies.committee import spearman
        for k, default in keys:
            if k not in have:
                continue
            sub = [t for t in is_tr if t["r"] == t["r"]]
            ic = spearman(np.array([t["parts"].get(k, 0) for t in sub], float), np.array([t["r"] for t in sub], float)) if len(sub) > 50 else None
            sign[k] = (1 if ic > 0 else -1) if ic is not None else default
        mu = {k: np.nanmean([x["parts"].get(k, np.nan) for x in cur if x["date"] < split]) for k in sign}
        sd = {k: (np.nanstd([x["parts"].get(k, np.nan) for x in cur if x["date"] < split]) or 1) for k in sign}
        for x in cur:
            x["_s2"] = sum(sign[k] * ((x["parts"].get(k, mu[k]) - mu[k]) / sd[k]) for k in sign)
        th = float(np.percentile([x["_s2"] for x in cur if x["date"] < split], 70))
        sets["rescore"] = [x for x in cur if x["_s2"] >= th]
        rescore_rule = {"signs": sign, "threshold_is_p70": round(th, 3), "mu": {k: float(mu[k]) for k in sign},
                        "sd": {k: float(sd[k]) for k in sign}}
    else:
        rescore_rule = None
    rows = []
    for name, cs in sets.items():
        tv = _variant_trades(cs, dfs, market, -1e9, (C.TREND_EXIT, False, False, None), bench, None) if cs else []
        rows.append({"name": name, "label": ENTRY_NAME[name], "n_signals": len(cs), "all": _stats(tv),
                     "is": _stats([t for t in tv if t["date"] < split]), "oos": _stats([t for t in tv if t["date"] >= split])})
    log.info("진입 비교 %s: %s", market, {r["name"]: (r["oos"].get("n"), round(r["oos"].get("avg_excess") or 0, 4)) for r in rows})
    pick = pick_entry({"rows": rows})
    return {"market": market, "split": split.strftime("%Y-%m-%d"), "exit": C.TREND_EXIT, "cut": cut, "rows": rows, "pick": pick,
            "rescore_rule": rescore_rule, "pit": bool(mem),
            "note": "같은 청산·비용·유동성. 재구성 점수의 부호·기준선은 앞 60%에서만 정함. 뒤 40% 결과를 보고 다시 고치지 않음."}


def pick_entry(ec: dict | None, min_gain: float = 0.002) -> str:
    """사용자 결정(12/21): 앞 60%·뒤 40% 모두에서 현재 방식보다 지수 대비 초과수익이 min_gain 이상 높고,
    거래 수가 충분한(앞 100·뒤 60건) 안이 있으면 그중 뒤 40% 초과수익이 가장 높은 안으로 실제 '매수' 신호를 바꾼다."""
    if not ec:
        return "current"
    rows = {r["name"]: r for r in ec.get("rows", [])}
    cur = rows.get("current")
    if not cur:
        return "current"
    def ok(r):
        i, o, ci, co = r["is"], r["oos"], cur["is"], cur["oos"]
        if i.get("n", 0) < 100 or o.get("n", 0) < 60 or i.get("avg_excess") is None or o.get("avg_excess") is None:
            return False
        return (i["avg_excess"] > (ci.get("avg_excess") or -9) + min_gain and o["avg_excess"] > (co.get("avg_excess") or -9) + min_gain
                and o.get("avg_ret", 0) > 0)
    good = [r for n, r in rows.items() if n != "current" and ok(r)]
    return max(good, key=lambda r: r["oos"]["avg_excess"])["name"] if good else "current"


def live_entry_ok(kind: str, df: pd.DataFrame, row: dict, ec: dict | None) -> bool:
    """오늘(마지막 봉) 기준으로 선택된 진입 조건을 만족하나. 검증과 같은 조건식."""
    if len(df) < 70:
        return False
    c, v = df["close"], df["volume"]
    if kind == "early_gc":
        return bool(df["ma20"].iloc[-1] > df["ma60"].iloc[-1] and df["ma20"].iloc[-2] <= df["ma60"].iloc[-2]
                    and df["ma60"].iloc[-1] > df["ma60"].iloc[-6] and c.iloc[-1] > df["ma20"].iloc[-1])
    if kind == "breakout":
        hi60, lo60 = float(df["high"].iloc[-61:-1].max()), float(df["low"].iloc[-61:-1].min())
        return bool(c.iloc[-1] > hi60 and v.iloc[-1] >= 1.5 * df["vol50"].iloc[-1] and c.iloc[-1] > df["ma50"].iloc[-1]
                    and (hi60 - lo60) / hi60 <= 0.35)
    if kind == "no_ext":
        return row.get("signal") == "매수" and float(c.iloc[-1] / df["ma20"].iloc[-1] - 1) <= 0.10
    if kind == "rescore":
        rule = (ec or {}).get("rescore_rule") or {}
        parts, sign = row.get("buy_break") or {}, rule.get("signs") or {}
        mu, sd = rule.get("mu") or {}, rule.get("sd") or {}
        if not sign or not mu or row.get("signal") not in ("매수", "관심"):
            return False
        s2 = sum(sign[k] * ((parts.get(k, mu[k]) - mu[k]) / (sd.get(k) or 1)) for k in sign)
        return s2 >= rule.get("threshold_is_p70", 9e9)
    return row.get("signal") == "매수"
