"""AI 위원회용 재무 히스토리 (최소 4개 기간, 최신순).
- 미국: Yahoo 연간 재무제표(최대 4개년) + 최신 TTM(info) 1개 기간
- 국내: 네이버 금융 '기업실적분석' 표 — 연간 실적(확정치) + 최근 4개 분기 합산 TTM
캐시(state/fin_*.json)는 7일 유효, 실행마다 오래된 순으로 일부만 갱신해 호출량을 제한."""
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

import config as C
from util import log, now_kst, num, read_json, safe, session, write_json

FIELDS = ["period", "revenue", "gross_margin", "op_margin", "net_margin", "roe", "de", "current_ratio",
          "rev_growth", "eps", "bvps", "fcfps", "dps"]
MAX_AGE_DAYS = 7
REFRESH_PER_RUN = {"US": 260, "KR": 150}
CACHE_VER = 2   # 계산 방식이 바뀌면 올림 → 이전 버전 캐시는 오래된 것으로 보고 다시 받음 (v2: EPS 직접 계산·분기 TTM)


def _v(x):
    x = num(x)
    return None if x != x else float(x)


def _div(a, b):
    return a / b if a is not None and b not in (None, 0) else None


# ---------------------------------------------------------------- US
def _row(df, *names):
    for n in names:
        if df is not None and n in df.index:
            return df.loc[n]
    return None


def _shares_row(inc, bal):
    """희석 평균주식수 → 기본 평균주식수 → 기말 발행주식수 순 (yfinance 버전에 따라 EPS 행이 빠지는 경우 대비)."""
    return _row(inc, "Diluted Average Shares", "Basic Average Shares") if inc is not None else None, \
        _row(bal, "Ordinary Shares Number", "Share Issued")


def _period_rows(inc, bal, cf, cols, label_fn, end_fn):
    rev = _row(inc, "Total Revenue", "Operating Revenue")
    gp = _row(inc, "Gross Profit")
    oi = _row(inc, "Operating Income", "EBIT")
    ni = _row(inc, "Net Income Common Stockholders", "Net Income")
    eps = _row(inc, "Diluted EPS", "Basic EPS")
    avg_sh, end_sh = _shares_row(inc, bal)
    eq = _row(bal, "Stockholders Equity", "Common Stock Equity")
    debt = _row(bal, "Total Debt")
    cash = _row(bal, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents")
    ca, cl = _row(bal, "Current Assets"), _row(bal, "Current Liabilities")
    fcf = _row(cf, "Free Cash Flow")
    bb = _row(cf, "Repurchase Of Capital Stock", "Common Stock Payments")
    dv = _row(cf, "Cash Dividends Paid", "Common Stock Dividend Paid")
    ebitda = _row(inc, "EBITDA", "Normalized EBITDA")
    g = lambda s, c: _v(s.get(c)) if s is not None and c in s.index else None
    out = []
    for c in cols:
        r, e = g(rev, c), g(eq, c)
        sh = g(avg_sh, c) or g(end_sh, c)
        n_i = g(ni, c)
        e_ps = g(eps, c)
        if e_ps is None and n_i is not None and sh:   # EPS 행이 없으면 순이익 ÷ 주식수로 직접 계산
            e_ps = n_i / sh
        d, ch = g(debt, c), g(cash, c)
        out.append({
            "period": label_fn(c), "end": end_fn(c), "revenue": r, "gross_margin": _div(g(gp, c), r),
            "op_margin": _div(g(oi, c), r), "net_margin": _div(n_i, r), "roe": _div(n_i, e) if e and e > 0 else None,
            "de": _div(d or 0.0, e) if e and e > 0 else None,
            "net_debt_ebitda": _div((d or 0.0) - (ch or 0.0), g(ebitda, c)) if g(ebitda, c) else None,
            "current_ratio": _div(g(ca, c), g(cl, c)), "eps": e_ps,
            "bvps": _div(e, sh) if e is not None and sh else None, "fcfps": _div(g(fcf, c), sh),
            "shareholder_yield_cash": (abs(g(bb, c) or 0) + abs(g(dv, c) or 0)) or None,
            "shares": sh, "dps": None, "source": "Yahoo"})
    return out


QTRS: dict[str, list] = {}   # 이번 실행에서 받은 미국 분기 실적 (collect 가 캐시에 저장)


def _us_quarters(qi) -> list[dict]:
    if qi is None or qi.empty:
        return []
    rev = _row(qi, "Total Revenue", "Operating Revenue")
    oi = _row(qi, "Operating Income", "EBIT")
    ni = _row(qi, "Net Income Common Stockholders", "Net Income")
    eps = _row(qi, "Diluted EPS", "Basic EPS")
    sh = _row(qi, "Diluted Average Shares", "Basic Average Shares")
    g = lambda s, c: _v(s.get(c)) if s is not None and c in s.index else None
    out = []
    for c in list(qi.columns)[:8]:
        r, o, n = g(rev, c), g(oi, c), g(ni, c)
        e = g(eps, c)
        if e is None and n is not None and g(sh, c):
            e = n / g(sh, c)
        if r is None:
            continue
        ts = pd.Timestamp(c)
        out.append({"q": f"{ts.year}Q{(ts.month - 1) // 3 + 1}", "end": str(c)[:10], "revenue": r, "op": o, "ni": n, "eps": e,
                    "op_margin": _div(o, r)})
    by = {x["q"]: x for x in out}
    for x in out:
        p = by.get(f"{int(x['q'][:4]) - 1}{x['q'][4:]}")
        for k in ("revenue", "op", "eps"):
            a, b = x.get(k), (p or {}).get(k)
            x[f"{k}_yoy"] = (a / b - 1) if a is not None and b and b > 0 else None
    return out


def us_history(ticker: str, info: dict | None) -> list[dict]:
    """연간 최대 4개 + 분기 4개 합산 TTM. TTM 이 최신 연간과 같은 시점이면(결산 직후) 넣지 않는다."""
    import yfinance as yf
    t = yf.Ticker(ticker)
    inc, bal, cf = t.income_stmt, t.balance_sheet, t.cashflow
    periods = []
    if inc is not None and not inc.empty:
        cols = [c for c in list(inc.columns)[:5]]
        periods = _period_rows(inc, bal, cf, cols, lambda c: str(c)[:7], lambda c: str(c)[:7])
        periods = [p for p in periods if p["revenue"] is not None][:4]
    # 분기 TTM
    try:
        qi, qb, qc = t.quarterly_income_stmt, t.quarterly_balance_sheet, t.quarterly_cashflow
    except Exception:
        qi = qb = qc = None
    QTRS[ticker] = _us_quarters(qi)
    if qi is not None and not qi.empty and qi.shape[1] >= 4:
        q4 = list(qi.columns)[:4]
        last_end = str(q4[0])[:7]
        if not periods or _months(periods[0]["end"], last_end) >= 2:
            def ssum(df, *names):
                row = _row(df, *names)
                if row is None:
                    return None
                vals = [_v(row.get(c)) for c in q4]
                return sum(vals) if all(v is not None for v in vals) else None
            rev, ni = ssum(qi, "Total Revenue", "Operating Revenue"), ssum(qi, "Net Income Common Stockholders", "Net Income")
            oi, gp = ssum(qi, "Operating Income", "EBIT"), ssum(qi, "Gross Profit")
            eps = ssum(qi, "Diluted EPS", "Basic EPS")
            fcf = ssum(qc, "Free Cash Flow") if qc is not None and not qc.empty else None
            sh_row = _row(qi, "Diluted Average Shares", "Basic Average Shares")
            sh = _v(sh_row.get(q4[0])) if sh_row is not None else None
            if not sh and qb is not None and not qb.empty:
                r = _row(qb, "Ordinary Shares Number", "Share Issued")
                sh = _v(r.get(qb.columns[0])) if r is not None else None
            if eps is None and ni is not None and sh:
                eps = ni / sh
            eq = debt = ca = cl = None
            if qb is not None and not qb.empty:
                c0 = qb.columns[0]
                gb = lambda *n: (_v(_row(qb, *n).get(c0)) if _row(qb, *n) is not None else None)
                eq, debt = gb("Stockholders Equity", "Common Stock Equity"), gb("Total Debt")
                ca, cl = gb("Current Assets"), gb("Current Liabilities")
            if rev:
                periods.insert(0, {"period": f"TTM {last_end}", "end": last_end, "revenue": rev,
                                   "gross_margin": _div(gp, rev), "op_margin": _div(oi, rev), "net_margin": _div(ni, rev),
                                   "roe": _div(ni, eq) if eq and eq > 0 else None,
                                   "de": _div(debt or 0.0, eq) if eq and eq > 0 else None, "net_debt_ebitda": None,
                                   "current_ratio": _div(ca, cl), "eps": eps,
                                   "bvps": _div(eq, sh) if eq is not None and sh else None, "fcfps": _div(fcf, sh),
                                   "shares": sh, "dps": _v((info or {}).get("dividendRate")), "source": "Yahoo"})
    _growth(periods)
    return periods


def _months(a: str, b: str) -> int:
    """'2025-09' / '2025.09' 형태 두 시점의 개월 차 (b - a)."""
    try:
        ya, ma = int(a[:4]), int(a[5:7])
        yb, mb = int(b[:4]), int(b[5:7])
        return (yb - ya) * 12 + (mb - ma)
    except Exception:
        return 12


def _growth(periods: list[dict]):
    """인접 기간 매출 성장률을 '연율'로 (TTM↔연간처럼 간격이 12개월이 아니어도 비교 가능)."""
    for i in range(len(periods)):
        periods[i]["rev_growth"] = None
    for i in range(len(periods) - 1):
        a, b = periods[i]["revenue"], periods[i + 1]["revenue"]
        m = _months(periods[i + 1].get("end") or "", periods[i].get("end") or "")
        if a and b and a > 0 and b > 0 and m >= 3:
            periods[i]["rev_growth"] = (a / b) ** (12 / m) - 1


# ---------------------------------------------------------------- KR
KR_LABELS = {"매출액": "revenue", "영업이익": "op", "당기순이익": "ni", "영업이익률": "op_margin", "순이익률": "net_margin",
             "ROE": "roe", "부채비율": "liab_ratio", "당좌비율": "quick", "EPS": "eps", "BPS": "bps", "주당배당금": "dps"}


def _kr_table(code: str) -> tuple[list[str], dict[str, list]]:
    s = session()
    r = s.get("https://finance.naver.com/item/main.naver", params={"code": code}, timeout=20)
    r.encoding = "euc-kr"
    soup = BeautifulSoup(r.text, "lxml")
    tb = soup.select_one("div.cop_analysis table") or soup.select_one("table.tb_type1_ifrs")
    if tb is None:   # 금융주 등 일부 종목은 기업실적분석 표가 없음
        raise RuntimeError("네이버 기업실적분석 표 없음")
    head_rows = tb.select("thead tr")
    date_re = re.compile(r"\d{4}\.\d{2}")
    best = max(head_rows, key=lambda tr: sum(bool(date_re.search(th.get_text())) for th in tr.find_all("th")))
    dates = [th.get_text(" ", strip=True) for th in best.find_all("th") if date_re.search(th.get_text())]
    rows = {}
    for tr in tb.select("tbody tr"):
        th = tr.find("th")
        if not th:
            continue
        label = th.get_text(" ", strip=True)
        key = next((KR_LABELS[k] for k in sorted(KR_LABELS, key=len, reverse=True) if label.startswith(k)), None)
        if key and key not in rows:
            rows[key] = [_v(td.get_text(strip=True)) for td in tr.find_all("td")]
    return dates, rows


def kr_history(code: str) -> list[dict]:
    dates, rows = _kr_table(code)
    n = len(dates)
    annual_n = 4 if n >= 10 else n // 2  # 표준: 연간 4열 + 분기 6열
    col = lambda k, i: (rows.get(k) or [None] * n)[i] if i < len(rows.get(k) or []) else None
    est = lambda i: "(E)" in dates[i] or "E" in dates[i].split()[-1]

    def mk(i, label):
        rev, op, ni = col("revenue", i), col("op", i), col("ni", i)
        eps, bps = col("eps", i), col("bps", i)
        lr = col("liab_ratio", i)
        return {"period": label, "end": re.sub(r"[^0-9.]", "", dates[i])[:7].replace(".", "-"), "revenue": rev, "gross_margin": None,
                "op_margin": (col("op_margin", i) / 100) if col("op_margin", i) is not None else _div(op, rev),
                "net_margin": (col("net_margin", i) / 100) if col("net_margin", i) is not None else _div(ni, rev),
                "roe": (col("roe", i) / 100) if col("roe", i) is not None else _div(eps, bps),
                "de": lr / 100 if lr is not None else None,       # 국내는 부채비율(총부채/자본)
                "current_ratio": (col("quick", i) / 100) if col("quick", i) is not None else None,  # 당좌비율로 대체
                "eps": eps, "bvps": bps, "fcfps": None, "dps": col("dps", i), "_ni": ni}

    annual = [mk(i, re.sub(r"\s.*", "", dates[i])[:7]) for i in range(annual_n) if not est(i) and col("revenue", i) is not None]
    qidx = [i for i in range(annual_n, n) if not est(i) and col("revenue", i) is not None][-4:]
    periods = list(reversed(annual))  # 최신순
    if len(qidx) == 4:
        last_q = dates[qidx[-1]][:7]
        if not periods or last_q != periods[0]["period"]:
            ssum = lambda k: sum(col(k, i) for i in qidx) if all(col(k, i) is not None for i in qidx) else None
            rev, op, ni, eps = ssum("revenue"), ssum("op"), ssum("ni"), ssum("eps")
            latest = mk(qidx[-1], f"TTM {last_q}")
            latest.update(revenue=rev, op_margin=_div(op, rev), net_margin=_div(ni, rev), eps=eps, _ni=ni,
                          roe=_div(eps, latest["bvps"]) if eps is not None else latest["roe"])
            periods.insert(0, latest)
    _fill_eps(periods)
    _growth(periods)
    return periods


def _fill_eps(periods: list[dict]):
    """분기 EPS 한 칸이 비어 TTM EPS 가 없을 때: 다른 기간의 (순이익 ÷ EPS)로 주식수를 추정해 채운다."""
    sh = [p["_ni"] / p["eps"] for p in periods if p.get("_ni") and p.get("eps")]
    est = float(np.median(sh)) if sh else None
    for p in periods:
        if p.get("eps") is None and p.get("_ni") is not None and est:
            p["eps"] = p["_ni"] / est
            p["eps_est"] = True
        p.pop("_ni", None)


# ---------------------------------------------------------------- 캐시 갱신
def collect(market: str, codes: list[str], infos: dict | None = None) -> dict[str, list]:
    path = os.path.join(C.STATE_DIR, f"fin_{market.lower()}.json")
    cache = read_json(path, {}) or {}
    now = now_kst()
    def age(c):
        try:
            if cache[c].get("v") != CACHE_VER:
                return 900
            return (now - datetime.fromisoformat(cache[c]["ts"])).days
        except Exception:
            return 999
    if market == "KR":
        codes = [c for c in codes if c not in getattr(C, "KR_NO_FIN", ())]
    stale = sorted([c for c in codes if age(c) >= MAX_AGE_DAYS], key=age, reverse=True)[:REFRESH_PER_RUN[market]]

    cmap = None
    if market == "KR" and os.environ.get("DART_API_KEY"):
        import data_dart
        cmap = safe(data_dart.corp_map, None, "DART 고유번호")

    def job(c):
        time.sleep(0.15)
        if market == "US":
            return c, safe(lambda: us_history(c, (infos or {}).get(c)), None, f"재무 US {c}")
        if cmap:  # DART 우선, 실패/4개 기간 미만이면 네이버 폴백
            import data_dart
            h = safe(lambda: data_dart.history(c, cmap), None, f"DART {c}")
            if h and len(h) >= 4:
                return c, h
        return c, safe(lambda: kr_history(c), None, f"재무 KR {c}")

    with ThreadPoolExecutor(6 if market == "US" or not cmap else 3) as ex:
        for c, hist in ex.map(job, stale):
            if hist:
                cache[c] = {"ts": now.isoformat(), "periods": hist, "v": CACHE_VER}
                if QTRS.get(c):
                    cache[c]["quarters"] = QTRS.pop(c)
    write_json(path, cache)
    log.info("재무 히스토리 %s: 갱신 %d / 보유 %d", market, len(stale), len(cache))
    return {c: cache[c]["periods"] for c in codes if c in cache}


def cached_quarters(market: str) -> dict[str, list]:
    cache = read_json(os.path.join(C.STATE_DIR, f"fin_{market.lower()}.json"), {}) or {}
    return {c: v["quarters"] for c, v in cache.items() if isinstance(v, dict) and v.get("quarters")}
