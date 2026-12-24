"""오프라인 테스트용 합성 데이터 (QD_OFFLINE=1). 실제 시세가 아닙니다."""
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)


def _bdays(n=520):
    return pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n)


def _walk(n, start, drift=0.0003, vol=0.015, regime_shift=True):
    r = rng.normal(drift, vol, n)
    if regime_shift:  # 중간에 추세 전환을 섞어 정배열/역배열 사례가 나오게
        k = rng.integers(n // 2, n - 30)
        r[k:] += rng.normal(0.002, 0.001) * rng.choice([-1, 1, 1])
    return start * np.exp(np.cumsum(r))


def ohlcv(n=520, start=100.0, tick=None):
    idx = _bdays(n)
    c = _walk(n, start, drift=rng.normal(0.0004, 0.0006), vol=rng.uniform(0.012, 0.03))
    o = c * (1 + rng.normal(0, 0.006, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n)))
    v = rng.lognormal(13, 0.4, n) * (1 + (np.abs(np.diff(np.r_[c[0], c])) / c) * 30)
    df = pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v.round()}, index=idx)
    if tick:
        df[["open", "high", "low", "close"]] = (df[["open", "high", "low", "close"]] / tick).round() * tick
    return df


def macro_raw():
    idx = _bdays(800)
    def s(start, vol, drift=0.0002):
        return pd.Series(_walk(len(idx), start, drift, vol, False), index=idx)
    def lvl(start, vol):
        return pd.Series(start + np.cumsum(rng.normal(0, vol, len(idx))), index=idx)
    raw = {"KOSPI": s(2500, .011, .0006), "KOSDAQ": s(800, .014), "SPX": s(5000, .009, .0005), "NDX": s(18000, .012, .0006),
           "SOX": s(4500, .02, .0007), "N225": s(38000, .012), "SHCOMP": s(3100, .01), "USDKRW": s(1350, .004),
           "JPYKRW": s(9.1, .005), "DXY": s(104, .003), "EURUSD": s(1.08, .004), "WTI": s(75, .02), "GOLD": s(2400, .009, .0008),
           "COPPER": s(4.3, .013), "BTC": s(60000, .03, .001), "VIX": pd.Series(np.clip(16 + np.cumsum(rng.normal(0, .6, len(idx))) * .3, 11, 45), index=idx),
           "TLT": s(92, .008), "HYG": s(78, .003), "UST2Y": lvl(4.2, .04), "UST10Y": lvl(4.3, .035), "UST30Y": lvl(4.6, .03),
           "REAL10Y": lvl(2.0, .03), "BEI5Y": lvl(2.3, .02), "FEDFUNDS": pd.Series(np.linspace(5.33, 3.9, len(idx)), index=idx),
           "HYOAS": pd.Series(np.clip(3.3 + np.cumsum(rng.normal(0, .03, len(idx))), 2.6, 7), index=idx), "NFCI": lvl(-0.5, .01),
           "KTB3Y": lvl(2.8, .02), "KTB10Y": lvl(3.0, .02), "BOK_RATE": pd.Series(np.linspace(3.5, 2.5, len(idx)), index=idx)}
    raw["T10Y2Y"] = raw["UST10Y"] - raw["UST2Y"]
    raw["T10Y3M"] = raw["UST10Y"] - raw["FEDFUNDS"]
    w = pd.date_range(end=idx[-1], periods=160, freq="W-WED")
    raw["WALCL"] = pd.Series(np.linspace(7.5e6, 6.6e6, 160) + rng.normal(0, 2e4, 160), index=w)
    raw["TGA"] = pd.Series(7.5e5 + rng.normal(0, 5e4, 160), index=w)
    raw["RRP"] = pd.Series(np.clip(np.linspace(800, 50, 160), 0, None), index=w)
    m = pd.date_range(end=idx[-1], periods=40, freq="MS")
    raw["CPI"] = pd.Series(300 * np.exp(np.cumsum(rng.normal(.0025, .001, 40))), index=m)
    raw["CORE_PCE"] = pd.Series(120 * np.exp(np.cumsum(rng.normal(.0023, .0008, 40))), index=m)
    raw["UNRATE"] = pd.Series(3.8 + np.cumsum(rng.normal(.01, .05, 40)), index=m)
    raw["PAYEMS"] = pd.Series(155000 + np.cumsum(rng.normal(150, 60, 40)), index=m)
    raw["INDPRO"] = pd.Series(103 + np.cumsum(rng.normal(.05, .3, 40)), index=m)
    raw["ICSA"] = pd.Series(220000 + rng.normal(0, 8000, 160), index=w)
    return raw


KR_NAMES = ["삼성전자", "SK하이닉스", "LG에너지솔루션", "삼성바이오로직스", "현대차", "기아", "셀트리온", "KB금융", "NAVER", "한화에어로스페이스",
            "HD현대중공업", "신한지주", "POSCO홀딩스", "삼성물산", "현대모비스", "LS ELECTRIC", "HD한국조선해양", "카카오", "삼성생명", "한국전력",
            "효성중공업", "두산에너빌리티", "SK스퀘어", "하나금융지주", "LG전자", "한미반도체", "원익IPS", "HPSP", "주성엔지니어링", "리노공업",
            "알테오젠", "에코프로비엠", "에코프로", "HLB", "레인보우로보틱스", "삼천당제약", "리가켐바이오", "파마리서치", "클래시스", "펩트론"]
US_NAMES = [("NVDA", "Information Technology"), ("MSFT", "Information Technology"), ("AAPL", "Information Technology"),
            ("AMZN", "Consumer Discretionary"), ("GOOGL", "Communication Services"), ("META", "Communication Services"),
            ("AVGO", "Information Technology"), ("TSLA", "Consumer Discretionary"), ("BRK-B", "Financials"), ("JPM", "Financials"),
            ("V", "Financials"), ("LLY", "Health Care"), ("UNH", "Health Care"), ("XOM", "Energy"), ("CVX", "Energy"),
            ("COST", "Consumer Staples"), ("WMT", "Consumer Staples"), ("KO", "Consumer Staples"), ("PG", "Consumer Staples"),
            ("ETN", "Industrials"), ("PWR", "Industrials"), ("GE", "Industrials"), ("CAT", "Industrials"), ("VRT", "Industrials"),
            ("AMD", "Information Technology"), ("MU", "Information Technology"), ("AMAT", "Information Technology"),
            ("LRCX", "Information Technology"), ("ORCL", "Information Technology"), ("CRM", "Information Technology"),
            ("NFLX", "Communication Services"), ("DIS", "Communication Services"), ("OXY", "Energy"), ("AXP", "Financials"),
            ("BAC", "Financials"), ("PFE", "Health Care"), ("MRK", "Health Care"), ("NKE", "Consumer Discretionary"),
            ("SBUX", "Consumer Discretionary"), ("PLTR", "Information Technology")]


def kr_bundle():
    rows, prices, flows = [], {}, {}
    for i, nm in enumerate(KR_NAMES):
        code = f"{100000 + i * 70:06d}"
        start = float(rng.choice([8000, 25000, 60000, 150000, 400000]))
        df = ohlcv(start=start, tick=10)
        prices[code] = df
        per, roe = float(rng.uniform(4, 40)), float(rng.uniform(-5, 25))
        rows.append({"code": code, "name": nm, "market": "KOSPI" if i < 28 else "KOSDAQ", "price": df["close"].iloc[-1],
                     "chg_pct": df["close"].pct_change().iloc[-1], "mcap": float(rng.uniform(5e11, 4e14)),
                     "foreign_ratio": float(rng.uniform(5, 55)), "volume": df["volume"].iloc[-1], "per": per, "roe": roe,
                     "pbr": per * roe / 100})
        f = df.tail(40)[["close", "volume"]].copy()
        bias = rng.normal(0, 0.03)
        f["foreign"] = (f["volume"] * rng.normal(bias, 0.08, len(f))).round()
        f["inst"] = (f["volume"] * rng.normal(bias / 2, 0.06, len(f))).round()
        f["foreign_ratio"] = rows[-1]["foreign_ratio"] + np.cumsum(rng.normal(bias, 0.05, len(f)))
        flows[code] = f
    return pd.DataFrame(rows), prices, flows


def us_bundle():
    rows, prices, fund = [], {}, {"_date": "demo"}
    for tk, sec in US_NAMES:
        df = ohlcv(start=float(rng.uniform(30, 800)))
        prices[tk] = df
        rows.append({"code": tk, "name": tk, "sector": sec, "index": "S&P500", "market": "US"})
        fund[tk] = {"trailingPE": float(rng.uniform(8, 60)), "priceToBook": float(rng.uniform(1, 15)),
                    "returnOnEquity": float(rng.uniform(-0.05, 0.45)), "operatingMargins": float(rng.uniform(0.02, 0.45)),
                    "earningsGrowth": float(rng.uniform(-0.2, 0.6)), "earningsQuarterlyGrowth": float(rng.uniform(-0.2, 0.8)),
                    "revenueGrowth": float(rng.uniform(-0.05, 0.4)), "debtToEquity": float(rng.uniform(5, 200)),
                    "freeCashflow": float(rng.uniform(-1e9, 5e10)), "marketCap": float(rng.uniform(2e10, 3e12)),
                    "heldPercentInstitutions": float(rng.uniform(0.4, 0.9)), "dividendYield": float(rng.uniform(0, 3)),
                    "targetMeanPrice": df["close"].iloc[-1] * float(rng.uniform(0.9, 1.3)), "sector": sec, "shortName": tk}
    return pd.DataFrame(rows), prices, fund


def etfs():
    return {t: ohlcv(start=100) for t in ["SPY", "TLT", "IEF", "GLD", "DBC", "VOO", "VTI", "VXUS", "BND",
                                          "069500", "304660", "148070", "132030", "261220", "360750"]}


def f13():
    out = {}
    for key, firm, person in (("buffett", "Berkshire Hathaway", "워렌 버핏"), ("marks", "Oaktree Capital Management", "하워드 막스"),
                              ("druckenmiller", "Duquesne Family Office", "스탠리 드러켄밀러"), ("dalio", "Bridgewater Associates", "레이 달리오")):
        picks = rng.choice([t for t, _ in US_NAMES], 12, replace=False)
        vals = np.sort(rng.lognormal(20, 1, 12))[::-1]
        tot = vals.sum()
        hold = [{"cusip": f"DEMO{i:05d}", "name": f"{t} (DEMO)", "ticker": t, "value": v, "shares": v / 100, "weight": v / tot,
                 "action": rng.choice(["신규", "추가", "축소", "유지", "유지"]), "share_chg": float(rng.normal(0, .3))}
                for i, (t, v) in enumerate(zip(picks, vals))]
        out[key] = {"period": "DEMO", "filed": "DEMO", "prev_period": "DEMO", "firm": firm, "person": person,
                    "total_value": tot, "n_positions": 12, "holdings": hold}
    return out


def fin_hist(codes, market, prices=None):
    """합성 재무 히스토리 (최신순 5개 기간)."""
    out = {}
    for c in codes:
        n = 5 if market == "US" else 4
        base_rev = float(rng.uniform(1e3, 1e5))
        g = rng.normal(0.08, 0.12, n)
        roe0, opm0, de0 = rng.uniform(0.02, 0.3), rng.uniform(0.03, 0.35), rng.uniform(0.1, 2.0)
        px = float(prices[c]["close"].iloc[-1]) if prices and c in prices else 100.0
        eps0, bvps0 = px / float(rng.uniform(5, 35)), px / float(rng.uniform(0.6, 4))
        ps = []
        rev, eps, bv = base_rev, eps0, bvps0
        for i in range(n):
            ps.append({"period": "TTM" if i == 0 else f"{2026 - i}.12", "revenue": rev, "gross_margin": opm0 + 0.2 if market == "US" else None,
                       "op_margin": float(opm0 + rng.normal(0, 0.02)), "net_margin": float(opm0 * 0.7), "roe": float(roe0 + rng.normal(0, 0.03)),
                       "de": float(de0 + rng.normal(0, 0.1)), "current_ratio": float(rng.uniform(0.7, 2.5)),
                       "rev_growth": float(g[i]), "eps": float(eps), "bvps": float(bv),
                       "fcfps": float(eps * rng.uniform(0.5, 1.3)) if market == "US" else None, "dps": None})
            rev, eps, bv = rev / (1 + g[i]), eps / (1 + g[i] + rng.normal(0, 0.1)), bv / 1.08
        out[c] = ps
    return out


def dart_hist(codes, years=10):
    """합성 DART 과거공시 (접수일 포함). 실제 공시가 아닙니다."""
    today = pd.Timestamp.today().strftime("%Y%m%d")
    y = pd.Timestamp.today().year
    out = {}
    for c in codes:
        rev0 = float(rng.uniform(1e11, 5e12)); m = float(rng.uniform(0.03, 0.25)); g = rng.normal(0.07, 0.1, 20)
        shares = float(rng.uniform(1e7, 3e8)); eq0 = rev0 * rng.uniform(0.4, 1.5)
        ann = {}
        rev, eq = rev0, eq0
        for i, yr in enumerate(range(y - years, y + 1)):
            rev *= 1 + g[i]; eq *= 1.06
            opm = max(0.005, m + rng.normal(0, 0.03)); ni = rev * opm * 0.75
            ann[yr] = {"revenue": rev, "gross": rev * (opm + 0.15), "op": rev * opm, "ni": ni, "ni_parent": ni * 0.95,
                       "eps": ni * 0.95 / shares, "equity": eq, "equity_parent": eq * 0.95, "liab": eq * rng.uniform(0.3, 1.6),
                       "ca": eq * 0.6, "cl": eq * rng.uniform(0.3, 0.6), "ocf": ni * 1.2, "capex": -ni * 0.5}
        reps = {}
        for yr in range(y - years + 2, y):
            r = f"{yr + 1}0315"
            if r <= today:
                reps[f"{yr}_11011"] = {"rcept": r, "cols": {"thstrm_amount": ann[yr], "frmtrm_amount": ann[yr - 1], "bfefrmtrm_amount": ann[yr - 2]}}
        for yr in range(y - years + 2, y + 1):
            for code, mm, frac, dd in (("11013", "05", .25, "15"), ("11012", "08", .5, "14"), ("11014", "11", .75, "14")):
                r = f"{yr}{mm}{dd}"
                if r > today or yr not in ann:
                    continue
                cur = {k: (v * frac if k in ("revenue", "gross", "op", "ni", "ni_parent", "eps", "ocf", "capex") else v) for k, v in ann[yr].items()}
                prv = {k: (v * frac if k in ("revenue", "gross", "op", "ni", "ni_parent", "eps", "ocf", "capex") else v) for k, v in ann[yr - 1].items()}
                reps[f"{yr}_{code}"] = {"rcept": r, "cols": {"thstrm_amount": cur, "thstrm_add_amount": cur, "frmtrm_amount": prv, "frmtrm_add_amount": prv}}
        out[c] = {"reports": reps, "shares": shares, "ts": pd.Timestamp.today().isoformat()}
    return out


def long_prices(hist, n=1400):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n)
    out = {}
    for i, (c, h) in enumerate(hist.items()):
        eps = list(h["reports"].values())[-1]["cols"]["thstrm_amount"]["eps"]
        r = np.random.default_rng(100 + i)
        path = np.exp(np.cumsum(r.normal(0.0003, 0.02, n)))
        cl = eps * 4 * r.uniform(5, 30) * path / path[-1]
        out[c] = pd.DataFrame({"close": cl, "open": cl * np.exp(r.normal(0, 0.006, n))}, index=idx)
    bench = pd.Series(2500 * np.exp(np.cumsum(rng.normal(0.0002, 0.01, n))), index=idx)
    return out, bench


def kr_policy(codes):
    """데모: 자사주·최대주주·배당 합성값."""
    import random
    rnd = random.Random(7)
    return {c: {"treasury_pct": round(rnd.choice([0, 0, 1.5, 3, 6, 12]) + rnd.random(), 2), "major_pct": round(rnd.uniform(15, 60), 1),
                "payout": round(rnd.uniform(0, 60), 1), "dps": rnd.choice([None, 500, 1000, 2500]),
                "cash": rnd.uniform(1e11, 3e12), "debt": rnd.uniform(0, 2e12), "idle": rnd.uniform(0, 2e12), "issued": rnd.uniform(5e7, 3e8)} for c in codes}


def inst13():
    """데모: 13F 기관 2그룹 × 4펀드 × 4분기 합성 보유."""
    import random
    rnd = random.Random(13)
    tick = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSM", "UBER", "V", "MA", "UNH", "LLY", "BKNG", "CPNG",
            "HLT", "CMG", "QSR", "FNMA", "BRK-B", "OXY", "KO", "AXP", "SPOT", "NFLX", "CRM", "ORCL", "ADBE", "PDD", "BABA"]
    names = {f"C{i:08d}": t for i, t in enumerate(tick)}
    periods = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    st, meta = {}, {}
    import config as C
    for grp, funds in (("guru", ["berkshire", "pershing", "baupost", "duquesne"]), ("hedge", ["tiger", "coatue", "viking", "d1"]),
                       ("longonly", ["fmr", "dodgecox", "akre", "fundsmith"])):
        for k in funds:
            meta[k] = {"group": grp, "label": (C.INST_13F[grp].get(k) or (0, k.title()))[1], "cik": "0", "edgar_name": k.upper()}
            hold = {cu: [rnd.uniform(1e8, 5e9), rnd.uniform(1e5, 1e7)] for cu in rnd.sample(list(names), 12)}
            st[k] = {}
            for p in periods:
                nxt = {}
                for cu, (v, sh) in hold.items():
                    if rnd.random() < 0.12:
                        continue
                    f = rnd.choice([1, 1, 1.3, 0.7, 1.05])
                    nxt[cu] = [v * f * rnd.uniform(0.9, 1.15), sh * f]
                for cu in rnd.sample(list(names), 2):
                    nxt.setdefault(cu, [rnd.uniform(1e8, 3e9), rnd.uniform(1e5, 5e6)])
                hold = nxt
                st[k][p] = {"acc": p, "filed": p, "eq": {c: list(v) for c, v in hold.items()},
                            "opt": {rnd.choice(list(names)): [rnd.uniform(0, 5e8), rnd.uniform(0, 5e8)]}}
    return {"state": st, "names": {c: n + " INC" for c, n in names.items()}, "meta": meta, "_tick": names}


def flows():
    """데모: 자금흐름 지도 합성 자료 (실제 수치 아님)."""
    import random
    import data_flows as F
    rnd = random.Random(7)
    today = pd.Timestamp.today().normalize()
    weeks = [(today - pd.Timedelta(weeks=i)).strftime("%Y-%m-%d") for i in range(25, -1, -1)]
    drift = {"us_eq": -2e9, "dm_eq": 3e8, "em_eq": -6e8, "kr_eq": -1.5e8, "hy": -4e8, "ig": 8e8, "ust_long": 6e8,
             "cash": 2.5e9, "gold": 9e8, "cmdty": 5e7, "infra": 4e7, "btc": -3e8}
    aum = {"us_eq": 2.1e12, "dm_eq": 2.6e11, "em_eq": 1.7e11, "kr_eq": 4.5e9, "hy": 3e10, "ig": 3.6e11, "ust_long": 6e10,
           "cash": 1.1e11, "gold": 1.6e11, "cmdty": 1.5e9, "infra": 9e9, "btc": 7e10}
    buckets = []
    for key, name, ts, kind in F.ETF_BUCKETS:
        wk = [(d, round((drift.get(key, 1e8) + rnd.gauss(0, abs(drift.get(key, 1e8)) * 1.2)) / 1e6, 1)) for d in weeks]
        f = [v * 1e6 for _, v in wk]
        buckets.append({"key": key, "name": name, "kind": kind, "tickers": ts, "ok": True, "aum": aum.get(key, 1e10), "f1w": f[-1],
                        "f4w": sum(f[-4:]), "f13w": sum(f[-13:]), "pct4w": sum(f[-4:]) / aum.get(key, 1e10), "weekly": wk, "src": "DEMO"})
    tot = [7800.0]
    for _ in weeks[1:]:
        tot.append(tot[-1] + rnd.gauss(12, 25))
    chg = [None] + [b - a for a, b in zip(tot, tot[1:])]
    comb_rows = {k: [round(rnd.gauss(m, abs(m) + 5000)) for _ in weeks[-8:]] for k, m in
                 (("Equity", -6000), ("Domestic", -8000), ("World", 2000), ("Bond", 4000), ("Taxable", 3500), ("Commodity", 300), ("Hybrid", -2000), ("Total", -3000))}
    ic = {"combined": {"dates": weeks[-8:], "rows": comb_rows},
          "mmf": {"dates": weeks, "total": tot, "retail": [t * 0.39 for t in tot], "inst": [t * 0.61 for t in tot], "chg": chg}, "errors": []}
    rows = []
    for k, name, _, _ in F.CFTC_MKTS:
        s = np.cumsum([rnd.gauss(0, 15000) for _ in range(52)]) + rnd.gauss(0, 80000)
        ds = [(today - pd.Timedelta(weeks=51 - i)).strftime("%Y-%m-%d") for i in range(52)]
        rows.append({"key": k, "name": name, "asof": ds[-1], "net": float(s[-1]), "chg1w": float(s[-1] - s[-2]), "chg4w": float(s[-1] - s[-5]),
                     "pct52": float((s[:-1] < s[-1]).mean() * 100), "net_oi": float(s[-1] / 2e6), "am_net": float(-s[-1] * 1.5),
                     "am_chg1w": float(rnd.gauss(0, 10000)), "series": [[d, float(v)] for d, v in zip(ds, s)]})
    etf = {"asof": today.strftime("%Y-%m-%d"), "buckets": buckets, "tickers": [], "n_ok": 24, "n": 24}
    cf = {"rows": rows, "error": None}
    kd = pd.bdate_range(end=today, periods=260)
    dep = 8.0e13 + np.cumsum([rnd.gauss(4e10, 4e11) for _ in kd])
    loan = 2.6e13 + np.cumsum([rnd.gauss(3e10, 1.2e11) for _ in kd])
    kr = {"deposit": {"asof": kd[-1].strftime("%Y-%m-%d"), "now": float(dep[-1]), "chg5": float(dep[-1] - dep[-6]), "chg20": float(dep[-1] - dep[-21]),
                      "vs_median": float(dep[-1] / np.median(dep[:-1]) - 1), "series": [[d.strftime("%Y-%m-%d"), round(float(v) / 1e12, 2)] for d, v in zip(kd, dep)]},
          "credit": {"asof": kd[-1].strftime("%Y-%m-%d"), "now": float(loan[-1]), "chg20_pct": float(loan[-1] / loan[-21] - 1), "chg5_pct": float(loan[-1] / loan[-6] - 1),
                     "series": [[d.strftime("%Y-%m-%d"), round(float(v) / 1e12, 2)] for d, v in zip(kd, loan)]},
          "forced": {"asof": kd[-1].strftime("%Y-%m-%d"), "pct": 0.8, "pct_avg20": 0.6}, "rp": {"now": 7.4e13, "chg20": 1.2e12}, "errors": [],
          "funds": {"asof": kd[-1].strftime("%Y-%m-%d"), "rows": [{"ctg": c, "name": n, "now": v, "chg5": v * rnd.gauss(0, .01), "chg20": v * g, "chg60": v * g * 2.2, "series": []}
                                                                   for c, n, v, g in (("단기금융", "MMF(단기금융)", 2.1e14, .06), ("채권형", "채권형", 1.6e14, .01),
                                                                                      ("주식형", "주식형", 1.2e14, -.02), ("특별자산", "특별자산(인프라 등)", 1.4e14, .015), ("합계", "전체", 1.2e15, .02))]},
          "cma": {"asof": kd[-1].strftime("%Y-%m-%d"), "now": 9.6e13, "chg20": 2.1e12, "chg5": 4e11, "series": []}}
    return {"etf": etf, "ici": ic, "cftc": cf, "kr": kr, "signals": F.signals(etf, ic, cf, kr), "notes": "DEMO 합성 자료 (실제 수치 아님)"}


def jp():
    """오늘의 브리프 일본 칸 데모."""
    import data_jp
    r = np.random.default_rng(7)
    day = pd.Timestamp.today().normalize().strftime("%Y-%m-%d")
    row = lambda c, n, v: {"code": c.replace(".T", ""), "name": n, "last": v, "r1": r.normal(0, .012), "r5": r.normal(0, .03), "r20": r.normal(0, .06), "day": day}
    secs = sorted([{**row(t, n, 30000.0), "ex5": r.normal(0, .02)} for t, n in data_jp.SECTORS.items()], key=lambda x: -x["ex5"])
    top = [{**row(t, n, 3000.0), "mcap": (50 - 3 * i) * 1e12} for i, (t, n) in enumerate(list(data_jp.LARGE.items())[:10])]
    return {"day": day, "index": [row(t, n, 40000.0) for t, n in data_jp.INDEX], "bench5": 0.0, "sectors": secs, "stale": 0, "top": top, "src": "DEMO"}
