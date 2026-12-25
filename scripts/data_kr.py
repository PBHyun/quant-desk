"""국내 데이터: 네이버 금융 (시총순위·PER·ROE·외국인비율 / 일봉 / 외국인·기관 순매매).
대체 경로: 공공데이터포털 금융위원회_주식시세정보(DATA_GO_KR_KEY, 전 영업일 종가) → Yahoo(.KS/.KQ).
수급: 집 PC 토스 수집기가 올린 state/toss_flows.json 을 최우선 사용. 그 다음 KRX(pykrx, 로그인 필요) → 네이버 모바일 → 네이버 PC."""
import os
import re
import threading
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


# ---------------------------------------------------------------- 공공데이터포털 (금융위원회_주식시세정보)
GOV_BASES = (  # (서비스 주소, 오퍼레이션) — 2026년 V2 개편으로 오퍼레이션 이름에도 _V2 가 붙음
    ("https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V2", "getStockPriceInfo_V2"),
    ("https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V2", "getStockPriceInfo"),
    ("https://apis.data.go.kr/1160100/service/GetStockSecuritiesInfoService", "getStockPriceInfo"))
GOV_STATE = {"base": None}


def _gov_key():
    import os
    from urllib.parse import unquote
    k = os.environ.get("DATA_GO_KR_KEY") or ""
    return unquote(k) if "%" in k else k      # 'Encoding' 키를 넣었어도 동작하도록 디코딩


def _gov(params: dict) -> tuple[list, int]:
    """한 번 성공한 주소를 기억해 재사용. 반환: (행 목록, 전체 건수)."""
    key = _gov_key()
    if not key:
        raise RuntimeError("DATA_GO_KR_KEY 없음")
    if not GOV_STATE["base"] and GOV_STATE.get("fail", 0) >= 3:   # 한 번도 성공 못 하고 3번 실패 → 이번 실행은 건너뜀(종목마다 재시도로 수십 분 낭비 방지)
        raise RuntimeError("공공데이터 시세: 이번 실행에서 연속 실패로 사용 중지")
    bases = [GOV_STATE["base"]] if GOV_STATE["base"] else list(GOV_BASES)
    errs = []
    for base in bases:
        try:
            r = session().get(f"{base[0]}/{base[1]}", timeout=30,
                              params={"serviceKey": key, "resultType": "json", **params})
            try:
                j = r.json()
            except ValueError:   # 키 오류는 JSON 이 아닌 XML 로 옴 (예: SERVICE_KEY_IS_NOT_REGISTERED_ERROR)
                msg = re.search(r"<(?:returnAuthMsg|errMsg|resultMsg)>([^<]+)<", r.text)
                raise RuntimeError(f"HTTP {r.status_code} {msg.group(1) if msg else r.text[:150]}")
            if "response" not in j:
                raise RuntimeError(f"응답 형식 다름: {str(j)[:200]}")
            hd = j["response"].get("header") or {}
            if str(hd.get("resultCode", "00")) not in ("00", "0"):
                raise RuntimeError(f"{hd.get('resultCode')} {hd.get('resultMsg')}")
            body = j["response"]["body"]
            items = (body.get("items") or {})
            items = items.get("item", []) if isinstance(items, dict) else []
            if isinstance(items, dict):
                items = [items]
            GOV_STATE["base"] = base
            return items, int(body.get("totalCount") or 0)
        except Exception as e:  # 키 오류·주소 변경 시 다음 주소
            errs.append(f"{base[1]} → {e}")
    GOV_STATE["fail"] = GOV_STATE.get("fail", 0) + 1
    raise RuntimeError("공공데이터 시세 호출 실패: " + " | ".join(errs))


def _gov_code(it):
    return str(it.get("srtnCd") or "").lstrip("A")[-6:]


def _gov_latest_date() -> str | None:
    from util import now_kst
    from datetime import timedelta
    for i in range(0, 12):
        d = (now_kst() - timedelta(days=i)).strftime("%Y%m%d")
        _, n = _gov({"basDt": d, "numOfRows": 1, "pageNo": 1, "mrktCls": "KOSPI"})
        if n > 0:
            return d
    return None


def _gov_market_cap(market: str, top: int) -> list[dict]:
    d = _gov_latest_date()
    if not d:
        return []
    items, _ = _gov({"basDt": d, "numOfRows": 4000, "pageNo": 1, "mrktCls": market})
    rows = [{"code": _gov_code(it), "name": it.get("itmsNm", ""), "market": market, "price": num(it.get("clpr")),
             "chg_pct": num(it.get("fltRt")) / 100, "mcap": num(it.get("mrktTotAmt")), "foreign_ratio": None,
             "volume": num(it.get("trqu")), "per": None, "roe": None} for it in items]
    return sorted([r for r in rows if len(r["code"]) == 6], key=lambda r: -(r["mcap"] if r["mcap"] == r["mcap"] else 0))[:top * 2]


def _gov_ohlcv(code: str, days: int = 450) -> pd.DataFrame | None:
    """days 를 늘리면 장기 일봉(신호 검증용)도 받음. 한 번에 최대 3,000행."""
    from util import now_kst
    from datetime import timedelta
    end = now_kst()
    items, _ = _gov({"likeSrtnCd": code, "beginBasDt": (end - timedelta(days=days)).strftime("%Y%m%d"),
                     "endBasDt": end.strftime("%Y%m%d"), "numOfRows": min(3000, int(days * 0.72) + 50), "pageNo": 1})
    recs = [(pd.to_datetime(it["basDt"], format="%Y%m%d"), num(it.get("mkp")), num(it.get("hipr")), num(it.get("lopr")),
             num(it.get("clpr")), num(it.get("trqu"))) for it in items if _gov_code(it) == code]
    if not recs:
        return None
    df = pd.DataFrame(recs, columns=["date", "open", "high", "low", "close", "volume"]).set_index("date").sort_index()
    df = df[~df.index.duplicated()]
    df = df[df["close"] > 0]
    for col in ("open", "high", "low"):
        df.loc[(df[col] <= 0) | df[col].isna(), col] = df["close"]
    return df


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
    """KRX 정보데이터시스템 시총 (로그인 또는 비로그인 조회가 될 때만, 아니면 [])."""
    if not krx_ok():
        return []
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


# ---------------------------------------------------------------- KRX Open API (openapi.krx.co.kr, 인증키 AUTH_KEY)
KRXAPI = "https://data-dbg.krx.co.kr/svc/apis"
KRXAPI_STATE = {"day": None, "fail": 0}


def _krxapi(path: str, bas_dd: str) -> list[dict]:
    import os
    key = os.environ.get("KRX_API_KEY")
    if not key:
        raise RuntimeError("KRX_API_KEY 없음")
    if KRXAPI_STATE["fail"] >= 3:
        raise RuntimeError("KRX Open API: 이번 실행에서 연속 실패로 사용 중지")
    r = session().get(f"{KRXAPI}/{path}", params={"basDd": bas_dd}, headers={"AUTH_KEY": key.strip()}, timeout=30)
    try:
        j = r.json()
    except ValueError:
        KRXAPI_STATE["fail"] += 1
        raise RuntimeError(f"HTTP {r.status_code} {r.text[:150]}")
    if r.status_code != 200 or "OutBlock_1" not in j:
        KRXAPI_STATE["fail"] += 1
        raise RuntimeError(f"HTTP {r.status_code} {str(j)[:200]}")
    return j["OutBlock_1"] or []


def _krxapi_day() -> str | None:
    """자료가 있는 가장 최근 거래일 (KRX Open API 는 보통 다음 날 아침 반영)."""
    from util import now_kst
    from datetime import timedelta
    if KRXAPI_STATE["day"]:
        return KRXAPI_STATE["day"]
    for i in range(0, 10):
        d = now_kst() - timedelta(days=i)
        if d.weekday() >= 5:
            continue
        try:      # 아직 집계 전인 날(당일 아침 등)은 KRX 가 500 오류를 주므로 전 거래일로 넘어감
            ok = _krxapi("sto/stk_bydd_trd", d.strftime("%Y%m%d"))
        except Exception as e:  # noqa: BLE001
            log.info("KRX Open API %s 자료 없음(%s) → 전 거래일 확인", d.strftime("%Y%m%d"), str(e)[:60])
            ok = False
        if ok:
            KRXAPI_STATE["day"] = d.strftime("%Y%m%d")
            return KRXAPI_STATE["day"]
    return None


def _krxapi_market_cap(market: str, top: int) -> list[dict]:
    d = _krxapi_day()
    if not d:
        return []
    items = _krxapi("sto/stk_bydd_trd" if market == "KOSPI" else "sto/ksq_bydd_trd", d)
    rows = []
    for it in items:
        code = str(it.get("ISU_CD") or it.get("ISU_SRT_CD") or "").strip()[-6:]
        rows.append({"code": code, "name": it.get("ISU_NM", ""), "market": market, "price": num(it.get("TDD_CLSPRC")),
                     "chg_pct": num(it.get("FLUC_RT")) / 100, "mcap": num(it.get("MKTCAP")), "foreign_ratio": None,
                     "volume": num(it.get("ACC_TRDVOL")), "per": None, "roe": None,
                     "sect": it.get("SECT_TP_NM") or None})
    rows = [r for r in rows if len(r["code"]) == 6 and "SPAC" not in (r["sect"] or "").upper()]
    return sorted(rows, key=lambda r: -(r["mcap"] if r["mcap"] == r["mcap"] else 0))[:top * 2]


def universe() -> pd.DataFrame:
    """국내 유니버스: KRX Open API(2027-01-29 종료) → KRX 웹(로그인/비로그인) → 공공데이터포털 → 네이버 PC → 네이버 모바일 → 마지막 성공 캐시."""
    import os
    from util import read_json, write_json
    cache_path = os.path.join(C.STATE_DIR, "kr_universe.json")
    rows, source = [], None
    from util import now_kst as _nk
    api_alive = _nk().strftime("%Y-%m-%d") <= C.KRX_OPENAPI_END
    if os.environ.get("KRX_API_KEY") and not api_alive:
        log.warning("KRX Open API 는 %s 종료 → 사용 안 함 (Secrets 의 KRX_API_KEY 삭제 가능, 공공데이터포털로 대체)", C.KRX_OPENAPI_END)
    if os.environ.get("KRX_API_KEY") and api_alive:
        for mk, top in (("KOSPI", C.KR_TOP_KOSPI), ("KOSDAQ", C.KR_TOP_KOSDAQ)):
            got = safe(lambda: _krxapi_market_cap(mk, top), [], f"KRX Open API 시총 {mk}") or []
            got = sorted([g for g in got if _is_common_stock(g["name"], g["code"]) and g["mcap"] == g["mcap"]], key=lambda g: -g["mcap"])
            rows += got[:top]
        if len(rows) >= (C.KR_TOP_KOSPI + C.KR_TOP_KOSDAQ) * 0.9:
            source = f"KRX Open API ({KRXAPI_STATE['day']})"
            # PER·ROE 는 네이버 PC 가 되면 보충 (안 되면 build 에서 DART 재무로 계산)
        else:
            rows = []
    if not rows:   # (12/12) Open API 다음 순서: KRX 웹(당일) → 공공데이터포털(전 영업일) → 네이버 PC → 네이버 모바일
        alts = ([("KRX", lambda m, top: _krx_market_cap(m))] if krx_ok() else []) + \
               ([("공공데이터포털", _gov_market_cap)] if _gov_key() else [])
        for name, fn in alts:
            for mk, top in (("KOSPI", C.KR_TOP_KOSPI), ("KOSDAQ", C.KR_TOP_KOSDAQ)):
                got = safe(lambda: fn(mk, top), [], f"{name} 시총 {mk}") or []
                got = sorted([g for g in got if _is_common_stock(g["name"], g["code"]) and g["mcap"] == g["mcap"]],
                             key=lambda g: -g["mcap"])
                rows += got[:top]
            if len(rows) >= (C.KR_TOP_KOSPI + C.KR_TOP_KOSDAQ) * 0.9:
                source = name
                break
            rows = []
    for sosok, top in ((0, C.KR_TOP_KOSPI), (1, C.KR_TOP_KOSDAQ)) if not rows else ():
        got, page = [], 1
        while len(got) < top and page <= 40:
            batch = safe(lambda: _market_sum_page(sosok, page), [], f"naver 시총 {sosok}-{page}")
            if not batch:
                break
            got += [b for b in batch if _is_common_stock(b["name"], b["code"])]
            page += 1
            time.sleep(0.2)
        rows += got[:top]
    if rows and not source:
        source = "네이버 PC"
    elif not rows:
        alts = [("네이버 모바일", _mobile_market_value)]
        for name, fn in alts:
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


def ohlcv_one(code: str, market: str, try_naver: bool = True) -> pd.DataFrame | None:
    df = safe(lambda: _naver_ohlcv(code), None, f"naver 일봉 {code}") if try_naver else None
    if (df is None or len(df) < 60) and _gov_key():
        df = safe(lambda: _gov_ohlcv(code), None, f"공공데이터 일봉 {code}")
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


# 네이버 모바일 API 속도 제한: 병렬 과다 호출 시 차단됨 → 전역 락으로 최소 간격 강제
_MOBILE_LOCK = threading.Lock()
_MOBILE_LAST = {"t": 0.0}
_MOBILE_MIN_INTERVAL = 0.35
_KRX_WARNED = {"no_creds": False, "empty": False}


def _krx_flows(code: str, days: int = 60) -> list[dict]:
    """KRX(pykrx) 투자자별 순매매량: 로그인(KRX_ID/KRX_PW) 없으면 [] 반환.
    get_market_trading_volume_by_date 일반 모드 컬럼: [기관합계, 기타법인, 개인, 외국인합계, 전체].
    flow.py는 foreign/inst 수량만 쓰고 foreign_ratio가 없어도 NaN→0으로 처리됨."""
    if not krx_ok():
        if not _KRX_WARNED["no_creds"]:
            _KRX_WARNED["no_creds"] = True
            log.warning("KRX 수급 건너뜀: KRX 로그인 실패 + 비로그인 조회도 안 됨 (12/25부터 비로그인 조회 가능 예정)")
        return []
    try:
        from pykrx import stock as _krx_stock
    except Exception as e:
        log.warning("KRX 수급 실패 %s: pykrx import 불가: %s", code, e)
        return []
    from datetime import timedelta
    from util import now_kst
    end = now_kst().date()
    start = end - timedelta(days=days)
    try:
        df = _krx_stock.get_market_trading_volume_by_date(
            start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), code)
    except Exception as e:
        log.warning("KRX 수급 실패 %s: %s", code, e)
        return []
    if df is None or df.empty:
        if not _KRX_WARNED["empty"]:
            _KRX_WARNED["empty"] = True
            log.warning("KRX 수급 빈 결과 %s (로그인/차단 확인 필요)", code)
        return []
    inst_col = next((c for c in ("기관합계", "기관") if c in df.columns), None)
    foreign_col = next((c for c in ("외국인합계", "외국인") if c in df.columns), None)
    if inst_col is None or foreign_col is None:
        log.warning("KRX 수급 %s: 컬럼 없음 %s (pykrx 형식 변경?)", code, list(df.columns))
        return []
    out = []
    for idx, row in df.iterrows():
        try:
            d = pd.to_datetime(idx)
        except Exception:
            continue
        out.append({"date": d, "close": None, "volume": None,
                    "inst": num(row[inst_col]) if inst_col else None,
                    "foreign": num(row[foreign_col]) if foreign_col else None,
                    "foreign_hold": None, "foreign_ratio": None, "src": "krx"})
    return out


def _flows_mobile(code: str, size: int = 60, before: str | None = None) -> list[dict]:
    """네이버 모바일 투자자별 매매동향 (필드명 방어적으로 읽음).
    전역 락으로 호출 간격 0.35초 이상 강제, 실패 시 최대 3회 재시도.
    pageSize는 60을 넘기면 서버가 빈 응답/타임아웃을 돌려주므로 60으로 상한을 둠 (2026-12-10 실측: 60 OK, 100/240 실패)."""
    size = min(int(size), 60)
    last_err = None
    for attempt in range(3):
        try:
            with _MOBILE_LOCK:      # 요청 '시작' 간격만 맞추고, 응답 대기는 잠금 밖에서 (느린 응답 하나가 전체를 막지 않게)
                now = time.monotonic()
                slot = max(now, _MOBILE_LAST["t"] + _MOBILE_MIN_INTERVAL)
                _MOBILE_LAST["t"] = slot
            if slot > now:
                time.sleep(slot - now)
            prm = {"pageSize": size, **({"bizdate": before} if before else {})}   # bizdate: 이 날짜 이전(과거) 페이지
            j = session().get(f"https://m.stock.naver.com/api/stock/{code}/trend", params=prm,
                              headers={"Referer": "https://m.stock.naver.com/"}, timeout=12).json()
            items = j if isinstance(j, list) else (j.get("result") or j.get("trends") or [])
            if not items:
                raise ValueError("빈 응답")
            out = []
            for it in items:
                d = str(it.get("bizdate") or it.get("localTradedAt") or "")[:10].replace("-", "")
                if len(d) != 8:
                    continue
                out.append({"date": pd.to_datetime(d, format="%Y%m%d"), "close": num(it.get("closePrice")),
                            "volume": num(it.get("accumulatedTradingVolume")), "inst": num(it.get("organPureBuyQuant")),
                            "foreign": num(it.get("foreignerPureBuyQuant")), "foreign_hold": None,
                            "foreign_ratio": num(it.get("foreignerHoldRatio"))})
            if not out:
                raise ValueError("파싱 결과 없음")
            return out
        except Exception as e:
            last_err = e
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))
    if not before:
        log.warning("네이버 모바일 수급 실패 %s: %s", code, last_err)
    return []


# ---------------- 수급 이력 소급 (12/21): 전 종목 약 1년까지 실행마다 조금씩 과거로 채움 ----------------
FLOW_BF_DAYS = 370                                          # 목표: 오늘부터 약 1년 전까지
FLOW_BF = {"calls": 0, "max": int(os.environ.get("QD_FLOW_BACKFILL", 800)), "dead": False, "got": 0, "codes": 0}
_FLOW_BF_LOCK = threading.Lock()
FLOW_BF_STATE = os.path.join(C.STATE_DIR, "flows_backfill.json")   # 상장일 등으로 더 과거가 없는 종목 기록


def _flow_backfill(code: str, df: pd.DataFrame) -> pd.DataFrame:
    """네이버 모바일 수급을 bizdate 로 과거 페이지(60일씩) 받아 앞에 붙임. 실행당 호출 상한(QD_FLOW_BACKFILL, 기본 800).
    API 가 날짜 지정을 무시하면(같은 최근 자료 반환) 이번 실행 소급을 멈추고 경고."""
    from util import now_kst, read_json, write_json
    if FLOW_BF["dead"] or df is None or df.empty:
        return df
    target = pd.Timestamp(now_kst().date()) - pd.Timedelta(days=FLOW_BF_DAYS)
    done = read_json(FLOW_BF_STATE, {}) or {}
    oldest = pd.Timestamp(df.index.min())
    if oldest <= target or done.get(code) == oldest.strftime("%Y-%m-%d"):
        return df
    add, counted = [], False
    while oldest > target:
        with _FLOW_BF_LOCK:
            if FLOW_BF["dead"] or FLOW_BF["calls"] >= FLOW_BF["max"]:
                break
            FLOW_BF["calls"] += 1
        rows = _flows_mobile(code, 60, before=(oldest - pd.Timedelta(days=1)).strftime("%Y%m%d"))
        if not rows:
            break
        newest = max(r["date"] for r in rows)
        older = [r for r in rows if r["date"] < oldest]
        if newest >= oldest + pd.Timedelta(days=5) and not older:
            with _FLOW_BF_LOCK:
                if not FLOW_BF["dead"]:
                    FLOW_BF["dead"] = True
                    log.warning("수급 소급: 네이버 모바일이 과거 날짜 지정(bizdate)을 무시함 → 이번 실행 소급 중단 (앞으로 쌓이는 자료로만 늘어남)")
            break
        if not older:            # 더 과거 자료 없음 (상장일 등) → 다음 실행부터 건너뜀
            with _FLOW_BF_LOCK:
                d = read_json(FLOW_BF_STATE, {}) or {}
                d[code] = oldest.strftime("%Y-%m-%d")
                write_json(FLOW_BF_STATE, d)
            break
        add += older
        oldest = min(r["date"] for r in older)
        if not counted:
            with _FLOW_BF_LOCK:
                FLOW_BF["codes"] += 1
            counted = True
    if not add:
        return df
    new = pd.DataFrame(add).drop_duplicates("date").set_index("date")
    with _FLOW_BF_LOCK:
        FLOW_BF["got"] += len(new)
    return pd.concat([new[~new.index.isin(df.index)], df]).sort_index()


FLOW_MODE = {"mode": None, "pc_dead": False}


TOSS = {"data": None}


def _toss_rows(code: str) -> list[dict]:
    """집 PC 토스 수집기가 올린 state/toss_flows.json (평일 16:00). 최근 4일 안의 자료가 있을 때만 사용."""
    import os
    from util import now_kst, read_json
    if TOSS["data"] is None:
        j = read_json(os.path.join(C.STATE_DIR, "toss_flows.json"), {}) or {}
        TOSS["data"] = j.get("data", {}) if j else {}
        if TOSS["data"]:
            log.info("토스 수급 파일: %d 종목 (수집 %s)", len(TOSS["data"]), j.get("updated"))
    recs = TOSS["data"].get(code) or []
    if not recs:
        return []
    last = pd.Timestamp(recs[0][0] if isinstance(recs[0], list) else recs[0]["date"])
    if (pd.Timestamp(now_kst().date()) - last).days > 4:
        return []
    out = []
    for r in recs:   # [날짜, 외국인 순매수량, 기관 순매수량, 외국인 보유율(%)]
        d, fo, ins, fr = (r + [None] * 4)[:4] if isinstance(r, list) else (r["date"], r.get("foreign"), r.get("inst"), r.get("foreign_ratio"))
        out.append({"date": pd.Timestamp(d), "foreign": fo, "inst": ins, "foreign_ratio": fr, "src": "toss"})
    return out


KRXF = {"data": None}
KRX_W = 7   # krx_flows.json 하루·종목 기록 칸 수
_KRXF_LOCK = threading.Lock()   # bulk() 가 여러 스레드로 flows_one 을 부르므로 일괄 수집은 한 번만


def _flow_watch_codes() -> set:
    """config/flow_watch_codes.txt — 장기(최대 270거래일) 수급 이력을 보존할 종목코드."""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "flow_watch_codes.txt")
    if not os.path.exists(p):
        return set()
    with open(p, encoding="utf-8") as f:
        return {ln.split("#")[0].strip() for ln in f if ln.split("#")[0].strip()}


def _krx_build() -> dict:
    """KRX 정보데이터시스템(로그인 필요, pykrx) 투자자별 순매수: 하루·시장·투자자당 1회 호출로 전 종목을 받아
    state/krx_flows.json 에 누적. GitHub Secrets 에 KRX_ID·KRX_PW 가 있을 때만 동작."""
    if KRXF["data"] is not None:
        return KRXF["data"]
    with _KRXF_LOCK:
        if KRXF["data"] is None:
            KRXF["data"] = _krx_build_inner()
    return KRXF["data"]


def _krx_rows_from(days: dict, ratio: dict, rdate) -> dict:
    data: dict[str, list] = {}
    for k in sorted(days, reverse=True):
        for code, v in days[k].items():
            fo, ins, fa, ia, pa, ta, sa = (list(v) + [None] * KRX_W)[:KRX_W]
            data.setdefault(code, []).append([k, fo, ins, ratio.get(code) if k == rdate else None, fa, ia, pa, ta, sa])
    return data


def _krx_build_inner() -> dict:
    from datetime import timedelta
    from util import now_kst, read_json, write_json
    path = os.path.join(C.STATE_DIR, "krx_flows.json")
    st = read_json(path, {}) or {}
    if not krx_ok():
        # 이번 실행에서 KRX 로그인이 안 되어도, 저장소에 있는 기존 KRX 기록(다른 실행·집 PC 수집기)은 그대로 사용
        # (_krx_rows 가 최근 5일 이내 자료만 쓰므로 오래된 기록은 자동으로 빠짐)
        if st.get("days"):
            log.info("KRX 로그인 없이 저장된 KRX 수급 기록 사용 (%d 거래일)", sum(1 for v in st["days"].values() if v))
            return _krx_rows_from(st["days"], st.get("ratio") or {}, st.get("ratio_date"))
        return {}
    # {"YYYY-MM-DD": {코드: [외국인 순매수량, 기관 순매수량, 외국인 순매수대금, 기관 순매수대금,
    #                         연기금 순매수대금, 투신 순매수대금, 사모 순매수대금]}}  ({} = 휴장일)
    days = st.get("days", {})
    try:
        from pykrx import stock as pk
    except Exception as e:  # noqa: BLE001
        log.warning("pykrx 불러오기 실패: %s", e)
        return {}
    now = now_kst()
    end = now.date() if now.hour >= 17 else now.date() - timedelta(days=1)   # 장 마감 집계 후(17시 이후)만 당일 포함
    want = [end - timedelta(days=i) for i in range(0, 90 if not days else 14)]
    # 장기 보존 종목(config/flow_watch_codes.txt)이 있으면 약 1년(380일)까지 빈 날짜를 거슬러 채움(실행당 상한은 아래 30일 그대로)
    if days and _flow_watch_codes():
        have_n = sum(1 for v in days.values() if v)
        if have_n < 260:
            want += [end - timedelta(days=i) for i in range(14, 380)]
    # 대금·기관 세부(연기금·투신·사모) 칸이 없는 예전 기록도 다시 받아 채움(실행당 15일). 최근 날짜부터
    no_amt = sorted((k for k, v in days.items() if v and len(next(iter(v.values()))) < KRX_W), reverse=True)
    want = [d for d in want if d.weekday() < 5 and d.isoformat() not in days]
    want = (want[:30] + [pd.Timestamp(k).date() for k in no_amt][:15])[:30]   # 실행당 최대 30일 (하루 10회 호출)
    fails, empties, got_any = 0, 0, False
    for d in sorted(want, reverse=True):          # 최근 날짜부터 (막히면 최근 자료라도 남도록)
        ds = d.strftime("%Y%m%d")
        rec = {}
        try:
            for mk in ("KOSPI", "KOSDAQ"):
                for inv, j in (("외국인", 0), ("기관합계", 1), ("연기금", 4), ("투신", 5), ("사모", 6)):
                    df = pk.get_market_net_purchases_of_equities(ds, ds, mk, inv)
                    if df is None or df.empty:
                        continue
                    amt = df["순매수거래대금"] if "순매수거래대금" in df else None
                    for code, v in df["순매수거래량"].items():
                        r = rec.setdefault(str(code), [None] * KRX_W)
                        if j < 2:
                            r[j] = int(v)
                        if amt is not None and amt.get(code) == amt.get(code):
                            r[j + 2 if j < 2 else j] = int(amt[code])
                    time.sleep(0.3)
            if rec:
                days[d.isoformat()] = rec
                got_any, empties = True, 0
            else:
                empties += 1
                if got_any:                       # 다른 날은 받아졌는데 이 날만 비면 휴장일로 기록
                    days[d.isoformat()] = {}
                elif empties >= 3:                # 처음부터 3일 연속 빈 응답 → 로그인·차단 문제로 보고 중단
                    log.warning("KRX 투자자별 순매수: 3일 연속 빈 응답 → 중단 (로그인·접속 확인)")
                    break
            fails = 0
        except Exception as e:  # noqa: BLE001
            fails += 1
            log.warning("KRX 투자자별 순매수 %s 실패: %s", ds, str(e)[:150])
            if fails >= 2:
                break
    ratio, rdate = st.get("ratio", {}), st.get("ratio_date")
    last_day = max((k for k, v in days.items() if v), default=None)
    if last_day and last_day != rdate:
        try:
            r = {}
            for mk in ("KOSPI", "KOSDAQ"):
                df = pk.get_exhaustion_rates_of_foreign_investment(last_day.replace("-", ""), mk)
                if df is not None and not df.empty and "지분율" in df:
                    r.update({str(c): round(float(v), 2) for c, v in df["지분율"].items()})
            if r:
                ratio, rdate = r, last_day
        except Exception as e:  # noqa: BLE001
            log.warning("KRX 외국인 보유율 실패: %s", str(e)[:150])
    keep = sorted(days)[-130:]
    watch = _flow_watch_codes()
    old = sorted(days)[-270:-130] if watch else []
    days = {**{k: {c: v for c, v in (days[k] or {}).items() if c in watch} for k in old}, **{k: days[k] for k in keep}}
    write_json(path, {"updated": now.isoformat(timespec="minutes"), "days": days, "ratio": ratio, "ratio_date": rdate})
    data = _krx_rows_from(days, ratio, rdate)
    n_days = sum(1 for v in days.values() if v)
    log.info("KRX 투자자별 수급(일괄): %d 거래일 · %d 종목 (최근 %s)", n_days, len(data), last_day)
    return data


def _krx_rows(code: str) -> list[dict]:
    from util import now_kst
    recs = _krx_build().get(code) or []
    if not recs or (pd.Timestamp(now_kst().date()) - pd.Timestamp(recs[0][0])).days > 5:
        return []
    return [{"date": pd.Timestamp(d), "foreign": fo, "inst": ins, "foreign_ratio": fr,
             "foreign_amt": fa, "inst_amt": ia, "pension_amt": pa, "trust_amt": ta, "pe_amt": sa, "src": "krx"}
            for d, fo, ins, fr, fa, ia, pa, ta, sa in recs]


def _merge_toss_krx(toss: list[dict], krx: list[dict]) -> list[dict]:
    """같은 날짜는 KRX 확정치(외국인·기관 순매수량)를 쓰고, KRX 에 아직 없는 날(토스 16시 잠정치)과
    비어 있는 외국인 보유율은 토스로 채운다. 한쪽만 있으면 그쪽을 그대로 쓴다."""
    if not toss or not krx:
        return toss or krx
    by = {r["date"]: dict(r) for r in toss}
    for r in krx:
        t = by.get(r["date"])
        if t is None:
            by[r["date"]] = dict(r)
            continue
        for k in ("foreign", "inst", "foreign_amt", "inst_amt", "pension_amt", "trust_amt", "pe_amt"):
            if r.get(k) is not None:
                t[k] = r[k]
        if t.get("foreign_ratio") is None:
            t["foreign_ratio"] = r.get("foreign_ratio")
        t["src"] = "krx+toss"
    return [by[d] for d in sorted(by, reverse=True)]


def flows_one(code: str) -> pd.DataFrame | None:
    """외국인·기관 순매매 이력: state/flows/{code}.json 에 누적 (최초 약 1년, 이후 최근 1~2페이지만 갱신).
    순서: KRX 일괄(확정치) + 토스(당일 16시 잠정치·보유율 보충) → KRX 종목별(일괄 실패 시) → 네이버 모바일(60일, 속도 제한) → 네이버 PC."""
    import os
    from util import read_json, write_json
    path = os.path.join(C.STATE_DIR, "flows", f"{code}.json")
    cached = read_json(path, None)
    pages = C.KR_FLOW_PAGES if cached else C.KR_FLOW_HIST_PAGES
    rows = _merge_toss_krx(_toss_rows(code), _krx_rows(code))   # 1) KRX 일괄 확정치 + 토스(집 PC) 보충
    if not rows and not KRXF["data"]:
        # 3) KRX 종목별(pykrx, 로그인) — 일괄 수집이 통째로 실패했을 때만 (종목마다 호출하므로 느림)
        rows = safe(lambda: _krx_flows(code, 60 if cached else 260), [], f"KRX 수급 {code}") or []
    if not rows:
        # 4) 네이버 모바일: 1회 최대 60일치. 장기 이력은 KRX 에서 받고, 없으면 실행마다 60일씩 누적
        rows = safe(lambda: _flows_mobile(code, 60), [], f"naver 모바일 수급 {code}") or []
        if rows and FLOW_MODE["mode"] is None:
            FLOW_MODE["mode"] = "mobile"
            log.warning("KRX 수급 없음 → 네이버 모바일 API 사용")
    if not rows and not FLOW_MODE.get("pc_dead"):   # 5) 네이버 PC (첫 페이지가 비면 이번 실행에서 중단)
        for p in range(1, pages + 1):
            got = safe(lambda: _flows_page(code, p), [], f"naver 수급 {code}")
            if not got:
                if p == 1 and not FLOW_MODE.get("pc_dead"):
                    FLOW_MODE["pc_dead"] = True
                    log.warning("네이버 PC 수급 페이지 빈 결과 → 이번 실행에서는 PC 수급 시도 중단")
                break
            rows += got
            time.sleep(0.1)
    old = pd.DataFrame(cached) if cached else pd.DataFrame()
    if not old.empty:
        old["date"] = pd.to_datetime(old["date"])
    new = pd.DataFrame(rows)
    if not new.empty and not old.empty:   # 토스에 없는 칸(종가·보유수량 등)은 이전 값 유지
        new = new.set_index("date").combine_first(old.set_index("date").loc[lambda x: x.index.isin(new["date"])]).reset_index()
    df = pd.concat([old, new]) if not new.empty else old
    if df.empty:
        return None
    df = df.drop_duplicates("date", keep="last").set_index("date").sort_index()
    df = safe(lambda: _flow_backfill(code, df), df, f"수급 소급 {code}")
    df = df.tail(500)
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
    gov_ok = False
    if not naver_ok and _gov_key():
        g = safe(lambda: _gov_ohlcv(recs[0]["code"]), None, "공공데이터 일봉 확인") if recs else None
        gov_ok = g is not None and len(g) >= 60
        log.warning("네이버 일봉 접근 불가 → %s", "공공데이터포털(전 영업일 종가)" if gov_ok else "Yahoo 일괄 다운로드")
    if not naver_ok and not gov_ok:
        log.warning("네이버 일봉 접근 불가 → Yahoo(.KS/.KQ) 일괄 다운로드로 대체")
        prices = _yahoo_batch(uni)

    def job(row):
        code, mkt = row["code"], row["market"]
        p = ohlcv_one(code, mkt, try_naver=naver_ok) if (naver_ok or gov_ok) else None
        f = flows_one(code) if with_flows else None
        return code, p, f

    with ThreadPoolExecutor(C.MAX_WORKERS) as ex:
        for code, p, f in ex.map(job, recs):
            if p is not None:
                prices[code] = p
            if f is not None:
                flows[code] = f
    log.info("국내 일봉 %d / 수급 %d 종목 수집", len(prices), len(flows))
    if FLOW_BF["calls"]:
        span = [len(v) for v in flows.values() if v is not None]
        log.info("수급 소급: 호출 %d/%d · %d종목 · %d거래일 추가 · 종목당 보유 중앙값 %d거래일%s", FLOW_BF["calls"], FLOW_BF["max"],
                 FLOW_BF["codes"], FLOW_BF["got"], int(np.median(span)) if span else 0, " (중단됨)" if FLOW_BF["dead"] else "")
    return prices, flows


def index_ohlcv() -> dict:
    """KOSPI / KOSDAQ 지수 일봉 (상대강도 계산용)."""
    out = {}
    for sym, key, yk in (("KOSPI", "KOSPI", "^KS11"), ("KOSDAQ", "KOSDAQ", "^KQ11")):
        df = safe(lambda: _naver_ohlcv(sym, 300), None, f"naver 지수 {sym}")
        if df is None or not len(df):
            def _y(yk=yk):
                import yfinance as yf
                d = yf.Ticker(yk).history(period="2y", auto_adjust=False).rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
                d.index = pd.to_datetime(d.index).tz_localize(None)
                return d
            df = safe(_y, None, f"yahoo 지수 {yk}")
        if df is not None and len(df):
            out[key] = df
    return out


def long_ohlcv(code: str, days: int = 2100) -> pd.DataFrame | None:
    """신호 검증용 장기 일봉: 네이버(약 1,450봉) → 공공데이터포털 → Yahoo 5년."""
    df = safe(lambda: _naver_ohlcv(code, 1450), None, f"장기일봉 naver {code}")
    if (df is None or len(df) < 300) and _gov_key():
        df = safe(lambda: _gov_ohlcv(code, days), None, f"장기일봉 공공데이터 {code}")
    if df is None or len(df) < 300:
        def _y():
            import yfinance as yf
            for suf in (".KS", ".KQ"):
                d = yf.Ticker(code + suf).history(period="5y", auto_adjust=False)
                if len(d) > 300:
                    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
                    d.index = pd.to_datetime(d.index).tz_localize(None)
                    return d[d["close"] > 0]
            return None
        df = safe(_y, None, f"장기일봉 yahoo {code}")
    return df


def sector_val() -> dict:
    """KRX 업종 분류 + 전 종목 PER·PBR·배당수익률 (pykrx, KRX 로그인 필요) → 종목별 업종과 업종 중앙값.
    하루 1회 캐시(state/kr_sector_val.json). 실패하면 지난 캐시(7일 이내)를 씀.
    반환: {"date", "map": {코드: [업종, PER, PBR, 배당수익률]}, "sectors": {업종: {per, pbr, div, n}}, "market": {per, pbr}}"""
    from datetime import timedelta
    from util import now_kst, read_json, write_json
    path = os.path.join(C.STATE_DIR, "kr_sector_val.json")
    cache = read_json(path, {}) or {}
    now = now_kst()
    if cache.get("fetched", "")[:10] == now.strftime("%Y-%m-%d") and cache.get("map"):
        return cache
    if not krx_ok():
        return cache
    try:
        from pykrx import stock as pk
    except Exception:  # noqa: BLE001
        return cache
    d0 = now.date() if now.hour >= 18 else now.date() - timedelta(days=1)
    mp, day = {}, None
    for back in range(8):
        d = d0 - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        ds = d.strftime("%Y%m%d")
        try:
            for mk in ("KOSPI", "KOSDAQ"):
                sc = pk.get_market_sector_classifications(ds, mk)
                if sc is None or sc.empty:
                    continue
                fu = pk.get_market_fundamental_by_ticker(ds, market=mk)
                for code, r in sc.iterrows():
                    f = fu.loc[code] if fu is not None and code in fu.index else None
                    g = (lambda k: float(f[k]) if f is not None and k in f and f[k] == f[k] and float(f[k]) > 0 else None)
                    mp[str(code)] = [str(r.get("업종명") or ""), g("PER"), g("PBR"), g("DIV")]
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            log.warning("KRX 업종·PER 실패 %s: %s", ds, str(e)[:150])
        if len(mp) > 500:
            day = d.isoformat()
            break
    if not mp:
        log.warning("KRX 업종 분류를 받지 못함 → 지난 캐시 사용")
        return cache
    df = pd.DataFrame([{"sec": v[0], "per": v[1], "pbr": v[2], "div": v[3]} for v in mp.values()])
    per_ok = df["per"].where((df["per"] > 0) & (df["per"] < 200))
    stats = {}
    for sec, g in df.assign(per=per_ok).groupby("sec"):
        if not sec:
            continue
        stats[sec] = {"per": _med(g["per"]), "pbr": _med(g["pbr"]), "div": _med(g["div"]), "n": int(len(g))}
    out = {"date": day, "fetched": now.isoformat(timespec="minutes"), "map": mp, "sectors": stats,
           "market": {"per": _med(per_ok), "pbr": _med(df["pbr"])}}
    write_json(path, out)
    log.info("KRX 업종 %d개 · %d종목 (%s), 시장 PER 중앙값 %.1f", len(stats), len(mp), day, out["market"]["per"] or 0)
    return out


def _med(s):
    s = pd.to_numeric(s, errors="coerce").dropna()
    return round(float(s.median()), 3) if len(s) >= 3 else None


KRX_LOGIN = {"ok": None}


def krx_login_check() -> bool:
    """실행 시작 때 KRX 로그인을 한 번만 확인. 실패하면 이번 실행에서 KRX(pykrx) 를 전부 건너뜀.
    (pykrx 는 로그인에 실패해도 오류를 내지 않고 요청마다 다시 로그인을 시도해, 수백 번 재시도로 실행이 매우 길어짐)
    실패 이유(KRX 응답 코드·메시지)를 경고로 남김 — 아이디·비밀번호는 기록하지 않음."""
    if KRX_LOGIN["ok"] is not None:
        return KRX_LOGIN["ok"]
    uid, pw = os.environ.get("KRX_ID"), os.environ.get("KRX_PW")
    from util import now_kst
    if now_kst().strftime("%Y-%m-%d") >= "2026-12-25":
        # KRX 가 12/25 부터 통계를 로그인 없이 열고 무료 회원 정보를 파기함 → 로그인하지 않고 비로그인 조회로 (krx_mode)
        os.environ.pop("KRX_ID", None)
        os.environ.pop("KRX_PW", None)
        uid = None
    if not (uid and pw):
        KRX_LOGIN["ok"] = False
        return False
    # Secrets 에 붙여 넣을 때 섞인 앞뒤 공백·줄바꿈·따옴표 제거 (pykrx 도 정리된 값을 쓰도록 환경변수에 되돌림)
    clean = lambda x: x.strip().strip('"').strip("'").strip()
    if clean(uid) != uid or clean(pw) != pw:
        log.warning("KRX_ID/KRX_PW 앞뒤에 공백·줄바꿈·따옴표가 있어 제거하고 로그인합니다")
    uid, pw = clean(uid), clean(pw)
    os.environ["KRX_ID"], os.environ["KRX_PW"] = uid, pw
    ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/120.0.0.0 Safari/537.36")
    page = "https://data.krx.co.kr/contents/MDC/COMS/client/MDCCOMS001.cmd"
    code, msg = "", ""
    try:
        import requests
        s = requests.Session()
        s.get(page, headers={"User-Agent": ua}, timeout=15)
        s.get("https://data.krx.co.kr/contents/MDC/COMS/client/view/login.jsp?site=mdc",
              headers={"User-Agent": ua, "Referer": page}, timeout=15)
        payload = {"mbrNm": "", "telNo": "", "di": "", "certType": "", "mbrId": uid, "pw": pw}
        r = s.post("https://data.krx.co.kr/contents/MDC/COMS/client/MDCCOMS001D1.cmd", data=payload,
                   headers={"User-Agent": ua, "Referer": page}, timeout=15)
        j = r.json() if r.text.strip().startswith("{") else {}
        code, msg = j.get("_error_code", ""), j.get("_error_message", "")
        if code == "CD011":   # 다른 곳에서 로그인 중 → 중복 로그인 허용으로 재시도
            payload["skipDup"] = "Y"
            j = s.post("https://data.krx.co.kr/contents/MDC/COMS/client/MDCCOMS001D1.cmd", data=payload,
                       headers={"User-Agent": ua, "Referer": page}, timeout=15).json()
            code, msg = j.get("_error_code", ""), j.get("_error_message", "")
        if not j:
            code, msg = f"HTTP {r.status_code}", r.text[:80].replace("\n", " ")
    except Exception as e:  # noqa: BLE001
        code, msg = "접속 실패", str(e)[:120]
    ok = code == "CD001"
    KRX_LOGIN["ok"] = ok
    if ok:
        log.info("KRX 로그인 확인 OK")
    else:
        hint = {"CD010": "비밀번호 변경 필요 → data.krx.co.kr 에서 로그인해 비밀번호를 바꾼 뒤 Secrets 의 KRX_PW 도 바꾸세요",
                "CD005": "data.krx.co.kr 에 이 아이디가 없다는 응답 → Secrets 의 KRX_ID 가 로그인 화면에 치는 아이디와 글자 하나까지 같은지 확인"}.get(
            code, "아이디·비밀번호 확인 (간편로그인 계정은 안 됨, data.krx.co.kr 일반 회원)")
        shape = (f"아이디 {len(uid)}자" + (" · @ 포함(이메일 형식)" if "@" in uid else "") +
                 (" · 대문자 포함" if uid != uid.lower() else "") + (" · 공백 포함" if " " in uid else ""))
        log.warning("KRX 로그인 실패 [%s] %s (%s) → 이번 실행은 KRX 건너뜀 · %s", code or "-", msg[:80], shape, hint)
        os.environ.pop("KRX_ID", None)     # pykrx 와 이 모듈의 KRX 경로가 모두 건너뛰도록
        os.environ.pop("KRX_PW", None)
    return ok


# ---------------------------------------------------------------- KRX 접근 방식 (12/25 회원제 변경 대비)
# KRX Data Marketplace 는 2026-12-25 부터 통계 화면을 로그인 없이 제공하고 무료 회원 정보를 파기함.
# 실행마다 한 번: 로그인(KRX_ID/KRX_PW) 되면 'login', 아니면 비로그인으로 통계 1건을 받아 보고 되면 'anon', 둘 다 안 되면 None.
# pykrx 는 KRX_ID/KRX_PW 환경변수가 없으면 로그인 없이 요청하므로 'anon' 이면 그대로 쓸 수 있음.
KRX_MODE = {"m": "?"}


def _krx_anon_probe() -> bool:
    import requests
    from datetime import timedelta
    from util import now_kst
    h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
         "Referer": "https://data.krx.co.kr/contents/MDC/MDI/outerLoader/index.cmd", "X-Requested-With": "XMLHttpRequest"}
    s = requests.Session()
    tried = 0
    for back in range(0, 8):
        d = now_kst().date() - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        tried += 1
        r = s.post("https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd", headers=h, timeout=15, data={
            "bld": "dbms/MDC/STAT/standard/MDCSTAT01501", "locale": "ko_KR", "mktId": "STK",
            "trdDd": d.strftime("%Y%m%d"), "share": "1", "money": "1", "csvxls_isNo": "false"})
        txt = r.text.strip()
        if txt.startswith("{") and len(r.json().get("OutBlock_1") or []) > 100:
            return True
        if not txt.startswith("{") or "LOGOUT" in txt[:200].upper():
            return False          # 로그인 요구 응답 → 더 시도하지 않음
        if tried >= 3:
            return False
    return False


def krx_mode() -> str | None:
    if KRX_MODE["m"] != "?":
        return KRX_MODE["m"]
    if KRX_LOGIN["ok"] is None:
        krx_login_check()
    if KRX_LOGIN["ok"]:
        KRX_MODE["m"] = "login"
    else:
        os.environ.pop("KRX_ID", None)
        os.environ.pop("KRX_PW", None)
        ok = safe(_krx_anon_probe, False, "KRX 비로그인 조회 확인")
        KRX_MODE["m"] = "anon" if ok else None
        log.info("KRX 비로그인 조회: %s", "가능 → KRX 수급·업종·시총 사용" if ok else "불가 (12/25 이전이거나 차단) → 대체 경로")
    return KRX_MODE["m"]


def krx_ok() -> bool:
    return krx_mode() is not None


# ---------------- 소분류 업종 (섹터 탭) ----------------
def _find_key(o, keys):
    """중첩 JSON 에서 keys 중 처음 보이는 값 (응답 형식이 바뀌어도 읽히게)."""
    if isinstance(o, dict):
        for k in keys:
            if o.get(k) not in (None, ""):
                return o[k]
        for v in o.values():
            r = _find_key(v, keys)
            if r not in (None, ""):
                return r
    elif isinstance(o, list):
        for v in o:
            r = _find_key(v, keys)
            if r not in (None, ""):
                return r
    return None


def industry_map(codes: list[str]) -> dict:
    """종목코드 → 소분류 업종명 (네이버 업종 79개 수준, 30일 캐시 state/kr_industry.json).
    순서: ① 네이버 모바일 종목 API 의 업종번호 + 업종 API 의 업종명 ② 네이버 PC 업종 페이지(sectors) ③ 캐시.
    반환: {"map": {코드: 업종명}, "src": 출처, "n": 개수}"""
    from util import now_kst, read_json, write_json
    path = os.path.join(C.STATE_DIR, "kr_industry.json")
    cache = read_json(path, {}) or {}
    mp = dict(cache.get("map") or {})
    fresh = cache.get("date", "")[:7] == now_kst().strftime("%Y-%m")
    todo = [c for c in codes if not fresh or c not in mp]
    if not todo:
        return {"map": mp, "src": cache.get("src", "캐시"), "n": len(mp)}
    s = session()
    hdr = {"Referer": "https://m.stock.naver.com/"}
    names = dict(cache.get("names") or {})
    fails = {"n": 0}

    def one(code):
        if fails["n"] >= 15:       # 연속 실패가 많으면 이 경로는 포기
            return code, None
        try:
            j = s.get(f"https://m.stock.naver.com/api/stock/{code}/integration", headers=hdr, timeout=12).json()
            no = _find_key(j, ["industryCode", "industryNo", "upjongCode"])
            fails["n"] = 0
            return code, (str(no) if no not in (None, "") else None)
        except Exception:  # noqa: BLE001
            fails["n"] += 1
            return code, None
    got = {}
    with ThreadPoolExecutor(4) as ex:
        for code, no in ex.map(one, todo):
            if no:
                got[code] = no
    for no in sorted(set(got.values()) - set(names)):
        try:
            j = s.get(f"https://m.stock.naver.com/api/stocks/industry/{no}", params={"page": 1, "pageSize": 1}, headers=hdr, timeout=12).json()
            nm = _find_key(j.get("groupInfo") if isinstance(j, dict) and j.get("groupInfo") else j, ["name", "industryName", "groupName"])
            if nm:
                names[no] = str(nm).strip()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)
    src = None
    new = {c: names[no] for c, no in got.items() if no in names}
    if len(new) >= len(todo) * 0.5:
        src = "네이버 모바일 업종"
    else:
        pc = safe(sectors, {}, "네이버 PC 업종") or {}
        pc = {k: v for k, v in pc.items() if not k.startswith("_")}
        if len(pc) > 100:
            new = {c: pc[c] for c in todo if c in pc}
            src = "네이버 PC 업종"
    if src:
        mp.update(new)
        write_json(path, {"date": now_kst().strftime("%Y-%m-%d"), "src": src, "map": mp, "names": names})
        log.info("국내 소분류 업종 %d 종목 (%s, 이번에 %d)", len(mp), src, len(new))
    else:
        log.warning("국내 소분류 업종을 받지 못함 (네이버 모바일·PC 모두 실패) → %s", "지난 캐시" if mp else "DART 업종(KSIC)으로 대체")
        src = cache.get("src", "캐시") if mp else None
    return {"map": mp, "src": src, "n": len(mp)}


def kr_listing() -> dict:
    """코스피·코스닥 전 종목 {코드: {name, market, mcap, per, roe}} — 섹터 탭 보정 파일의 종목명 → 코드 변환용 (7일 캐시)."""
    from util import now_kst, read_json, write_json
    path = os.path.join(C.STATE_DIR, "kr_listing.json")
    cache = read_json(path, {}) or {}
    if cache.get("items") and (pd.Timestamp(now_kst().date()) - pd.Timestamp(cache.get("date", "2000-01-01"))).days < 7:
        return cache["items"]
    s, items = session(), {}
    for market in ("KOSPI", "KOSDAQ"):
        for page in range(1, 31):
            try:
                j = s.get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}", params={"page": page, "pageSize": 100},
                          headers={"Referer": "https://m.stock.naver.com/"}, timeout=20).json()
            except Exception:  # noqa: BLE001
                break
            got = j.get("stocks") or j.get("result") or []
            if not got:
                break
            for it in got:
                code = (it.get("itemCode") or it.get("reutersCode") or "")[:6]
                if not code or it.get("stockEndType") not in (None, "stock"):
                    continue
                items[code] = {"name": it.get("stockName") or code, "market": market, "mcap": num(it.get("marketValue")) * 1e8,
                               "per": num(it.get("per")), "roe": num(it.get("roe"))}
            time.sleep(0.15)
    if len(items) > 1500:
        write_json(path, {"date": now_kst().strftime("%Y-%m-%d"), "items": {k: {kk: (None if vv != vv else vv) for kk, vv in v.items()}
                                                                           for k, v in items.items()}})
        log.info("국내 전 종목 목록 %d", len(items))
        return items
    log.warning("국내 전 종목 목록 수집 부족(%d) → 지난 캐시", len(items))
    return cache.get("items") or items
