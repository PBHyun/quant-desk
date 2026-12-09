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
from bs4 import BeautifulSoup

import config as C
from util import log, now_kst, num, read_json, safe, session, write_json

FIELDS = ["period", "revenue", "gross_margin", "op_margin", "net_margin", "roe", "de", "current_ratio",
          "rev_growth", "eps", "bvps", "fcfps", "dps"]
MAX_AGE_DAYS = 7
REFRESH_PER_RUN = {"US": 200, "KR": 150}   # 첫 실행 시간 제한 대비, 며칠에 걸쳐 나눠 채움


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


def us_history(ticker: str, info: dict | None) -> list[dict]:
    import yfinance as yf
    t = yf.Ticker(ticker)
    inc, bal, cf = t.income_stmt, t.balance_sheet, t.cashflow
    periods = []
    if inc is not None and not inc.empty:
        cols = list(inc.columns)[:4]
        rev = _row(inc, "Total Revenue", "Operating Revenue")
        gp = _row(inc, "Gross Profit")
        oi = _row(inc, "Operating Income", "EBIT")
        ni = _row(inc, "Net Income", "Net Income Common Stockholders")
        eps = _row(inc, "Diluted EPS", "Basic EPS")
        eq = _row(bal, "Stockholders Equity", "Common Stock Equity")
        debt = _row(bal, "Total Debt")
        ca, cl = _row(bal, "Current Assets"), _row(bal, "Current Liabilities")
        sh = _row(bal, "Ordinary Shares Number", "Share Issued")
        fcf = _row(cf, "Free Cash Flow")
        g = lambda s, c: _v(s.get(c)) if s is not None and c in s.index else None
        for c in cols:
            r, e, s = g(rev, c), g(eq, c), g(sh, c)
            periods.append({
                "period": str(c)[:7], "revenue": r, "gross_margin": _div(g(gp, c), r), "op_margin": _div(g(oi, c), r),
                "net_margin": _div(g(ni, c), r), "roe": _div(g(ni, c), e), "de": _div(g(debt, c) or 0.0, e) if e else None,
                "current_ratio": _div(g(ca, c), g(cl, c)), "eps": g(eps, c), "bvps": _div(e, s), "fcfps": _div(g(fcf, c), s),
                "dps": None})
        for i in range(len(periods) - 1):
            periods[i]["rev_growth"] = _div((periods[i]["revenue"] or 0) - (periods[i + 1]["revenue"] or 0), periods[i + 1]["revenue"]) \
                if periods[i]["revenue"] and periods[i + 1]["revenue"] else None
    for p in periods:
        p.setdefault("rev_growth", None)
    if info:
        so = info.get("sharesOutstanding")
        ttm = {"period": "TTM", "revenue": _v(info.get("totalRevenue")), "gross_margin": _v(info.get("grossMargins")),
               "op_margin": _v(info.get("operatingMargins")), "net_margin": _v(info.get("profitMargins")),
               "roe": _v(info.get("returnOnEquity")),
               "de": _v(info.get("debtToEquity")) / 100 if info.get("debtToEquity") is not None else None,
               "current_ratio": _v(info.get("currentRatio")), "rev_growth": _v(info.get("revenueGrowth")),
               "eps": _v(info.get("trailingEps")), "bvps": _v(info.get("bookValue")),
               "fcfps": _div(_v(info.get("freeCashflow")), so), "dps": _v(info.get("dividendRate"))}
        if sum(v is not None for k, v in ttm.items() if k != "period") >= 6:
            periods.insert(0, ttm)
    return periods


# ---------------------------------------------------------------- KR
KR_LABELS = {"매출액": "revenue", "영업이익": "op", "당기순이익": "ni", "영업이익률": "op_margin", "순이익률": "net_margin",
             "ROE": "roe", "부채비율": "liab_ratio", "당좌비율": "quick", "EPS": "eps", "BPS": "bps", "주당배당금": "dps"}


def _kr_table(code: str) -> tuple[list[str], dict[str, list]]:
    s = session()
    r = s.get("https://finance.naver.com/item/main.naver", params={"code": code}, timeout=20)
    r.encoding = "euc-kr"
    soup = BeautifulSoup(r.text, "lxml")
    tb = soup.select_one("div.cop_analysis table") or soup.select_one("table.tb_type1_ifrs")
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
        return {"period": label, "revenue": rev, "gross_margin": None,
                "op_margin": (col("op_margin", i) / 100) if col("op_margin", i) is not None else _div(op, rev),
                "net_margin": (col("net_margin", i) / 100) if col("net_margin", i) is not None else _div(ni, rev),
                "roe": (col("roe", i) / 100) if col("roe", i) is not None else _div(eps, bps),
                "de": lr / 100 if lr is not None else None,       # 국내는 부채비율(총부채/자본)
                "current_ratio": (col("quick", i) / 100) if col("quick", i) is not None else None,  # 당좌비율로 대체
                "eps": eps, "bvps": bps, "fcfps": None, "dps": col("dps", i)}

    annual = [mk(i, re.sub(r"\s.*", "", dates[i])[:7]) for i in range(annual_n) if not est(i) and col("revenue", i) is not None]
    qidx = [i for i in range(annual_n, n) if not est(i) and col("revenue", i) is not None][-4:]
    periods = list(reversed(annual))  # 최신순
    if len(qidx) == 4:
        last_q = dates[qidx[-1]][:7]
        if not periods or last_q != periods[0]["period"]:
            ssum = lambda k: sum(col(k, i) for i in qidx) if all(col(k, i) is not None for i in qidx) else None
            rev, op, ni, eps = ssum("revenue"), ssum("op"), ssum("ni"), ssum("eps")
            latest = mk(qidx[-1], f"TTM {last_q}")
            latest.update(revenue=rev, op_margin=_div(op, rev), net_margin=_div(ni, rev), eps=eps,
                          roe=_div(eps, latest["bvps"]) if eps is not None else latest["roe"])
            periods.insert(0, latest)
    for i in range(len(periods) - 1):
        a, b = periods[i]["revenue"], periods[i + 1]["revenue"]
        periods[i]["rev_growth"] = _div(a - b, b) if a and b else None
    for p in periods:
        p.setdefault("rev_growth", None)
    return periods


# ---------------------------------------------------------------- 캐시 갱신
def collect(market: str, codes: list[str], infos: dict | None = None) -> dict[str, list]:
    path = os.path.join(C.STATE_DIR, f"fin_{market.lower()}.json")
    cache = read_json(path, {}) or {}
    now = now_kst()
    def age(c):
        try:
            return (now - datetime.fromisoformat(cache[c]["ts"])).days
        except Exception:
            return 999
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
                cache[c] = {"ts": now.isoformat(), "periods": hist}
    write_json(path, cache)
    log.info("재무 히스토리 %s: 갱신 %d / 보유 %d", market, len(stale), len(cache))
    return {c: cache[c]["periods"] for c in codes if c in cache}
