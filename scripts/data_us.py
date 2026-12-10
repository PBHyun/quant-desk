"""미국 데이터: 유니버스(위키피디아 S&P500·나스닥100), 일봉·펀더멘털(Yahoo Finance)."""
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor

import re

import pandas as pd

import config as C
from util import log, now_kst, read_json, safe, session, write_json

UNI_CACHE = os.path.join(C.STATE_DIR, "us_universe.json")
FUND_CACHE = os.path.join(C.STATE_DIR, "us_fundamentals.json")


def _wiki_table(url: str, sym_cols=("Symbol", "Ticker")) -> pd.DataFrame:
    html = session().get(url, timeout=30).text
    for tb in pd.read_html(io.StringIO(html)):
        if isinstance(tb.columns, pd.MultiIndex):
            tb.columns = [" ".join(str(x) for x in c if "Unnamed" not in str(x)).strip() for c in tb.columns]
        cols = {str(c).strip(): c for c in tb.columns}
        sym = next((cols[c] for c in cols if c in sym_cols or c.split(" ")[0] in sym_cols), None)
        if sym is None or len(tb) < 80:
            continue
        name = next((cols[c] for c in cols if c.startswith(("Security", "Company"))), None)
        sec = next((cols[c] for c in cols if c.lower().startswith("gics sector")), None)
        codes = tb[sym].astype(str).str.strip()
        if codes.str.len().median() > 6:   # 티커 열이 아닌 표
            continue
        return pd.DataFrame({"code": codes.str.replace(".", "-", regex=False),
                             "name": tb[name] if name is not None else codes,
                             "sector": tb[sec] if sec is not None else ""})
    raise ValueError("table not found")


def _nasdaq100_api() -> pd.DataFrame:
    """위키 표가 바뀌었을 때 대체: Nasdaq 공개 목록 API."""
    j = session().get("https://api.nasdaq.com/api/quote/list-type/nasdaq100", timeout=30,
                      headers={"Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com",
                               "Referer": "https://www.nasdaq.com/"}).json()
    rows = ((j.get("data") or {}).get("data") or {}).get("rows") or []
    if len(rows) < 80:
        raise ValueError(f"Nasdaq-100 목록 {len(rows)}건")
    return pd.DataFrame({"code": [r["symbol"].replace(".", "-") for r in rows],
                         "name": [r.get("companyName") or r["symbol"] for r in rows], "sector": ""})


def _nasdaq_screener(ex: str = "nasdaq", min_mcap: float = 2e9) -> pd.DataFrame:
    """Nasdaq 스크리너(전 종목, 시총 포함)에서 지정 거래소(nasdaq·nyse)의 시총 하한 이상 보통주."""
    j = session().get("https://api.nasdaq.com/api/screener/stocks", timeout=60,
                      params={"tableonly": "true", "download": "true", "exchange": ex},
                      headers={"Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com",
                               "Referer": "https://www.nasdaq.com/"}).json()
    rows = ((j.get("data") or {}).get("rows") or [])
    out = []
    for r in rows:
        sym = (r.get("symbol") or "").strip()
        nm = r.get("name") or sym
        try:
            mcap = float(str(r.get("marketCap") or "0").replace(",", "") or 0)
        except ValueError:
            mcap = 0
        if not sym or any(ch in sym for ch in "^/ ") or mcap < min_mcap:
            continue
        if re.search(r"warrant|right|unit|preferred|depositary shares? each representing a fraction|notes due", nm, re.I):
            continue
        out.append({"code": sym.replace(".", "-"), "name": re.sub(r"\s+(Common Stock|Ordinary Shares|American Depositary Shares).*$", "", nm).strip(),
                    "sector": r.get("sector") or "", "mcap": mcap})
    if len(out) < 20:
        raise ValueError(f"스크리너 결과 {len(out)}건")
    return pd.DataFrame(out).sort_values("mcap", ascending=False)


def _watchlist() -> list[str]:
    import os
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), C.US_WATCHLIST_FILE)
    if not os.path.exists(p):
        return []
    out = []
    for line in open(p, encoding="utf-8"):
        t = line.split("#")[0].strip().upper()
        if t:
            out.append(t.replace(".", "-"))
    return out


def universe() -> pd.DataFrame:
    frames = []
    if C.US_INCLUDE_SP500:
        df = safe(lambda: _wiki_table("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"), None, "S&P500 목록")
        if df is not None:
            df["index"] = "S&P500"
            frames.append(df)
    if C.US_INCLUDE_NDX:
        df = safe(lambda: _wiki_table("https://en.wikipedia.org/wiki/Nasdaq-100", ("Ticker", "Symbol", "Ticker symbol")), None, "NDX 목록(위키)")
        if df is None:
            df = safe(_nasdaq100_api, None, "NDX 목록(Nasdaq)")
        if df is not None:
            df["index"] = "NDX"
            frames.append(df)
    if frames:
        uni = pd.concat(frames).drop_duplicates("code")
        for ex, (mn, mx) in C.US_SCREEN.items():
            scr = safe(lambda: _nasdaq_screener(ex, mn), None, f"스크리너 {ex}")
            if scr is None:
                continue
            scr = scr[~scr["code"].isin(set(uni["code"]))].head(mx)[["code", "name", "sector"]]
            scr["index"] = "나스닥" if ex == "nasdaq" else "NYSE"
            uni = pd.concat([uni, scr], ignore_index=True)
            log.info("스크리너 추가 %s %d 종목 (시총 %.0f억$ 이상)", ex, len(scr), mn / 1e8)
        manual = list(dict.fromkeys(C.US_EXTRA + _watchlist()))
        extra = pd.DataFrame({"code": [t for t in manual if t not in set(uni["code"])]})
        extra["name"], extra["sector"], extra["index"] = extra["code"], "", "추가"
        uni = pd.concat([uni, extra], ignore_index=True)
        write_json(UNI_CACHE, uni.to_dict("records"))
    else:
        cached = read_json(UNI_CACHE, [])
        log.warning("미국 유니버스 캐시 사용 (%d)", len(cached))
        uni = pd.DataFrame(cached)
    uni["market"] = "US"
    log.info("미국 유니버스 %d 종목", len(uni))
    return uni


def prices(tickers: list[str], period: str = "2y") -> dict[str, pd.DataFrame]:
    import yfinance as yf
    out = {}
    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        df = safe(lambda: yf.download(chunk, period=period, interval="1d", auto_adjust=True,
                                      group_by="ticker", threads=True, progress=False), None, "yahoo 일봉")
        if df is None:
            continue
        for t in chunk:
            try:
                d = df[t].rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
                d.index = pd.to_datetime(d.index).tz_localize(None)
                if len(d) >= 60:
                    out[t] = d
            except Exception:
                pass
        time.sleep(1)
    log.info("미국 일봉 %d 종목 수집", len(out))
    return out


FUND_FIELDS = ["trailingPE", "forwardPE", "priceToBook", "returnOnEquity", "returnOnAssets", "profitMargins",
               "operatingMargins", "grossMargins", "earningsGrowth", "earningsQuarterlyGrowth", "revenueGrowth",
               "debtToEquity", "freeCashflow", "marketCap", "dividendYield", "pegRatio", "trailingPegRatio",
               "heldPercentInstitutions", "targetMeanPrice", "recommendationMean", "numberOfAnalystOpinions",
               "bookValue", "trailingEps", "forwardEps", "sector", "industry", "shortName", "currentRatio",
               "enterpriseToEbitda", "beta", "sharesOutstanding", "totalRevenue", "dividendRate",
               "earningsTimestamp", "earningsTimestampStart", "earningsTimestampEnd"]


def _info(t: str) -> dict:
    import yfinance as yf
    info = yf.Ticker(t).info or {}
    return {k: info.get(k) for k in FUND_FIELDS}


def fundamentals(tickers: list[str]) -> dict[str, dict]:
    """하루 1회만 새로 받고 나머지는 캐시 (Yahoo 호출 제한 대응)."""
    cache = read_json(FUND_CACHE, {}) or {}
    today = now_kst().strftime("%Y-%m-%d")
    if cache.get("_date") == today and len(cache) > len(tickers) * 0.7:
        log.info("미국 펀더멘털 캐시 사용 (%s)", today)
        return cache
    fresh = {"_date": today}

    def job(t):
        time.sleep(0.15)
        return t, safe(lambda: _info(t), None, f"info {t}")

    with ThreadPoolExecutor(6) as ex:
        for t, d in ex.map(job, tickers):
            if d and any(v is not None for v in d.values()):
                fresh[t] = d
            elif t in cache:
                fresh[t] = cache[t]
    write_json(FUND_CACHE, fresh)
    log.info("미국 펀더멘털 %d 종목", len(fresh) - 1)
    return fresh
