"""미국 데이터: 유니버스(위키피디아 S&P500·나스닥100), 일봉·펀더멘털(Yahoo Finance)."""
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor

import re

import pandas as pd
import requests

import config as C
from util import UA, log, now_kst, read_json, safe, session, write_json

UNI_CACHE = os.path.join(C.STATE_DIR, "us_universe.json")
# (12/21) 구성별 마지막 성공 목록. Nasdaq API 가 GitHub 서버에 응답하지 않을 때(12/18~) 축소된 목록이
# us_universe.json 을 덮어써 나스닥·NYSE·나스닥100 이 통째로 빠지던 문제를 막음.
UNI_PARTS = os.path.join(C.STATE_DIR, "us_universe_parts.json")
UNI_PART_MAX_AGE = 45      # 저장본을 대신 쓸 수 있는 최대 일수 (지수 구성은 분기마다 바뀜)
FUND_CACHE = os.path.join(C.STATE_DIR, "us_fundamentals.json")


_NASDAQ_DOWN = False       # 이번 실행에서 api.nasdaq.com 이 응답하지 않았으면 나머지 요청은 바로 건너뜀


def _nasdaq_json(url: str, params: dict | None = None) -> dict:
    """api.nasdaq.com 은 재시도 없이 짧게 한 번만 (12/22). GitHub 서버에 응답하지 않아(12/18~) 재시도로 10분씩 쓰던 문제."""
    global _NASDAQ_DOWN
    if _NASDAQ_DOWN:
        raise RuntimeError("api.nasdaq.com 무응답 → 건너뜀")
    try:
        resp = requests.get(url, params=params, timeout=(5, 12),
                            headers={"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                                     "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"})
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError):
        _NASDAQ_DOWN = True
        raise


def _wiki_table(url: str, sym_cols=("Symbol", "Ticker")) -> pd.DataFrame:
    html = session().get(url, timeout=30).text
    for tb in pd.read_html(io.StringIO(html)):
        if isinstance(tb.columns, pd.MultiIndex):
            tb.columns = [" ".join(str(x) for x in c if "Unnamed" not in str(x)).strip() for c in tb.columns]
        # (12/21) 머리글 각주 '[1]' 제거 — 'Ticker[7]' 같은 머리글 때문에 나스닥100 표를 못 찾던 문제
        cols = {re.sub(r"\[[^\]]*\]", "", str(c)).strip(): c for c in tb.columns}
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
    j = _nasdaq_json("https://api.nasdaq.com/api/quote/list-type/nasdaq100")
    rows = ((j.get("data") or {}).get("data") or {}).get("rows") or []
    if len(rows) < 80:
        raise ValueError(f"Nasdaq-100 목록 {len(rows)}건")
    return pd.DataFrame({"code": [r["symbol"].replace(".", "-") for r in rows],
                         "name": [r.get("companyName") or r["symbol"] for r in rows], "sector": ""})


def _slickcharts_ndx() -> pd.DataFrame:
    """대체 출처(12/22): Slickcharts 나스닥100 구성표. 2026-12-21 정기 변경(5종목 교체)이 반영된 것을 확인하고 채택."""
    resp = requests.get("https://www.slickcharts.com/nasdaq100", timeout=(5, 25), headers={"User-Agent": UA})
    resp.raise_for_status()
    known = {r["code"]: r.get("sector") or "" for p in (read_json(UNI_PARTS, {}) or {}).values() if isinstance(p, dict)
             for r in p.get("rows") or []}
    for tb in pd.read_html(io.StringIO(resp.text)):
        if {"Symbol", "Company"} <= {str(c) for c in tb.columns} and 95 <= len(tb) <= 110:
            codes = tb["Symbol"].astype(str).str.strip().str.replace(".", "-", regex=False)
            return pd.DataFrame({"code": codes, "name": tb["Company"].astype(str), "sector": [known.get(c, "") for c in codes]})
    raise ValueError("Slickcharts 나스닥100 표 없음")


def _nasdaq_screener(ex: str = "nasdaq", min_mcap: float = 2e9) -> pd.DataFrame:
    """Nasdaq 스크리너(전 종목, 시총 포함)에서 지정 거래소(nasdaq·nyse)의 시총 하한 이상 보통주."""
    j = _nasdaq_json("https://api.nasdaq.com/api/screener/stocks", {"tableonly": "true", "download": "true", "exchange": ex})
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


YAHOO_EX = {"nasdaq": ["NMS", "NGM", "NCM"], "nyse": ["NYQ"]}


def _yahoo_screener(ex: str = "nasdaq", min_mcap: float = 2e9) -> pd.DataFrame:
    """대체 출처(12/22): Yahoo 스크리너에서 거래소별 시총 하한 이상 보통주. 업종은 저장본에 있으면 그 값."""
    import yfinance as yf
    from yfinance import EquityQuery as Q
    q = Q("and", [Q("is-in", ["exchange"] + YAHOO_EX[ex]), Q("gte", ["intradaymarketcap", min_mcap])])
    known = {r["code"]: r.get("sector") or "" for p in (read_json(UNI_PARTS, {}) or {}).values() if isinstance(p, dict)
             for r in p.get("rows") or []}
    out, off, total = {}, 0, 1
    while off < min(total, 2500):
        for att in range(3):       # 가끔 30초 시간 초과가 나서 쪽마다 최대 3번
            try:
                res = yf.screen(q, offset=off, size=250, sortField="intradaymarketcap", sortAsc=False)
                break
            except Exception:  # noqa: BLE001
                if att == 2:
                    raise
                time.sleep(3 * (att + 1))
        total, quotes = int(res.get("total") or 0), res.get("quotes") or []
        if not quotes:
            break
        for x in quotes:
            sym, nm = (x.get("symbol") or "").strip(), x.get("longName") or x.get("shortName") or ""
            mcap = x.get("marketCap") or 0
            if not sym or x.get("quoteType") != "EQUITY" or mcap < min_mcap or re.search(r"-(P[A-Z]?|W[TS]?|U|UN|R|RT)$|[.^/ ]", sym):
                continue
            if re.search(r"warrant|\brights?\b|\bunits?\b|preferred|\bpfd\b|notes due|% ", nm + (f" {x.get('shortName') or ''}" if len(sym) >= 5 else ""), re.I):
                continue
            adv = (x.get("averageDailyVolume3Month") or 0) * (x.get("regularMarketPrice") or 0)
            if adv < 3e6:          # 하루 거래대금 300만$ 미만 제외 — ADR 비율 오류로 시총이 부풀려진 소형주 방지
                continue
            out[sym] = {"code": sym, "name": nm or sym, "sector": known.get(sym, ""), "mcap": float(mcap)}
        off += len(quotes)
        time.sleep(0.5)
    every = set(out) | set(known)
    for sym in [x for x in out if "-" in x]:      # 같은 회사 다른 주식 종류(BRK-A·HEI-A 등)는 하나만
        root = sym.split("-")[0]
        if root in every or (sym not in known and any(k.startswith(root + "-") and k != sym for k in every)):
            out.pop(sym)
    if len(out) < 100:
        raise ValueError(f"Yahoo 스크리너 결과 {len(out)}건")
    return pd.DataFrame(list(out.values())).sort_values("mcap", ascending=False)


def _screener(ex: str, min_mcap: float) -> pd.DataFrame:
    d = safe(lambda: _nasdaq_screener(ex, min_mcap), None, f"Nasdaq 스크리너 {ex}")
    return d if d is not None else _yahoo_screener(ex, min_mcap)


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


def _part(name: str, fetch, min_rows: int, label: str) -> tuple[pd.DataFrame | None, str]:
    """구성(sp500·ndx·nasdaq·nyse)별로 새로 받고, 실패하거나 너무 적으면 마지막 성공 저장본을 씀.
    반환: (DataFrame 또는 None, 출처 설명)."""
    parts = read_json(UNI_PARTS, {}) or {}
    df = safe(fetch, None, label)
    if df is not None and len(df) >= min_rows:
        parts[name] = {"at": now_kst().strftime("%Y-%m-%d"),
                       "rows": df[["code", "name", "sector"]].fillna("").to_dict("records")}
        write_json(UNI_PARTS, parts)
        return df, "새로 받음"
    got = parts.get(name) or {}
    rows, at = got.get("rows") or [], got.get("at")
    if rows and at:
        age = (now_kst().date() - pd.Timestamp(at).date()).days
        if age <= UNI_PART_MAX_AGE:
            log.warning("미국 유니버스 %s: 수집 실패 → %s 저장본 %d종목 사용 (%d일 전)", label, at, len(rows), age)
            return pd.DataFrame(rows), f"저장본 {at}"
        log.warning("미국 유니버스 %s: 저장본이 %d일 지나 사용 안 함", label, age)
    return None, "없음"


def universe() -> pd.DataFrame:
    frames, src = [], {}   # src: 구성별 출처(새로 받음 / 저장본 날짜)
    if C.US_INCLUDE_SP500:
        df, src["S&P500"] = _part("sp500", lambda: _wiki_table("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"), 450, "S&P500 목록")
        if df is not None:
            df["index"] = "S&P500"
            frames.append(df)
    ndx = set()
    if C.US_INCLUDE_NDX:
        # (12/12) Nasdaq 공식 목록 1순위 / (12/22) 위키에서 표가 없어져 2순위를 Slickcharts 로 / (12/21) 둘 다 안 되면 마지막 성공 저장본
        def _ndx():
            d = safe(_nasdaq100_api, None, "NDX 목록(Nasdaq)")
            if d is None:
                d = _slickcharts_ndx()
            return d
        df, src["나스닥100"] = _part("ndx", _ndx, 90, "NDX 목록")
        if df is not None:
            ndx = set(df["code"])
            df["index"] = "NDX"
            frames.append(df)
    if frames:
        uni = pd.concat(frames).drop_duplicates("code")
        uni["ndx"] = uni["code"].isin(ndx)   # (12/13) 나스닥100 소속 표시 — S&P500 과 겹치는 종목도 스크리너 '나스닥100' 에 나오게
        for ex, (mn, mx) in C.US_SCREEN.items():
            scr, src[ex] = _part(ex, lambda ex=ex, mn=mn: _screener(ex, mn), 20, f"스크리너 {ex}")
            if scr is None:
                continue
            scr = scr[~scr["code"].isin(set(uni["code"]))].head(mx)[["code", "name", "sector"]]
            scr["index"] = "나스닥" if ex == "nasdaq" else "NYSE"
            uni = pd.concat([uni, scr], ignore_index=True)
            log.info("스크리너 추가 %s %d 종목 (시총 %.0f억$ 이상, %s)", ex, len(scr), mn / 1e8, src[ex])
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
    uni["ndx"] = uni["ndx"].fillna(False).astype(bool) if "ndx" in uni else (uni["index"] == "NDX")
    log.info("미국 유니버스 %d 종목 (나스닥100 %d) · 출처 %s", len(uni), int(uni["ndx"].sum()),
             ", ".join(f"{k} {v}" for k, v in src.items()) or "전체 캐시")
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
    import yf_gap
    out = safe(lambda: yf_gap.fill(out, "US", "미국 종목"), out, "미국 일봉 누락 보정") or out
    log.info("미국 일봉 %d 종목 수집", len(out))
    return out


FUND_FIELDS = ["trailingPE", "forwardPE", "priceToBook", "returnOnEquity", "returnOnAssets", "profitMargins",
               "operatingMargins", "grossMargins", "earningsGrowth", "earningsQuarterlyGrowth", "revenueGrowth",
               "debtToEquity", "freeCashflow", "marketCap", "dividendYield", "pegRatio", "trailingPegRatio",
               "heldPercentInstitutions", "targetMeanPrice", "recommendationMean", "numberOfAnalystOpinions",
               "bookValue", "trailingEps", "forwardEps", "sector", "industry", "shortName", "currentRatio",
               "enterpriseToEbitda", "beta", "sharesOutstanding", "totalRevenue", "dividendRate",
               "earningsTimestamp", "earningsTimestampStart", "earningsTimestampEnd", "isEarningsDateEstimate",
               "currency", "financialCurrency"]


def _info(t: str) -> dict:
    import yfinance as yf
    info = yf.Ticker(t).info or {}
    return {k: info.get(k) for k in FUND_FIELDS}


INFO_PER_RUN = 400        # 한 번 실행에 Yahoo info 를 새로 받는 최대 종목 수 (오래된 것부터)
INFO_MAX_AGE = 10         # 이보다 오래된 캐시는 버림(일). 호출 제한으로 못 받아도 그 전까지는 캐시 사용
INFO_RL_STOP = 12         # 'Too Many Requests' 가 이만큼 나오면 이번 실행은 그만 받고 캐시 사용


def fundamentals(tickers: list[str]) -> dict[str, dict]:
    """종목별 받은 날짜를 기록해 오래된 것부터 최대 INFO_PER_RUN 개만 새로 받음 (하루 2회 실행 → 약 1~2일 주기).
    Yahoo 호출 제한이 반복되면 중단하고 캐시를 씀. 941종목을 매번 다 받다가 46분 걸리던 문제 대응."""
    import threading
    cache = read_json(FUND_CACHE, {}) or {}
    today = now_kst().strftime("%Y-%m-%d")
    ts = cache.get("_ts") or {t: cache.get("_date") for t in cache if not t.startswith("_")}

    def age(t):
        try:
            return (pd.Timestamp(today) - pd.Timestamp(ts[t])).days if t in cache and ts.get(t) else 999
        except Exception:
            return 999

    # 재무 통화를 아직 모르는 종목 중, 재무제표 EPS 와 달러 EPS 가 어긋나는(=외국 통화 의심) 종목을 먼저 받음
    import data_fin
    odd = data_fin.currency_suspects(cache)
    due = sorted([t for t in tickers if age(t) >= 1 or t in odd], key=lambda t: (t in odd, age(t)), reverse=True)[:INFO_PER_RUN]
    rl, lock = {"n": 0}, threading.Lock()

    def job(t):
        if rl["n"] >= INFO_RL_STOP:
            return t, None
        time.sleep(0.25)
        try:
            return t, _info(t)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "Too Many" in msg or "Rate limit" in msg:
                with lock:
                    rl["n"] += 1
                    if rl["n"] == INFO_RL_STOP:
                        log.warning("Yahoo 호출 제한 %d회 → 이번 실행은 펀더멘털 갱신 중단, 캐시 사용", INFO_RL_STOP)
                time.sleep(3)
            else:
                log.warning("실패 info %s: %s", t, msg[:120])
            return t, None

    got = 0
    with ThreadPoolExecutor(4) as ex:
        for t, d in ex.map(job, due):
            if d and any(v is not None for v in d.values()):
                cache[t], ts[t] = d, today
                got += 1
    out = {"_date": today}
    for t in tickers:
        if t in cache and age(t) <= INFO_MAX_AGE:
            out[t] = cache[t]
    out["_ts"] = {t: ts[t] for t in out if not t.startswith("_") and ts.get(t)}
    # 캐시는 요청 종목만이 아니라 기존 전체를 유지하며 덧붙여 저장 (12/21: 테마 추가종목 4개만 따로 부르자
    # 캐시가 4종목으로 덮여 쓰이던 문제). 너무 오래된 것만 정리.
    keep = {"_date": today}
    for t, v in cache.items():
        if not t.startswith("_") and age(t) <= INFO_MAX_AGE:
            keep[t] = v
    keep["_ts"] = {t: ts[t] for t in keep if not t.startswith("_") and ts.get(t)}
    write_json(FUND_CACHE, keep)
    log.info("미국 펀더멘털: 갱신 %d / 대상 %d / 보유 %d (호출 제한 %d회)", got, len(due), len(out) - 2, rl["n"])
    return out
