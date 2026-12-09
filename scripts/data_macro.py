"""매크로 데이터 수집: Yahoo Finance(지수·환율·원자재), FRED(금리·유동성·경제지표),
ECOS(국고채, 선택), CNN 공포탐욕, alternative.me 코인 공포탐욕."""
import io
import os
from datetime import timedelta

import numpy as np
import pandas as pd

import config as C
from util import log, now_kst, safe, session, num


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


def _ecos(key: str, stat: str, cycle: str, item: str, start: str, end: str) -> pd.Series:
    s = session()
    url = f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/2000/{stat}/{cycle}/{start}/{end}/{item}"
    rows = s.get(url, timeout=30).json()["StatisticSearch"]["row"]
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
    notable = bool(len(hist_chg) > 50 and chg1d is not None and abs(chg1d) >= hist_chg.quantile(0.95))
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
    for t, s in closes.items():
        k = yf_map[t]
        raw[k] = s
        _, name, group, unit = C.YF_MACRO[k]
        cards[k] = describe(k, s, name, group, unit, "Yahoo Finance")

    fred_fail = 0
    for k, (sid, name, group, unit) in C.FRED_SERIES.items():
        if fred_fail >= 2:  # 연속 실패 = 접속 차단 → 나머지는 건너뜀 (재시도로 수십 분 낭비 방지)
            continue
        s = safe(lambda sid=sid: _fred(sid, start), None, f"FRED {sid}")
        if s is not None and len(s):
            raw[k] = s
            cards[k] = describe(k, s, name, group, unit, "FRED")
            fred_fail = 0
        else:
            fred_fail += 1
    if fred_fail >= 2:
        log.warning("FRED 접속 불가 → 금리는 Yahoo 대체값 사용. GitHub Secrets 에 FRED_API_KEY 를 넣으면 해결됩니다")
    # Yahoo 대체: 국채 금리 (FRED 가 없을 때)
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
        for k, (stat, cyc, item, name, group, unit) in C.ECOS_SERIES.items():
            s = safe(lambda: _ecos(key, stat, cyc, item, start.replace("-", ""), end), None, f"ECOS {k}")
            if s is not None and len(s):
                raw[k] = s
                cards[k] = describe(k, s, name, group, unit, "한국은행 ECOS")
    else:
        log.info("ECOS_API_KEY 없음 → 국고채 금리 생략")

    # 파생 지표
    if "WALCL" in raw and "TGA" in raw and "RRP" in raw:
        w = raw["WALCL"].resample("W-WED").last()
        tga = raw["TGA"].resample("W-WED").last()
        rrp = raw["RRP"].resample("W-WED").last() * 1000  # $bn → $mn
        nl = (w - tga - rrp).dropna() / 1e6  # $tn
        raw["NETLIQ"] = nl
        cards["NETLIQ"] = describe("NETLIQ", nl, "순유동성(연준자산-TGA-역레포)", "신용·유동성", "$tn", "FRED 계산", "pct")
    if "COPPER" in raw and "GOLD" in raw:
        cg = (raw["COPPER"] / raw["GOLD"] * 1000).dropna()
        raw["CUGOLD"] = cg
        cards["CUGOLD"] = describe("CUGOLD", cg, "구리/금 비율(×1000)", "원자재", "ratio", "계산")
    for k, base in (("CPI", "CPI"), ("CORE_PCE", "CORE_PCE")):
        if base in raw:
            yoy = (raw[base].pct_change(12) * 100).dropna()
            raw[k + "_YOY"] = yoy
            cards[k + "_YOY"] = describe(k + "_YOY", yoy, cards[base]["name"] + " YoY", "경제지표", "%", "FRED 계산", "diff")
    if "PAYEMS" in raw:
        nfp = raw["PAYEMS"].diff().dropna()
        raw["NFP_CHG"] = nfp
        cards["NFP_CHG"] = describe("NFP_CHG", nfp, "美 비농업고용 증감", "경제지표", "천명", "FRED 계산", "diff")

    sentiment = {
        "cnn": safe(_cnn_fear_greed, None, "CNN F&G"),
        "crypto": safe(_crypto_fear_greed, None, "Crypto F&G"),
    }
    return {"cards": cards, "sentiment": sentiment}, raw
