"""국내 데이터: 네이버 금융 (시총순위·PER·ROE·외국인비율 / 일봉 / 외국인·기관 순매매).
네이버 실패 시 일봉은 Yahoo(.KS/.KQ)로 폴백."""
import re
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

import config as C
from util import log, num, safe, session

ETF_PREFIX = ("KODEX", "TIGER", "KBSTAR", "RISE", "ACE", "SOL", "HANARO", "KOSEF", "ARIRANG", "PLUS",
              "KIWOOM", "TIMEFOLIO", "1Q", "WON", "BNK", "마이다스", "에셋플러스", "TRUSTON", "UNICORN",
              "KoAct", "ITF", "HK", "파워", "TREX", "VITA", "히어로즈", "DAISHIN343", "대신343", "KCGI", "FOCUS")


def _is_common_stock(name: str, code: str) -> bool:
    if name.startswith(ETF_PREFIX) or "스팩" in name or "ETN" in name or "리츠" in name:
        return False
    return code.endswith("0")  # 우선주 코드는 끝자리가 0 이 아님 (5,7,9,K 등)


def _market_sum_page(sosok: int, page: int) -> list[dict]:
    s = session()
    r = s.get("https://finance.naver.com/sise/sise_market_sum.naver",
              params={"sosok": sosok, "page": page}, timeout=20)
    r.encoding = "euc-kr"
    soup = BeautifulSoup(r.text, "lxml")
    table = soup.select_one("table.type_2")
    if table is None:
        title = soup.title.get_text(strip=True) if soup.title else ""
        raise ValueError(f"시총 표 없음 (HTTP {r.status_code}, {len(r.text)}자, 제목 '{title[:40]}', 최종URL {r.url[:80]})")
    headers = [th.get_text(strip=True) for th in table.select("thead th")]
    out = []
    for tr in table.select("tbody tr"):
        tds = tr.find_all("td")
        a = tr.select_one("a.tltle")
        if not a or len(tds) != len(headers):
            continue
        row = {h: td.get_text(" ", strip=True) for h, td in zip(headers, tds)}
        code = re.search(r"code=([0-9A-Z]{6})", a["href"]).group(1)
        out.append({
            "code": code, "name": a.get_text(strip=True), "market": "KOSPI" if sosok == 0 else "KOSDAQ",
            "price": num(row.get("현재가")), "chg_pct": num(row.get("등락률")) / 100,
            "mcap": num(row.get("시가총액")) * 1e8,  # 억원 → 원
            "foreign_ratio": num(row.get("외국인비율")), "volume": num(row.get("거래량")),
            "per": num(row.get("PER")), "roe": num(row.get("ROE")),
        })
    return out


def _mobile_market_value(market: str, top: int) -> list[dict]:
    """네이버 모바일 API (PC 페이지가 막힐 때 대체). 필드명이 바뀔 수 있어 방어적으로 읽음."""
    s = session()
    out, page = [], 1
    while len(out) < top * 1.3 and page <= 10:
        j = s.get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}", params={"page": page, "pageSize": 100},
                  headers={"Referer": "https://m.stock.naver.com/"}, timeout=20).json()
        items = j.get("stocks") or j.get("result") or []
        if not items:
            break
        for it in items:
            code = (it.get("itemCode") or it.get("reutersCode") or "")[:6]
            if it.get("stockEndType") not in (None, "stock") or not code:
                continue
            out.append({"code": code, "name": it.get("stockName") or it.get("itemName") or code,
                        "market": "KOSPI" if market == "KOSPI" else "KOSDAQ", "price": num(it.get("closePrice")),
                        "chg_pct": num(it.get("fluctuationsRatio")) / 100, "mcap": num(it.get("marketValue")) * 1e8,
                        "foreign_ratio": num(it.get("foreignRate") or it.get("foreignerRate")), "volume": num(it.get("accumulatedTradingVolume")),
                        "per": num(it.get("per")), "roe": num(it.get("roe"))})
        page += 1
        time.sleep(0.2)
    return out


def _krx_market_cap(market: str) -> list[dict]:
    """KRX 정보데이터시스템 (로그인 요구로 막힐 수 있음 — 확실하지 않음)."""
    from util import now_kst
    s = session()
    s.headers.update({"Referer": "http://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd"})
    for back in range(0, 7):
        day = (now_kst() - pd.Timedelta(days=back)).strftime("%Y%m%d")
        j = s.post("http://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd", timeout=20, data={
            "bld": "dbms/MDC/STAT/standard/MDCSTAT01501", "locale": "ko_KR", "mktId": "STK" if market == "KOSPI" else "KSQ",
            "trdDd": day, "share": "1", "money": "1", "csvxls_isNo": "false"}).json()
        rows = j.get("OutBlock_1") or []
        if rows:
            return [{"code": r["ISU_SRT_CD"], "name": r["ISU_ABBRV"], "market": market, "price": num(r.get("TDD_CLSPRC")),
                     "chg_pct": num(r.get("FLUC_RT")) / 100, "mcap": num(r.get("MKTCAP")), "foreign_ratio": None,
                     "volume": num(r.get("ACC_TRDVOL")), "per": None, "roe": None} for r in rows]
    return []


def universe() -> pd.DataFrame:
    """국내 유니버스: 네이버 PC → 네이버 모바일 API → KRX → 마지막 성공 캐시 순으로 시도."""
    import os
    from util import read_json, write_json
    cache_path = os.path.join(C.STATE_DIR, "kr_universe.json")
    rows, source = [], None
    for sosok, top in ((0, C.KR_TOP_KOSPI), (1, C.KR_TOP_KOSDAQ)):
        got, page = [], 1
        while len(got) < top and page <= 40:
            batch = safe(lambda: _market_sum_page(sosok, page), [], f"naver 시총 {sosok}-{page}")
            if not batch:
                break
            got += [b for b in batch if _is_common_stock(b["name"], b["code"])]
            page += 1
            time.sleep(0.2)
        rows += got[:top]
    if rows:
        source = "네이버 PC"
    else:
        for name, fn in (("네이버 모바일", _mobile_market_value), ("KRX", lambda m, top: _krx_market_cap(m))):
            for mk, top in (("KOSPI", C.KR_TOP_KOSPI), ("KOSDAQ", C.KR_TOP_KOSDAQ)):
                got = safe(lambda: fn(mk, top), [], f"{name} 시총 {mk}") or []
                got = sorted([g for g in got if _is_common_stock(g["name"], g["code"]) and g["mcap"] == g["mcap"]],
                             key=lambda g: -g["mcap"])
                rows += got[:top]
            if rows:
                source = name
                break
    if rows:
        df = pd.DataFrame(rows).drop_duplicates("code")
        write_json(cache_path, df.to_dict("records"))
    else:
        cached = read_json(cache_path, []) or []
        df, source = pd.DataFrame(cached), "캐시"
        if df.empty:
            log.warning("국내 유니버스 확보 실패 (네이버·KRX 모두 응답 없음)")
            return pd.DataFrame(columns=["code", "name", "market", "price", "chg_pct", "mcap", "foreign_ratio", "volume", "per", "roe", "pbr"])
    for col in ("per", "roe", "foreign_ratio"):
        if col not in df:
            df[col] = np.nan
    df["pbr"] = df["per"] * df["roe"] / 100     # PBR ≈ PER × ROE (BPS = EPS / ROE)
    log.info("국내 유니버스 %d 종목 (출처: %s)", len(df), source)
    return df


def _naver_ohlcv(code: str, count: int = 300) -> pd.DataFrame:
    s = session()
    r = s.get("https://fchart.stock.naver.com/sise.nhn",
              params={"symbol": code, "timeframe": "day", "count": count, "requestType": 0}, timeout=20)
    rows = re.findall(r'data="([^"]+)"', r.text)
    recs = []
    for x in rows:
        d, o, h, l, c, v = x.split("|")
        recs.append((pd.to_datetime(d), float(o), float(h), float(l), float(c), float(v)))
    df = pd.DataFrame(recs, columns=["date", "open", "high", "low", "close", "volume"]).set_index("date")
    df = df[df["close"] > 0]
    # 거래정지 등으로 시가가 0 인 날 보정
    for col in ("open", "high", "low"):
        df.loc[df[col] <= 0, col] = df["close"]
    return df


def _yahoo_ohlcv(code: str, market: str) -> pd.DataFrame:
    import yfinance as yf
    t = f"{code}.KS" if market == "KOSPI" else f"{code}.KQ"
    d = yf.Ticker(t).history(period="2y", auto_adjust=False)
    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    d.index = pd.to_datetime(d.index).tz_localize(None)
    return d


def ohlcv_one(code: str, market: str) -> pd.DataFrame | None:
    df = safe(lambda: _naver_ohlcv(code), None, f"naver 일봉 {code}")
    if df is None or len(df) < 60:
        df = safe(lambda: _yahoo_ohlcv(code, market), None, f"yahoo 일봉 {code}")
    return df if df is not None and len(df) >= 60 else None


def _flows_page(code: str, page: int) -> list[dict]:
    s = session()
    r = s.get("https://finance.naver.com/item/frgn.naver", params={"code": code, "page": page},
              headers={"Referer": f"https://finance.naver.com/item/main.naver?code={code}"}, timeout=20)
    r.encoding = "euc-kr"
    soup = BeautifulSoup(r.text, "lxml")
    out = []
    for tr in soup.select("table.type2 tr"):
        tds = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(tds) < 9 or not re.match(r"\d{4}\.\d{2}\.\d{2}", tds[0]):
            continue
        out.append({"date": pd.to_datetime(tds[0], format="%Y.%m.%d"), "close": num(tds[1]),
                    "volume": num(tds[4]), "inst": num(tds[5]), "foreign": num(tds[6]),
                    "foreign_hold": num(tds[7]), "foreign_ratio": num(tds[8])})
    return out


def _flows_mobile(code: str, size: int = 60) -> list[dict]:
    """네이버 모바일 투자자별 매매동향 (PC 페이지 차단 시 대체, 필드명 방어적으로 읽음)."""
    j = session().get(f"https://m.stock.naver.com/api/stock/{code}/trend", params={"pageSize": size},
                      headers={"Referer": "https://m.stock.naver.com/"}, timeout=20).json()
    items = j if isinstance(j, list) else (j.get("result") or j.get("trends") or [])
    out = []
    for it in items:
        d = str(it.get("bizdate") or it.get("localTradedAt") or "")[:10].replace("-", "")
        if len(d) != 8:
            continue
        out.append({"date": pd.to_datetime(d, format="%Y%m%d"), "close": num(it.get("closePrice")),
                    "volume": num(it.get("accumulatedTradingVolume")), "inst": num(it.get("organPureBuyQuant")),
                    "foreign": num(it.get("foreignerPureBuyQuant")), "foreign_hold": None,
                    "foreign_ratio": num(it.get("foreignerHoldRatio"))})
    return out


FLOW_MODE = {"mode": None}


def flows_one(code: str) -> pd.DataFrame | None:
    """외국인·기관 순매매 이력: state/flows/{code}.json 에 누적 (최초 약 1년, 이후 최근 1~2페이지만 갱신)."""
    import os
    from util import read_json, write_json
    path = os.path.join(C.STATE_DIR, "flows", f"{code}.json")
    cached = read_json(path, None)
    pages = C.KR_FLOW_PAGES if cached else C.KR_FLOW_HIST_PAGES
    rows = []
    if FLOW_MODE["mode"] != "mobile":
        for p in range(1, pages + 1):
            got = safe(lambda: _flows_page(code, p), [], f"naver 수급 {code}")
            if not got:
                break
            rows += got
            time.sleep(0.1)
    if not rows:
        rows = safe(lambda: _flows_mobile(code, 60 if cached else 240), [], f"naver 모바일 수급 {code}") or []
        if rows and FLOW_MODE["mode"] is None:
            FLOW_MODE["mode"] = "mobile"
            log.warning("네이버 PC 수급 페이지 접근 불가 → 모바일 API 사용")
    old = pd.DataFrame(cached) if cached else pd.DataFrame()
    if not old.empty:
        old["date"] = pd.to_datetime(old["date"])
    new = pd.DataFrame(rows)
    df = pd.concat([old, new]) if not new.empty else old
    if df.empty:
        return None
    df = df.drop_duplicates("date", keep="last").set_index("date").sort_index().tail(500)
    write_json(path, [{"date": i.strftime("%Y-%m-%d"), **{k: (None if v != v else v) for k, v in r.items()}}
                      for i, r in df.iterrows()])
    return df


def sectors() -> dict:
    """네이버 업종 분류: 종목코드 → 업종명 (30일 캐시)."""
    import os
    from util import now_kst, read_json, write_json
    path = os.path.join(C.STATE_DIR, "kr_sectors.json")
    cache = read_json(path, {}) or {}
    if cache.get("_date", "")[:7] == now_kst().strftime("%Y-%m") and len(cache) > 500:
        return cache
    s = session()
    r = s.get("https://finance.naver.com/sise/sise_group.naver", params={"type": "upjong"}, timeout=20)
    r.encoding = "euc-kr"
    groups = re.findall(r'sise_group_detail\.naver\?type=upjong&(?:amp;)?no=(\d+)"[^>]*>([^<]+)</a>', r.text)
    out = {"_date": now_kst().strftime("%Y-%m-%d")}
    for no, name in groups:
        rr = safe(lambda: s.get("https://finance.naver.com/sise/sise_group_detail.naver",
                                params={"type": "upjong", "no": no}, timeout=20), None, f"업종 {name}")
        if rr is None:
            continue
        rr.encoding = "euc-kr"
        for code in set(re.findall(r"/item/main\.naver\?code=([0-9A-Z]{6})", rr.text)):
            out[code] = name.strip()
        time.sleep(0.15)
    if len(out) > 100:
        write_json(path, out)
        log.info("국내 업종 분류 %d 종목", len(out) - 1)
        return out
    return cache


def _yahoo_batch(uni: pd.DataFrame) -> dict:
    import yfinance as yf
    tick = {(f"{c}.KS" if m == "KOSPI" else f"{c}.KQ"): c for c, m in zip(uni["code"], uni["market"])}
    out = {}
    keys = list(tick)
    for i in range(0, len(keys), 100):
        chunk = keys[i:i + 100]
        df = safe(lambda: yf.download(chunk, period="2y", interval="1d", auto_adjust=False, group_by="ticker",
                                      threads=True, progress=False), None, "yahoo 국내 일봉")
        if df is None:
            continue
        for tk in chunk:
            try:
                d = df[tk].rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
                d.index = pd.to_datetime(d.index).tz_localize(None)
                d = d[d["close"] > 0]
                if len(d) >= 60:
                    out[tick[tk]] = d
            except Exception:
                pass
        time.sleep(1)
    return out


def bulk(uni: pd.DataFrame, with_flows=True) -> tuple[dict, dict]:
    prices, flows = {}, {}
    recs = uni.to_dict("records")
    # 네이버 일봉 접근 가능 여부를 앞 3종목으로 확인 → 막혀 있으면 Yahoo 일괄 다운로드
    probe = [safe(lambda r=r: _naver_ohlcv(r["code"]), None, f"naver 일봉 {r['code']}") for r in recs[:3]]
    naver_ok = any(p is not None and len(p) >= 60 for p in probe)
    if not naver_ok:
        log.warning("네이버 일봉 접근 불가 → Yahoo(.KS/.KQ) 일괄 다운로드로 대체")
        prices = _yahoo_batch(uni)

    def job(row):
        code, mkt = row["code"], row["market"]
        p = (ohlcv_one(code, mkt) if naver_ok else None)
        f = flows_one(code) if with_flows else None
        return code, p, f

    with ThreadPoolExecutor(C.MAX_WORKERS) as ex:
        for code, p, f in ex.map(job, recs):
            if p is not None:
                prices[code] = p
            if f is not None:
                flows[code] = f
    log.info("국내 일봉 %d / 수급 %d 종목 수집", len(prices), len(flows))
    return prices, flows


def index_ohlcv() -> dict:
    """KOSPI / KOSDAQ 지수 일봉 (상대강도 계산용)."""
    out = {}
    for sym, key in (("KOSPI", "KOSPI"), ("KOSDAQ", "KOSDAQ")):
        df = safe(lambda: _naver_ohlcv(sym, 300), None, f"naver 지수 {sym}")
        if df is not None and len(df):
            out[key] = df
    return out
