"""매크로 데이터 수집: Yahoo Finance(지수·환율·원자재), FRED(금리·유동성·경제지표),
ECOS(국고채, 선택), CNN 공포탐욕, alternative.me 코인 공포탐욕."""
import io
import os
from datetime import timedelta

import numpy as np
import pandas as pd

import config as C
from util import log, now_kst, read_json, safe, session, num, write_json


def _yahoo_closes(tickers: list[str], period="3y") -> dict[str, pd.Series]:
    import yfinance as yf
    out = {}
    df = yf.download(tickers, period=period, interval="1d", auto_adjust=False,
                     group_by="ticker", threads=True, progress=False)
    for t in tickers:
        try:
            s = df[t]["Close"].dropna() if len(tickers) > 1 else df["Close"].dropna()
            if isinstance(s, pd.DataFrame):
                s = s.iloc[:, 0]
            if len(s):
                s.index = pd.to_datetime(s.index).tz_localize(None)
                out[t] = s.astype(float)
        except Exception as e:
            log.warning("yahoo %s 실패: %s", t, e)
    return out


def _fred(series_id: str, start: str) -> pd.Series:
    """FRED_API_KEY 가 있으면 공식 API(클라우드 서버에서도 안정), 없으면 CSV 다운로드 (GitHub 서버에서 막히는 경우가 많음)."""
    import requests
    key = os.environ.get("FRED_API_KEY")
    if key:
        j = requests.get("https://api.stlouisfed.org/fred/series/observations", timeout=15, params={
            "series_id": series_id, "api_key": key, "file_type": "json", "observation_start": start}).json()
        obs = j["observations"]
        s = pd.Series([num(o["value"]) for o in obs], index=pd.to_datetime([o["date"] for o in obs]), name=series_id)
        return s.dropna()
    r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series_id, "cosd": start},
                     timeout=12, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    df.columns = ["date", "v"]
    df["v"] = pd.to_numeric(df["v"], errors="coerce")
    df = df.dropna()
    return pd.Series(df["v"].values, index=pd.to_datetime(df["date"]), name=series_id)


# ---------------------------------------------------------------- 공식 기관 대체 경로 (FRED 가 막힐 때)
def _treasury_curve(kind: str, years: list[int]) -> pd.DataFrame:
    """미 재무부 일별 국채 금리 CSV. kind: 'daily_treasury_yield_curve'(명목) / 'daily_treasury_real_yield_curve'(실질)."""
    s = session()
    frames = []
    for y in years:
        url = (f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{y}/all"
               f"?type={kind}&field_tdr_date_value={y}&page&_format=csv")
        r = s.get(url, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = [c.strip().upper() for c in df.columns]
        df["DATE"] = pd.to_datetime(df["DATE"])
        frames.append(df.set_index("DATE"))
    out = pd.concat(frames).sort_index()
    return out[~out.index.duplicated()].apply(pd.to_numeric, errors="coerce")


def _col(df, *names):
    for n in names:
        for c in df.columns:
            if c.replace(" ", "") == n.replace(" ", ""):
                s = df[c].dropna()
                if len(s):
                    return s
    return None


def _bls(series: dict[str, str], start_year: int) -> dict[str, pd.Series]:
    """미 노동통계국 공개 API v1 (키 없이 하루 25회). 결측월(셧다운 등)은 비워 둔 채 월 인덱스 유지."""
    import requests
    j = requests.post("https://api.bls.gov/publicAPI/v1/timeseries/data/", timeout=30,
                      json={"seriesid": list(series.values()), "startyear": str(start_year),
                            "endyear": str(now_kst().year)}).json()
    inv = {v: k for k, v in series.items()}
    out = {}
    for ser in j.get("Results", {}).get("series", []):
        pts = {}
        for d in ser.get("data", []):
            if not str(d.get("period", "")).startswith("M") or d["period"] == "M13":
                continue
            v = num(d.get("value"))
            if v == v:
                pts[pd.Timestamp(int(d["year"]), int(d["period"][1:]), 1)] = float(v)
        if pts:
            out[inv[ser["seriesID"]]] = pd.Series(pts).sort_index()
    return out


def _nyfed_rrp(start: str) -> pd.Series:
    """뉴욕 연준 역레포 낙찰 총액 ($bn)."""
    r = session().get("https://markets.newyorkfed.org/api/rp/reverserepo/propositions/search.json",
                      params={"startDate": start, "endDate": now_kst().strftime("%Y-%m-%d")}, timeout=30).json()
    ops = r.get("repo", {}).get("operations", [])
    pts = {}
    for o in ops:
        v = num(o.get("totalAmtAccepted"))
        if v == v:
            pts[pd.Timestamp(o["operationDate"])] = pts.get(pd.Timestamp(o["operationDate"]), 0) + v / 1e9
    return pd.Series(pts).sort_index()


def _tga(start: str) -> pd.Series:
    """재무부 일일 재정보고서(DTS)의 TGA 마감 잔액 ($mn)."""
    url = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
    j = session().get(url, timeout=30, params={"filter": f"record_date:gte:{start}", "page[size]": 5000,
                                               "fields": "record_date,account_type,open_today_bal,close_today_bal"}).json()
    pts = {}
    for d in j.get("data", []):
        at = (d.get("account_type") or "").lower()
        if "closing balance" in at and "general account" in at:
            v = num(d.get("open_today_bal") if d.get("open_today_bal") not in (None, "null") else d.get("close_today_bal"))
            if v == v:
                pts[pd.Timestamp(d["record_date"])] = v
    return pd.Series(pts).sort_index()


def _nfci() -> pd.Series:
    r = session().get("https://www.chicagofed.org/-/media/publications/nfci/nfci-data-series-csv.csv", timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    dcol = df.columns[0]
    return pd.Series(pd.to_numeric(df["NFCI"], errors="coerce").values, index=pd.to_datetime(df[dcol])).dropna()


def _ecos(key: str, stat: str, cycle: str, item: str, start: str, end: str) -> pd.Series:
    s = session()
    url = f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/2000/{stat}/{cycle}/{start}/{end}/{item}"
    j = s.get(url, timeout=30).json()
    if "StatisticSearch" not in j:   # 키 오류·항목 코드 오류는 RESULT 로 옴
        res = j.get("RESULT") or {}
        raise RuntimeError(f"ECOS {res.get('CODE', '')} {res.get('MESSAGE', str(j)[:150])}")
    rows = j["StatisticSearch"]["row"]
    idx = pd.to_datetime([r["TIME"] for r in rows], format="%Y%m%d")
    return pd.Series([num(r["DATA_VALUE"]) for r in rows], index=idx).dropna()


def _cnn_fear_greed() -> dict | None:
    s = session()
    start = (now_kst() - timedelta(days=380)).strftime("%Y-%m-%d")
    r = s.get(f"https://production.dataviz.cnn.io/index/fearandgreed/graphdata/{start}",
              headers={"Referer": "https://edition.cnn.com/", "Origin": "https://edition.cnn.com"}, timeout=20)
    r.raise_for_status()
    j = r.json()
    hist = [[pd.to_datetime(p["x"], unit="ms").strftime("%Y-%m-%d"), round(p["y"], 1)]
            for p in j["fear_and_greed_historical"]["data"]]
    fg = j["fear_and_greed"]
    return {"score": round(fg["score"], 1), "rating": fg["rating"], "prev_week": fg.get("previous_1_week"),
            "prev_month": fg.get("previous_1_month"), "series": hist}


def _crypto_fear_greed() -> dict | None:
    s = session()
    j = s.get("https://api.alternative.me/fng/", params={"limit": 365}, timeout=20).json()
    data = j["data"]
    hist = [[pd.to_datetime(int(d["timestamp"]), unit="s").strftime("%Y-%m-%d"), int(d["value"])] for d in reversed(data)]
    return {"score": int(data[0]["value"]), "rating": data[0]["value_classification"], "series": hist}


def describe(key: str, s: pd.Series, name: str, group: str, unit: str, source: str, mode: str | None = None) -> dict:
    """시리즈 → 카드용 요약(최신값, 기간별 변화, 스파크라인)."""
    s = s.dropna()
    if s.empty:
        return {}
    last, d = float(s.iloc[-1]), s.index[-1]
    is_rate = (mode == "diff") if mode else (unit in ("%", "%p") or key == "NFCI")

    def chg(days):
        ref = s[s.index <= d - timedelta(days=days)]
        if ref.empty:
            return None
        v0 = float(ref.iloc[-1])
        return last - v0 if is_rate else (last / v0 - 1 if v0 else None)

    ytd_ref = s[s.index < pd.Timestamp(d.year, 1, 1)]
    ytd = None
    if not ytd_ref.empty:
        v0 = float(ytd_ref.iloc[-1])
        ytd = last - v0 if is_rate else (last / v0 - 1 if v0 else None)
    prev = float(s.iloc[-2]) if len(s) > 1 else np.nan
    chg1d = (last - prev) if is_rate else (last / prev - 1 if prev else None)
    # 1년 내 상위 5% 변동 여부 ("눈에 띄는 변동")
    hist_chg = (s.diff() if is_rate else s.pct_change()).tail(260).abs().dropna()
    notable = bool(len(hist_chg) > 50 and chg1d is not None and abs(chg1d) > 1e-9 and abs(chg1d) >= hist_chg.quantile(0.95))
    tail = s[s.index >= d - timedelta(days=400)]
    return {
        "key": key, "name": name, "group": group, "unit": unit, "source": source,
        "mode": "diff" if is_rate else "pct", "last": last, "date": d,
        "chg1d": chg1d, "chg1w": chg(7), "chg1m": chg(30), "chg3m": chg(91), "chg1y": chg(365), "ytd": ytd,
        "notable": notable,
        "series": [[i.strftime("%Y-%m-%d"), round(float(v), 4)] for i, v in tail.items()],
    }


def collect() -> tuple[dict, dict]:
    """returns (cards, raw_series)"""
    raw: dict[str, pd.Series] = {}
    cards: dict[str, dict] = {}
    start = (now_kst() - timedelta(days=365 * 3)).strftime("%Y-%m-%d")

    yf_map = {v[0]: k for k, v in C.YF_MACRO.items()}
    closes = safe(lambda: _yahoo_closes(list(yf_map.keys())), {}, "yahoo macro")
    # 야후 지수가 며칠 늦거나 하루가 빠지는 문제(12/24): 코스피·코스닥은 네이버 일봉을 우선, 미국·일본·중국 지수는 1시간봉으로 보충
    import data_kr
    import yf_gap
    src = {}
    for t, sym in (("^KS11", "KOSPI"), ("^KQ11", "KOSDAQ")):
        nv = safe(lambda sym=sym: data_kr._naver_ohlcv(sym, 760)["close"], None, f"네이버 지수 {sym}")
        if nv is not None and len(nv):
            old = closes.get(t)
            closes[t] = nv if old is None else nv.combine_first(old[old.index < nv.index[0]]).sort_index()
            src[t] = "네이버 금융"
    for mk, tks in (("US", ("^GSPC", "^NDX", "^SOX", "^VIX", "TLT", "HYG")), ("JP", ("^N225",)), ("CN", ("000001.SS",))):
        sub_ = {t: closes[t] for t in tks if t in closes}
        closes.update(safe(lambda: yf_gap.fill_series(sub_, mk, "지수"), sub_, f"{mk} 지수 누락 보정") or sub_)
    for t, s in closes.items():
        k = yf_map[t]
        raw[k] = s
        _, name, group, unit = C.YF_MACRO[k]
        cards[k] = describe(k, s, name, group, unit, src.get(t, "Yahoo Finance"))

    fred_fail = 0
    for k, (sid, name, group, unit) in C.FRED_SERIES.items():
        if fred_fail >= 2:  # 연속 실패 = 접속 차단 → 나머지는 건너뜀 (재시도로 수십 분 낭비 방지)
            continue
        s = safe(lambda sid=sid: _fred(sid, start), None, f"FRED {sid}")
        if s is not None and len(s):
            if k == "RESERVES":          # WRESBAL 은 백만 달러 단위 → 조 달러 (12/24: 10억 달러로 잘못 봐 2,996조 달러로 표시·점수 계산되던 오류)
                s = s / 1e6 if float(s.dropna().iloc[-1]) > 1e5 else s / 1e3
            raw[k] = s
            cards[k] = describe(k, s, name, group, unit, "FRED")
            fred_fail = 0
        else:
            fred_fail += 1
    if fred_fail >= 2:
        log.warning("FRED 접속 불가 → 금리는 Yahoo 대체값 사용. GitHub Secrets 에 FRED_API_KEY 를 넣으면 해결됩니다")
    # ---- 공식 기관 대체 (FRED 에서 못 받은 것만) ----
    yrs = list(range(now_kst().year - 2, now_kst().year + 1))
    need_nom = [k for k in ("UST2Y", "UST10Y", "UST30Y", "T10Y2Y", "T10Y3M", "BEI5Y") if k not in raw]
    if need_nom:
        nom = safe(lambda: _treasury_curve("daily_treasury_yield_curve", yrs), None, "재무부 명목금리")
        if nom is not None:
            m = {"UST3M": _col(nom, "3 MO"), "UST2Y": _col(nom, "2 YR"), "UST5Y": _col(nom, "5 YR"),
                 "UST10Y": _col(nom, "10 YR"), "UST30Y": _col(nom, "30 YR")}
            for k, nm in (("UST3M", "美 국채 3개월"), ("UST2Y", "美 국채 2년"), ("UST5Y", "美 국채 5년"), ("UST10Y", "美 국채 10년"), ("UST30Y", "美 국채 30년")):
                if k not in raw and m[k] is not None:
                    raw[k] = m[k]
                    cards[k] = describe(k, m[k], nm, "금리", "%", "美 재무부")
            for k, a, b, nm in (("T10Y2Y", "UST10Y", "UST2Y", "장단기차(10Y-2Y)"), ("T10Y3M", "UST10Y", "UST3M", "장단기차(10Y-3M)")):
                if k not in raw and a in raw and b in raw:
                    sp = (raw[a] - raw[b]).dropna()
                    raw[k] = sp
                    cards[k] = describe(k, sp, nm, "금리", "%p", "美 재무부 계산")
    if "REAL10Y" not in raw or "BEI5Y" not in raw:
        real = safe(lambda: _treasury_curve("daily_treasury_real_yield_curve", yrs), None, "재무부 실질금리")
        if real is not None:
            r10, r5 = _col(real, "10 YR"), _col(real, "5 YR")
            if "REAL10Y" not in raw and r10 is not None:
                raw["REAL10Y"] = r10
                cards["REAL10Y"] = describe("REAL10Y", r10, "美 10년 실질금리", "금리", "%", "美 재무부(TIPS)")
            if "BEI5Y" not in raw and r5 is not None and "UST5Y" in raw:
                be = (raw["UST5Y"] - r5).dropna()
                raw["BEI5Y"] = be
                cards["BEI5Y"] = describe("BEI5Y", be, "5년 기대인플레(명목-실질)", "금리", "%", "美 재무부 계산")
    bls_need = {k: v for k, v in {"CPI": "CUSR0000SA0", "CORE_CPI": "CUSR0000SA0L1E", "PAYEMS": "CES0000000001",
                                  "UNRATE": "LNS14000000"}.items() if k not in raw}
    if bls_need:
        bl = safe(lambda: _bls(bls_need, now_kst().year - 3), {}, "BLS")
        names = {"CPI": ("美 CPI", "idx"), "CORE_CPI": ("美 근원 CPI", "idx"), "PAYEMS": ("美 비농업고용", "천명"), "UNRATE": ("美 실업률", "%")}
        for k, ser in bl.items():
            raw[k] = ser
            cards[k] = describe(k, ser.dropna(), names[k][0], "경제지표", names[k][1], "美 노동통계국(BLS)")
    if "RRP" not in raw:
        rr = safe(lambda: _nyfed_rrp(start), None, "뉴욕연준 역레포")
        if rr is not None and len(rr):
            raw["RRP"] = rr
            cards["RRP"] = describe("RRP", rr, "역레포 잔액", "신용·유동성", "$bn", "뉴욕 연준")
    if "TGA" not in raw:
        tg = safe(lambda: _tga(start), None, "재무부 TGA")
        if tg is not None and len(tg):
            raw["TGA"] = tg
            cards["TGA"] = describe("TGA", tg, "재무부 TGA", "신용·유동성", "$mn", "美 재무부 DTS")
    if "NFCI" not in raw:
        nf = safe(_nfci, None, "시카고연준 NFCI")
        if nf is not None and len(nf):
            raw["NFCI"] = nf
            cards["NFCI"] = describe("NFCI", nf, "시카고연준 금융여건", "신용·유동성", "idx", "시카고 연준")
    # 하이일드 스프레드 대체: 공식 무료 원천이 FRED 뿐이라 HYG/IEF 상대성과(위험선호 대용치)로 표시
    if "HYOAS" not in raw:
        hy = safe(lambda: _yahoo_closes(["HYG", "IEF"]), {}, "HYG/IEF")
        if hy.get("HYG") is not None and hy.get("IEF") is not None:
            ratio = (hy["HYG"] / hy["IEF"]).dropna()
            raw["HY_PROXY"] = ratio
            cards["HY_PROXY"] = describe("HY_PROXY", ratio, "하이일드 대용(HYG/IEF, ↑=위험선호)", "신용·유동성", "ratio", "Yahoo 계산", "pct")

    # Yahoo 대체: 국채 금리 (FRED·재무부 모두 없을 때)
    alt = safe(lambda: _yahoo_closes(["^TNX", "^TYX", "^FVX", "^IRX"]), {}, "yahoo 금리")
    def _y(t):
        s = alt.get(t)
        if s is None or not len(s):
            return None
        return s / 10 if s.tail(20).median() > 20 else s   # 일부 기간 ×10 표기 보정
    for key, tk, name in (("UST10Y", "^TNX", "美 국채 10년"), ("UST30Y", "^TYX", "美 국채 30년"), ("UST5Y", "^FVX", "美 국채 5년"),
                          ("UST3M", "^IRX", "美 국채 3개월")):
        if key not in raw and _y(tk) is not None:
            raw[key] = _y(tk)
            cards[key] = describe(key, raw[key], name, "금리", "%", "Yahoo Finance")
    if "T10Y3M" not in raw and "UST10Y" in raw and "UST3M" in raw:
        sp = (raw["UST10Y"] - raw["UST3M"]).dropna()
        raw["T10Y3M"] = sp
        cards["T10Y3M"] = describe("T10Y3M", sp, "장단기차(10Y-3M)", "금리", "%p", "Yahoo 계산")

    key = os.environ.get("ECOS_API_KEY")
    if key:
        end = now_kst().strftime("%Y%m%d")
        epath = os.path.join(C.STATE_DIR, "ecos.json")          # 한국은행 서버가 안 열릴 때 쓸 마지막 값
        ecache, down = read_json(epath, {}) or {}, False
        for k, (stat, cyc, item, name, group, unit) in C.ECOS_SERIES.items():
            s = None if down else safe(lambda: _ecos(key, stat, cyc, item, start.replace("-", ""), end), None, f"ECOS {k}")
            if s is not None and len(s):
                ecache[k] = [[i.strftime("%Y-%m-%d"), float(v)] for i, v in s.iloc[-800:].items()]
            else:
                down = True                                      # 한 번 막히면 나머지는 기다리지 않고 저장분 사용
                old = [r for r in ecache.get(k) or []]
                if old and (now_kst().replace(tzinfo=None) - pd.Timestamp(old[-1][0])).days <= (10 if cyc == "D" else 60):
                    s = pd.Series([v for _, v in old], index=pd.to_datetime([d for d, _ in old]))
                    log.info("ECOS %s: 저장해 둔 값 사용 (%s)", k, old[-1][0])
            if s is not None and len(s):
                raw[k] = s
                cards[k] = describe(k, s, name, group, unit, "한국은행 ECOS")
        write_json(epath, ecache)
    else:
        log.info("ECOS_API_KEY 없음 → 국고채 금리 생략")

    # 파생 지표
    if "WALCL" in raw and "TGA" in raw and "RRP" in raw:
        w = raw["WALCL"].resample("W-WED").last()
        tga = raw["TGA"].resample("W-WED").last()
        rrp = raw["RRP"].resample("W-WED").last() * 1000  # $bn → $mn
        nl = (w - tga - rrp).dropna() / 1e6  # $tn
        raw["NETLIQ"] = nl
        cards["NETLIQ"] = describe("NETLIQ", nl, "순유동성(연준자산-TGA-역레포)", "신용·유동성", "$tn", "계산", "pct")
    if "COPPER" in raw and "GOLD" in raw:
        cg = (raw["COPPER"] / raw["GOLD"] * 1000).dropna()
        raw["CUGOLD"] = cg
        cards["CUGOLD"] = describe("CUGOLD", cg, "구리/금 비율(×1000)", "원자재", "ratio", "계산")
    for k, base in (("CPI", "CPI"), ("CORE_CPI", "CORE_CPI"), ("CORE_PCE", "CORE_PCE")):
        if base in raw:
            # 월 인덱스로 맞춘 뒤 계산: 결측월(2025년 10월 셧다운)이 있어도 12개월 전과 정확히 비교 (dropna 후 12칸 밀기 버그 방지)
            mth = raw[base].resample("MS").last()
            yoy = (mth / mth.shift(12) - 1) * 100
            ann3 = ((mth / mth.shift(3)) ** 4 - 1) * 100           # 3개월 연율: 최근 방향을 더 빨리 반영
            raw[k + "_YOY"], raw[k + "_3M"] = yoy.dropna(), ann3.dropna()
            if len(yoy.dropna()):
                cards[k + "_YOY"] = describe(k + "_YOY", yoy.dropna(), cards[base]["name"] + " YoY", "경제지표", "%", "계산", "diff")
            if len(ann3.dropna()):
                cards[k + "_3M"] = describe(k + "_3M", ann3.dropna(), cards[base]["name"] + " 3개월 연율", "경제지표", "%", "계산", "diff")
    if "PAYEMS" in raw:
        pm = raw["PAYEMS"].resample("MS").last()
        nfp = pm.diff().dropna()
        raw["NFP_CHG"] = nfp
        cards["NFP_CHG"] = describe("NFP_CHG", nfp, "美 비농업고용 증감", "경제지표", "천명", "FRED 계산", "diff")

    sentiment = {
        "cnn": safe(_cnn_fear_greed, None, "CNN F&G"),
        "crypto": safe(_crypto_fear_greed, None, "Crypto F&G"),
    }
    return {"cards": cards, "sentiment": sentiment}, raw
