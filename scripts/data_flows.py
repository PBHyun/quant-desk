"""자금흐름 지도 (요약 페이지): 돈이 어느 자산군으로 들어가고 빠지는지.

1) ETF 설정·환매 추정  : 상장주식수 변화 × 종가 (Yahoo 상장주식수 이력 + 매 실행 스냅숏 누적)
2) ICI 주간 통계        : 장기펀드+ETF 합산 순유출입(주식 국내/해외·채권·원자재), MMF 잔고(대기자금)
3) CFTC TFF            : 레버리지 펀드(헤지펀드·CTA)·자산운용사 선물 순포지션
모두 무료·무키. 각 소스가 실패해도 다른 소스는 그대로 보여주고, 받은 자료는 state 에 누적해 이력을 만든다.
※ MMF 잔고는 구조적으로 늘어나는 추세라 수준이 아니라 '최근 4주 평균 대비 변화'로 해석한다."""
import io
import os
import re
import zipfile
from datetime import timedelta

import numpy as np
import pandas as pd

import config as C
from util import log, now_kst, read_json, safe, session, write_json

STATE_ETF = os.path.join(C.STATE_DIR, "flows_etf_shares.json")
STATE_ICI = os.path.join(C.STATE_DIR, "flows_ici.json")
STATE_CFTC = os.path.join(C.STATE_DIR, "flows_cftc.json")

# 자산군 → (표시 이름, ETF 목록, 지도에서의 성격)
ETF_BUCKETS = [
    ("us_eq", "미국 주식", ["SPY", "IVV", "VOO", "QQQ", "IWM"], "risk"),
    ("dm_eq", "선진국 주식(미국 외)", ["EFA", "VEA"], "risk"),
    ("em_eq", "이머징 주식", ["EEM", "VWO"], "risk"),
    ("kr_eq", "한국 주식(EWY)", ["EWY"], "risk"),
    ("hy", "하이일드 채권", ["HYG", "JNK"], "credit"),
    ("loan", "레버리지론", ["BKLN", "SRLN"], "credit"),
    ("clo_aaa", "CLO AAA", ["JAAA"], "credit"),
    ("clo_bbb", "CLO BBB", ["JBBB"], "credit"),
    ("bdc", "BDC (상장 BDC 묶음)", ["BIZD"], "credit"),
    ("ig", "종합·투자등급 채권", ["AGG", "BND", "LQD"], "safe"),
    ("ust_long", "美 장기국채", ["TLT"], "safe"),
    ("cash", "초단기국채(현금성)", ["SGOV", "BIL", "SHV"], "cash"),
    ("gold", "금", ["GLD", "IAU"], "alt"),
    ("cmdty", "원자재", ["DBC"], "alt"),
    ("infra", "인프라", ["PAVE", "IGF"], "alt"),
    ("btc", "비트코인 현물", ["IBIT"], "alt"),
]
# CFTC TFF (선물 기준) 시장: 키, 표시 이름, 계약 코드, 이름 검색어
CFTC_MKTS = [
    ("es", "S&P500 E-mini", "13874A", "E-MINI S&P 500 -"),
    ("nq", "나스닥100 E-mini", "209742", "NASDAQ MINI"),
    ("rty", "러셀2000 E-mini", "239742", "RUSSELL E-MINI"),
    ("em", "MSCI 이머징 미니", "244042", "MSCI EM INDEX"),
    ("vix", "VIX 선물", "1170E1", "VIX FUTURES"),
    ("ty", "美 10년 국채선물", "043602", "UST 10Y NOTE"),
    ("tu", "美 2년 국채선물", "042601", "UST 2Y NOTE"),
    ("us", "美 장기국채선물", "020601", "UST BOND -"),
]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _f(x):
    try:
        v = float(str(x).replace(",", "").replace("$", "").strip())
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


# ============================== 1) ETF 설정·환매 ==============================
def _snap_val(v):
    """스냅숏 한 칸: 예전 형식(주식수 숫자) 또는 [주식수, 순자산, 가격]."""
    if isinstance(v, (int, float)):
        return [float(v), None, None]
    return (list(v) + [None, None, None])[:3]


def _etf_one(t: str, start: str, snap: dict) -> dict | None:
    """Yahoo 상장주식수 이력(get_shares_full)이 ETF 는 대부분 비어 있음(12/12 실측 0/25) →
    매 실행 스냅숏(주식수·순자산 totalAssets·가격)을 쌓아 흐름을 계산. 주식수가 없으면 순자산 변화 − 가격효과로 추정."""
    import yfinance as yf
    tk = yf.Ticker(t)
    sh = None
    try:
        s_ = tk.get_shares_full(start=start)
        if s_ is not None and len(s_):
            s_ = s_[~s_.index.duplicated(keep="last")]
            s_.index = pd.to_datetime(s_.index).tz_localize(None).normalize()
            sh = s_.groupby(level=0).last().astype(float)
    except Exception:  # noqa: BLE001
        sh = None
    px = yf.download(t, start=start, interval="1d", auto_adjust=False, progress=False, threads=False)
    if px is None or not len(px):
        return None
    close = px["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    close.index = pd.to_datetime(close.index).tz_localize(None).normalize()
    shares = aum = None
    try:
        fi = tk.fast_info
        shares = fi["shares"] if "shares" in list(fi.keys()) else None
    except Exception:  # noqa: BLE001
        shares = None
    try:
        info = tk.info or {}
        shares = shares or info.get("sharesOutstanding")
        aum = info.get("totalAssets") or info.get("netAssets")
    except Exception:  # noqa: BLE001
        pass
    today = close.index[-1].strftime("%Y-%m-%d")
    if shares or aum:
        snap.setdefault(t, {})[today] = [float(shares) if shares else None, float(aum) if aum else None, float(close.iloc[-1])]
    idx = close.index
    mine = {pd.Timestamp(k): _snap_val(v) for k, v in (snap.get(t) or {}).items()}
    # (12/24) 야후의 ETF 주식수·순자산은 며칠째 같은 값인 경우가 많고, 이력(get_shares_full)과 스냅숏은 서로 다른 출처라
    # 이어 붙이면 이음매에서 가짜 유출입(-600억$대)이 생겼음 → 섞지 않고, 실제로 갱신되는 값만 사용
    if sh is not None and len(sh) >= 2 and sh.nunique() >= 2 and (idx[-1] - sh.index.max()).days <= 10:
        shd = sh.reindex(idx.union(sh.index)).sort_index().ffill().reindex(idx)
        flow = (shd.diff() * close).fillna(0.0)
        aum_now, src = (float(shd.iloc[-1] * close.iloc[-1]) if shd.notna().iloc[-1] else aum), "Yahoo 주식수"
        days = int(shd.notna().sum())
    else:
        ks = sorted(mine)
        if len(ks) < 2:
            return {"ticker": t, "pending": True, "aum": aum}
        if len(ks) >= 4 and max(len({mine[k][0] for k in ks if mine[k][0]}), len({mine[k][1] for k in ks if mine[k][1]})) < 2:
            return {"ticker": t, "stale": True, "aum": aum}          # 원천이 갱신되지 않음 → 흐름 0 이 아니라 '알 수 없음'
        fl = {}
        for k0, k1 in zip(ks, ks[1:]):
            s0, a0, p0 = mine[k0]
            s1, a1, p1 = mine[k1]
            if s0 and s1 and p1:
                fl[k1] = (s1 - s0) * p1
            elif a0 and a1 and p0 and p1:
                fl[k1] = a1 - a0 * (p1 / p0)          # 순자산 변화에서 가격 변동분을 뺀 순유입 추정
        if not fl:
            return {"ticker": t, "pending": True, "aum": aum}
        flow = pd.Series(fl).sort_index()
        aum_now, src, days = aum, "스냅숏", len(ks)
    if not float(flow.abs().sum()):
        return {"ticker": t, "stale": True, "aum": aum}
    last = flow.index[-1]
    span = (last - flow.index[0]).days + 1
    win = lambda n: float(flow[flow.index > last - timedelta(days=n)].sum()) if span >= n * 0.9 else None      # 기록이 기간보다 짧으면 비움
    weekly = flow.resample("W-FRI").sum().iloc[-26:]
    return {"ticker": t, "aum": aum_now, "f1w": win(7), "f4w": win(28), "f13w": win(91), "src": src,
            "asof": last.strftime("%Y-%m-%d"), "days": days,
            "weekly": [[d.strftime("%Y-%m-%d"), round(float(v) / 1e6, 1)] for d, v in weekly.items()]}


def etf_flows() -> dict:
    from concurrent.futures import ThreadPoolExecutor
    snap = read_json(STATE_ETF, {}) or {}
    start = (now_kst() - timedelta(days=200)).strftime("%Y-%m-%d")
    tickers = [t for _, _, ts, _ in ETF_BUCKETS for t in ts]
    with ThreadPoolExecutor(4) as ex:
        res = dict(zip(tickers, ex.map(lambda t: safe(lambda: _etf_one(t, start, snap), None, f"ETF 자금 {t}"), tickers)))
    cut = (now_kst() - timedelta(days=400)).strftime("%Y-%m-%d")
    snap = {t: {d: v for d, v in s.items() if d >= cut} for t, s in snap.items()}
    write_json(STATE_ETF, snap)
    buckets = []
    tot = lambda gs, k: sum(g[k] for g in gs) if all(g[k] is not None for g in gs) else None
    for key, name, ts, kind in ETF_BUCKETS:
        got = [res[t] for t in ts if res.get(t) and not res[t].get("pending") and not res[t].get("stale")]
        if not got:
            pend = any(res.get(t) and res[t].get("pending") for t in ts)
            buckets.append({"key": key, "name": name, "kind": kind, "tickers": ts, "ok": False, "pending": pend,
                            "stale": any(res.get(t) and res[t].get("stale") for t in ts)})
            continue
        aum = sum(g["aum"] or 0 for g in got)
        wk = {}
        for g in got:
            for d, v in g["weekly"]:
                wk[d] = wk.get(d, 0) + v
        buckets.append({"key": key, "name": name, "kind": kind, "tickers": ts, "ok": True, "aum": aum,
                        "f1w": tot(got, "f1w"), "f4w": tot(got, "f4w"), "f13w": tot(got, "f13w"), "part": len(got) < len(ts),
                        "pct4w": (tot(got, "f4w") / aum) if aum and tot(got, "f4w") is not None else None,
                        "weekly": sorted(wk.items())[-26:], "src": "/".join(sorted({g["src"] for g in got}))})
    ok = [v for v in res.values() if v and not v.get("pending") and not v.get("stale")]
    n_stale = sum(1 for v in res.values() if v and v.get("stale"))
    n_pend = sum(1 for v in res.values() if v and v.get("pending"))
    log.info("ETF 자금흐름: %d/%d 종목 (스냅숏 쌓는 중 %d, 원천 미갱신 %d)", len(ok), len(tickers), n_pend, n_stale)
    return {"asof": max((v["asof"] for v in ok), default=None), "buckets": buckets,
            "tickers": ok, "n_ok": len(ok), "n_pending": n_pend, "n_stale": n_stale, "n": len(tickers)}


# ============================== 2) ICI 주간 ==============================
# ICI 는 GitHub 서버 접속을 막음(12/12~ 403) → 집 PC 업로더(tools/ici-uploader)가 집 인터넷으로 받은 표를
# ici-raw 브랜치에 올리고, 여기서는 그걸 먼저 읽음. 10일 넘게 안 올라왔으면 ICI 직접 접속을 시도.
ICI_SRC = {}
ICI_UP = {}   # 집 PC 업로드 날짜 (파일별, 오래된 것도 기록 → 멈춤 경고용)


def _ici_raw(name: str) -> str | None:
    repo = os.environ.get("GITHUB_REPOSITORY") or "PBHyun/quant-desk"
    r = session(UA).get(f"https://raw.githubusercontent.com/{repo}/ici-raw/{name}.html", timeout=20)
    if not r.ok or "<table" not in r.text:
        return None
    m = re.search(r"quantdesk-fetched (\d{4}-\d{2}-\d{2})", r.text[:300])
    if m:
        ICI_UP[name] = m.group(1)
    if not m or m.group(1) < (now_kst() - timedelta(days=10)).strftime("%Y-%m-%d"):
        log.warning("ICI 원본(%s): 집 PC 업로드가 10일 넘게 없음 (%s)", name, m.group(1) if m else "날짜 없음")
        return None
    ICI_SRC[name] = f"집 PC 업로드 {m.group(1)}"
    return r.text


def _tables(url: str) -> list[pd.DataFrame]:
    name = url.rstrip("/").split("/")[-1]
    raw = safe(lambda: _ici_raw(name), None, f"ICI 원본 {name}")
    if raw:
        return pd.read_html(io.StringIO(raw))
    s_ = session(UA)
    s_.headers.update({"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                       "Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.ici.org/research/stats"})
    r = s_.get(url, timeout=30)
    r.raise_for_status()
    ICI_SRC[name] = "ICI 직접"
    return pd.read_html(io.StringIO(r.text))


def ofr_mmf(st: dict) -> None:
    """미 재무부 금융조사국(OFR) MMF 전체 투자 합계 (월말, SEC N-MFP 기반, 키 불필요) → 십억 달러."""
    r = session(UA).get("https://data.financialresearch.gov/v1/series/timeseries", timeout=30,
                        params={"mnemonic": "MMF-MMF_TOT-M", "start_date": (now_kst() - timedelta(days=800)).strftime("%Y-%m-%d")})
    r.raise_for_status()
    j = r.json()
    rows = j if isinstance(j, list) else (j.get("timeseries", {}).get("aggregation") or j.get("data") or [])
    out = {}
    for x in rows:
        d, v = (x[0], x[1]) if isinstance(x, (list, tuple)) else (x.get("date"), x.get("value"))
        if d and v is not None:
            v = float(v)
            out[str(d)[:10]] = v / 1e9 if v > 1e7 else v      # 달러 단위로 오면 십억 달러로
    if not out:
        raise ValueError(f"OFR 응답 형식 다름: {str(j)[:120]}")
    st["mmf_ofr"] = out


def _promote(df: pd.DataFrame) -> pd.DataFrame:
    """ICI 표는 날짜가 머리줄(<th>)이 아니라 첫 행에 있음 → 첫 행을 열 이름으로 올림."""
    if not _date_cols(df) and len(df) > 1 and any(re.search(r"\d{1,2}/\d{1,2}/\d{4}", str(x)) for x in df.iloc[0]):
        head = [str(x) for x in df.iloc[0]]
        df = df.iloc[1:].reset_index(drop=True)
        df.columns = head
    return df


def _date_cols(df: pd.DataFrame) -> list:
    out = []
    for c in df.columns:
        txt = " ".join(str(x) for x in (c if isinstance(c, tuple) else (c,)))
        m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", txt)
        if m:
            out.append((c, f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"))
    return out


def ici_combined(st: dict) -> None:
    """장기 뮤추얼펀드 + ETF 합산 주간 순유출입 (백만 달러)."""
    for df in _tables("https://www.ici.org/research/stats/combined_flows"):
        df = _promote(df)
        dc = _date_cols(df)
        if len(dc) < 2:
            continue
        lab = df.iloc[:, 0].astype(str).str.strip()
        if not lab.str.contains("Equity").any():
            continue
        names = ["Equity", "Domestic", "World", "Hybrid", "Bond", "Taxable", "Municipal", "Commodity", "Total"]
        seen = {}
        for i, nm in enumerate(lab):
            base = next((n for n in names if nm.startswith(n)), None)
            if base and base not in seen:
                seen[base] = i
        for col, d in dc:
            row = {n: _f(df.iloc[i][col]) for n, i in seen.items()}
            if any(v is not None for v in row.values()):
                st.setdefault("combined", {})[d] = row
        return
    raise ValueError("ICI 합산 흐름 표 못 찾음")


def ici_mmf(st: dict) -> None:
    """MMF 잔고 (십억 달러): 합계·개인·기관."""
    for df in _tables("https://www.ici.org/research/stats/mmf"):
        df = _promote(df)
        dc = [x for x in _date_cols(df)]
        if not dc:
            continue
        lab = df.iloc[:, 0].astype(str).str.strip()
        if not lab.str.match(r"^Total").any():
            continue
        i_tot = int(np.where(lab.str.match(r"^Total"))[0][-1])
        rows = {"total": i_tot}
        for j in range(i_tot + 1, min(i_tot + 3, len(lab))):
            if lab.iloc[j].startswith("Retail"):
                rows["retail"] = j
            elif lab.iloc[j].startswith("Institutional"):
                rows["inst"] = j
        for col, d in dc:
            rec = {k: _f(df.iloc[i][col]) for k, i in rows.items()}
            if rec.get("total"):
                st.setdefault("mmf", {})[d] = rec
        return
    raise ValueError("ICI MMF 표 못 찾음")


def ici() -> dict:
    st = read_json(STATE_ICI, {}) or {}
    errs = []
    for fn, nm in ((ici_combined, "ICI 펀드·ETF 흐름"), (ici_mmf, "ICI MMF"), (ofr_mmf, "OFR 전체 MMF(월간)")):
        try:
            fn(st)
        except Exception as e:  # noqa: BLE001
            errs.append(f"{nm}: {str(e)[:80]}")
            log.warning("%s 실패: %s", nm, str(e)[:120])
    if not st.get("mmf") or max(st["mmf"]) < (now_kst() - timedelta(days=14)).strftime("%Y-%m-%d"):
        try:   # ICI 가 GitHub 서버를 막을 때(12/12 403): 연준 H.6 개인 MMF(WRMFNS, 주간, 십억 달러)로 대체
            from data_macro import _fred
            f = _fred("WRMFNS", (now_kst() - timedelta(days=400)).strftime("%Y-%m-%d"))
            st["mmf_fred"] = {d.strftime("%Y-%m-%d"): float(v) for d, v in f.items()}
            log.info("MMF 대체: FRED WRMFNS %d주", len(f))
        except Exception as e:  # noqa: BLE001
            errs.append(f"FRED 개인 MMF: {str(e)[:60]}")
    write_json(STATE_ICI, st)
    comb = dict(sorted((st.get("combined") or {}).items())[-26:])
    mmf = dict(sorted((st.get("mmf") or {}).items())[-52:])
    src = f"ICI 전체 MMF · {ICI_SRC.get('mmf', '이전 기록')}"
    fresh = bool(mmf) and max(mmf) >= (now_kst() - timedelta(days=14)).strftime("%Y-%m-%d")
    if not fresh and st.get("mmf_fred"):   # ICI 최신 자료가 있으면 주 수가 적어도 ICI 사용 (매주 쌓임)
        mmf = {d: {"total": v, "retail": v} for d, v in sorted(st["mmf_fred"].items())[-52:]}
        src = "연준 H.6 개인 MMF (ICI 접속 차단으로 대체)"
    md = list(mmf)
    tot = [mmf[d].get("total") for d in md]
    chg = [None] + [(b - a) if a and b else None for a, b in zip(tot, tot[1:])]
    return {"combined": {"dates": list(comb), "rows": {k: [comb[d].get(k) for d in comb]
                                                        for k in ("Equity", "Domestic", "World", "Bond", "Taxable", "Commodity", "Hybrid", "Total")}},
            "mmf": {"dates": md, "total": tot, "retail": [mmf[d].get("retail") for d in md], "inst": [mmf[d].get("inst") for d in md], "chg": chg, "src": src},
            "mmf_ofr": dict(sorted((st.get("mmf_ofr") or {}).items())[-25:]),
            "combined_src": ICI_SRC.get("combined_flows") or ("이전 기록" if comb else None),
            "upload": {"last": min(ICI_UP.values()) if ICI_UP else None,   # 둘 중 더 오래된 업로드 날짜
                       "stale": not all(ICI_SRC.get(n, "").startswith(("집 PC", "ICI 직접")) for n in ("combined_flows", "mmf"))},
            "errors": errs}


# ============================== 3) CFTC TFF ==============================
_CF = {"date": "report_date_as_yyyy_mm_dd", "code": "cftc_contract_market_code", "name": "market_and_exchange_names",
       "oi": "open_interest_all", "lev_l": "lev_money_positions_long", "lev_s": "lev_money_positions_short",
       "am_l": "asset_mgr_positions_long", "am_s": "asset_mgr_positions_short"}


def _cftc_socrata(since: str) -> list[dict]:
    codes = ",".join(f"'{c}'" for _, _, c, _ in CFTC_MKTS)
    r = session(UA).get("https://publicreporting.cftc.gov/resource/gpe5-46if.json", timeout=40, params={
        "$where": f"report_date_as_yyyy_mm_dd >= '{since}' AND cftc_contract_market_code in({codes})",
        "$select": ",".join(_CF.values()), "$limit": 5000, "$order": "report_date_as_yyyy_mm_dd"})
    r.raise_for_status()
    return r.json()


def _cftc_zip(year: int) -> list[dict]:
    r = session(UA).get(f"https://www.cftc.gov/files/dea/history/fut_fin_txt_{year}.zip", timeout=60)
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    df = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)
    col = {c.lower().replace("-", "_"): c for c in df.columns}
    pick = lambda k: col.get(k) or col.get(k + "_all") or next((v for kk, v in col.items() if kk.startswith(k)), None)
    out = []
    for _, x in df.iterrows():
        out.append({_CF["date"]: str(x[pick("report_date_as_yyyy_mm_dd")])[:10], _CF["code"]: str(x[pick("cftc_contract_market_code")]).strip(),
                    _CF["name"]: x[pick("market_and_exchange_names")], _CF["oi"]: x[pick("open_interest_all")],
                    _CF["lev_l"]: x[pick("lev_money_positions_long")], _CF["lev_s"]: x[pick("lev_money_positions_short")],
                    _CF["am_l"]: x[pick("asset_mgr_positions_long")], _CF["am_s"]: x[pick("asset_mgr_positions_short")]})
    return out


def cftc() -> dict:
    st = read_json(STATE_CFTC, {}) or {}
    since = (now_kst() - timedelta(days=380)).strftime("%Y-%m-%d")
    have_old = min((d for m in st.values() for d in m), default="9999") <= since
    rows, err = [], None
    try:
        rows = _cftc_socrata(max(since, max((d for m in st.values() for d in m), default=since)) if have_old else since)
    except Exception as e:  # noqa: BLE001
        err = f"CFTC API: {str(e)[:80]}"
        log.warning("CFTC 공개 API 실패 → 연도별 파일로 재시도: %s", str(e)[:120])
        for y in sorted({now_kst().year - 1, now_kst().year}):
            rows += safe(lambda y=y: _cftc_zip(y), [], f"CFTC {y} 파일") or []
    by_code = {c: k for k, _, c, _ in CFTC_MKTS}
    by_name = [(kw, k) for k, _, _, kw in CFTC_MKTS]
    for x in rows:
        d = str(x.get(_CF["date"]) or "")[:10]
        k = by_code.get(str(x.get(_CF["code"]) or "").strip()) or next((k for kw, k in by_name if kw in str(x.get(_CF["name"]) or "")), None)
        if not k or not d:
            continue
        v = {f: _f(x.get(_CF[f])) for f in ("oi", "lev_l", "lev_s", "am_l", "am_s")}
        if v["lev_l"] is None:
            continue
        st.setdefault(k, {})[d] = [v["oi"], v["lev_l"], v["lev_s"], v["am_l"], v["am_s"]]
    st = {k: {d: v for d, v in m.items() if d >= since} for k, m in st.items()}
    if rows or not os.path.exists(STATE_CFTC):
        write_json(STATE_CFTC, st)
    out = []
    for k, name, _, _ in CFTC_MKTS:
        m = st.get(k) or {}
        ds = sorted(m)
        if len(ds) < 2:
            continue
        net = np.array([m[d][1] - m[d][2] for d in ds], float)
        am = np.array([(m[d][3] or 0) - (m[d][4] or 0) for d in ds], float)
        oi = m[ds[-1]][0]
        out.append({"key": k, "name": name, "asof": ds[-1], "net": float(net[-1]), "chg1w": float(net[-1] - net[-2]),
                    "chg4w": float(net[-1] - net[-5]) if len(net) >= 5 else None,
                    "pct52": float((net[:-1] < net[-1]).mean() * 100) if len(net) >= 10 else None,
                    "net_oi": float(net[-1] / oi) if oi else None, "am_net": float(am[-1]), "am_chg1w": float(am[-1] - am[-2]),
                    "series": [[d, float(v)] for d, v in zip(ds[-52:], net[-52:])]})
    log.info("CFTC 레버리지 펀드: %d개 시장", len(out))
    return {"rows": out, "error": err if not out else None}


# ============================== 4) 국내: 금투협 종합통계 (공공데이터포털) ==============================
# 금융위원회_금융투자협회종합통계정보 — DATA_GO_KR_KEY(주식시세와 같은 계정 키). 다음 영업일 13시 이후 갱신.
KOFIA = "https://apis.data.go.kr/1160100/service/GetKofiaStatisticsInfoService/"
STATE_KOFIA = os.path.join(C.STATE_DIR, "flows_kofia.json")
KOFIA_OPS = {
    # 키: (오퍼레이션, {보관 칸: 원천 칸})   ※ 칸 이름은 실제 응답 확인된 것
    "mkt": ("getSecuritiesMarketTotalCapitalInfo", {"dep": "invrDpsgAmt", "drv": "onbdDrvPrdTrRcAdvAmt", "rp": "toCstRpchCndBndSlgBal",
                                                     "unpaid": "brkTrdUcolMny", "forced": "brkTrdUcolMnyVsOppsTrdAmt",
                                                     "forced_pct": "ucolMnyVsOppsTrdRlImpt"}),
    "credit": ("getGrantingOfCreditBalanceInfo", {"loan": "crdTrFingWhl", "loan_kospi": "crdTrFingScrs", "loan_kosdaq": "crdTrFingKosdaq",
                                                  "short_loan": "crdTrLndrWhl", "pledge": "dpsgScrtMogFing"}),
}
# 카테고리형(하루에 여러 행): 펀드 순자산(유형×공모/사모), CMA(운용대상×개인/기관) — 활용가이드로 확인한 이름
KOFIA_CAT = {
    "fund": ("getFundTotalNetEssetInfo", ("ctg", "tstMthdCtg"), "nPptTotAmt"),
    "cma": ("getCMAStatus", ("mngInvTgt", "invrCtg"), "actBal"),
}


def _kofia_get(op: str, params: dict) -> tuple[list, int]:
    from data_kr import _gov_key
    key = _gov_key()
    if not key:
        raise RuntimeError("DATA_GO_KR_KEY 없음")
    r = session(UA).get(KOFIA + op, timeout=(15, 40), params={"serviceKey": key, "resultType": "json", **params})
    try:
        j = r.json()
    except ValueError:
        m = re.search(r"<(?:returnAuthMsg|errMsg|resultMsg)>([^<]+)<", r.text)
        raise RuntimeError(f"HTTP {r.status_code} {m.group(1) if m else r.text[:120]}")
    hd = (j.get("response") or {}).get("header") or {}
    if str(hd.get("resultCode", "")) not in ("00", "0"):
        raise RuntimeError(f"{hd.get('resultCode')} {hd.get('resultMsg')}")
    body = j["response"]["body"]
    items = (body.get("items") or {})
    items = items.get("item", []) if isinstance(items, dict) else []
    return ([items] if isinstance(items, dict) else items), int(body.get("totalCount") or 0)


def kofia() -> dict:
    st = read_json(STATE_KOFIA, {}) or {}
    errs = []
    for k, (op, fields) in KOFIA_OPS.items():
        have = st.setdefault(k, {})
        since = (pd.Timestamp(max(have)) - pd.Timedelta(days=14)).strftime("%Y%m%d") if have else None
        try:
            page, got = 1, 0
            while page <= 3:
                items, total = _kofia_get(op, {"numOfRows": 3000, "pageNo": page, **({"beginBasDt": since} if since else {})})
                for x in items:
                    d = str(x.get("basDt") or "")
                    if len(d) == 8:
                        have[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = {a: _f(x.get(b)) for a, b in fields.items()}
                got += len(items)
                if not items or got >= total:
                    break
                page += 1
            if items and not st.get("_keys", {}).get(k):
                st.setdefault("_keys", {})[k] = sorted(items[0].keys())
            log.info("금투협 %s: %d행 (보유 %d일)", op, got, len(have))
        except Exception as e:  # noqa: BLE001
            errs.append(f"금투협 {op}: {str(e)[:80]}")
            log.warning("금투협 %s 실패: %s", op, str(e)[:150])
    st.pop("_probe", None)
    for k, (op, cats, vf) in KOFIA_CAT.items():
        have = st.setdefault(k, {})
        since = (pd.Timestamp(max(have)) - pd.Timedelta(days=14)) if have else (now_kst().replace(tzinfo=None) - timedelta(days=420))
        try:
            page, got = 1, 0
            while page <= 6:
                items, total = _kofia_get(op, {"numOfRows": 3000, "pageNo": page, "beginBasDt": since.strftime("%Y%m%d")})
                for x in items:
                    d = str(x.get("basDt") or "")
                    v = _f(x.get(vf))
                    if len(d) == 8 and v is not None:
                        have.setdefault(f"{d[:4]}-{d[4:6]}-{d[6:]}", {})["|".join(str(x.get(c) or "-").strip() for c in cats)] = v
                got += len(items)
                if not items or got >= total:
                    break
                page += 1
            log.info("금투협 %s: %d행 (보유 %d일)", op, got, len(have))
        except Exception as e:  # noqa: BLE001
            errs.append(f"금투협 {op}: {str(e)[:80]}")
            log.warning("금투협 %s 실패: %s", op, str(e)[:150])
    for k in list(KOFIA_OPS) + list(KOFIA_CAT):
        st[k] = dict(sorted(st.get(k, {}).items())[-800:])
    write_json(STATE_KOFIA, st)
    out = {"errors": errs}
    M, Cr = st.get("mkt") or {}, st.get("credit") or {}

    def ser(m, f, n=260):
        pts = [(d, v.get(f)) for d, v in sorted(m.items()) if v.get(f) is not None]
        return pts[-n:]
    dep = ser(M, "dep", 400)
    if len(dep) >= 25:
        v = [x for _, x in dep]
        base = float(np.median(v[-251:-1])) if len(v) > 60 else float(np.median(v[:-1]))
        out["deposit"] = {"asof": dep[-1][0], "now": v[-1], "chg5": v[-1] - v[-6], "chg20": v[-1] - v[-21], "vs_median": v[-1] / base - 1,
                          "series": [[d, round(x / 1e12, 2)] for d, x in dep[-260:]]}
    loan = ser(Cr, "loan", 400)
    if len(loan) >= 25:
        v = [x for _, x in loan]
        last = Cr[loan[-1][0]]
        out["credit"] = {"asof": loan[-1][0], "now": v[-1], "chg20_pct": v[-1] / v[-21] - 1, "chg5_pct": v[-1] / v[-6] - 1,
                         "kospi": last.get("loan_kospi"), "kosdaq": last.get("loan_kosdaq"), "pledge": last.get("pledge"),
                         "series": [[d, round(x / 1e12, 2)] for d, x in loan[-260:]]}
    fp = ser(M, "forced_pct", 60)
    if fp:
        last = M[fp[-1][0]]
        out["forced"] = {"asof": fp[-1][0], "pct": fp[-1][1], "amt": last.get("forced"), "unpaid": last.get("unpaid"),
                         "pct_avg20": float(np.mean([x for _, x in fp[-20:]]))}
    rp = ser(M, "rp", 60)
    if len(rp) >= 21:
        out["rp"] = {"now": rp[-1][1], "chg20": rp[-1][1] - rp[-21][1]}
    # 펀드 순자산: 유형별(공모+사모 합) — 단기금융(MMF)·채권형은 가격 변동이 작아 순자산 변화 ≈ 자금 유출입, 주식형은 평가손익 포함
    F_ = st.get("fund") or {}
    fds = sorted(F_)
    if len(fds) >= 21:
        def tot(d, ctg):
            return sum(v for kk, v in F_[d].items() if kk.split("|")[0] == ctg) or None
        rows = []
        for ctg, nm in (("단기금융", "MMF(단기금융)"), ("채권형", "채권형"), ("주식형", "주식형"), ("재간접", "재간접"),
                        ("부동산", "부동산"), ("특별자산", "특별자산(인프라 등)"), ("파생상품", "파생형"), ("합계", "전체")):
            ser_ = [(d, tot(d, ctg)) for d in fds]
            ser_ = [(d, v) for d, v in ser_ if v]
            if len(ser_) < 21:
                continue
            v = [x for _, x in ser_]
            rows.append({"ctg": ctg, "name": nm, "now": v[-1], "chg5": v[-1] - v[-6], "chg20": v[-1] - v[-21],
                         "chg60": v[-1] - v[-61] if len(v) > 60 else None, "series": [[d, round(x / 1e12, 2)] for d, x in ser_[-260:]]})
        out["funds"] = {"asof": fds[-1], "rows": rows}
    Cm = st.get("cma") or {}
    cds = sorted(Cm)
    if len(cds) >= 21:
        def ctot(d):
            vals = [v for kk, v in Cm[d].items() if kk.split("|")[0] == "합계"]
            return sum(vals) if vals else None
        ser_ = [(d, ctot(d)) for d in cds]
        ser_ = [(d, v) for d, v in ser_ if v]
        if len(ser_) >= 21:
            v = [x for _, x in ser_]
            out["cma"] = {"asof": ser_[-1][0], "now": v[-1], "chg20": v[-1] - v[-21], "chg5": v[-1] - v[-6],
                          "series": [[d, round(x / 1e12, 2)] for d, x in ser_[-260:]]}
    return out


# ============================== 해석 (규칙) ==============================
def signals(etf: dict, ic: dict, cf: dict, kr: dict | None = None) -> list[dict]:
    """자금흐름을 한 줄 판단으로. tone: on(위험선호) / off(위험회피·대기) / rot(대체자산 이탈) / warn(포지션 과밀)."""
    out = []
    B = {b["key"]: b for b in (etf or {}).get("buckets", []) if b.get("ok") and b.get("f4w") is not None and not b.get("part")}      # 4주치가 온전한 것만 판정에 사용
    g = lambda *ks: sum(B[k]["f4w"] for k in ks if k in B) if any(k in B for k in ks) else None
    eq, cash = (g("us_eq", "dm_eq", "em_eq", "kr_eq") if "us_eq" in B else None), g("cash")
    safe_, alt = g("ig", "ust_long"), g("gold", "cmdty", "infra", "btc")
    mm = (ic or {}).get("mmf") or {}
    chg = [x for x in (mm.get("chg") or []) if x is not None]
    mmf4 = sum(chg[-4:]) if len(chg) >= 4 else None
    mmf_avg = (sum(chg[-13:]) / len(chg[-13:]) * 4) if len(chg) >= 8 else None
    mmf_up = mmf4 is not None and (mmf4 > (mmf_avg if mmf_avg is not None else 0))
    B9 = lambda v: f"{'+' if v >= 0 else '−'}${abs(v) / 1e9:.1f}B"
    if eq is not None:
        if eq < 0 and (mmf_up or (cash or 0) > 0):
            out.append({"tone": "off", "title": "디리스킹 → 대기자금 적립",
                        "detail": f"주식 ETF 4주 {B9(eq)}, 현금성(초단기국채 ETF {B9(cash or 0)}·MMF {B9(mmf4 * 1e9) if mmf4 is not None else '-'}) 증가. "
                                  "주식 밖으로 나왔지만 현금성에 머무는 드라이파우더 — 재진입 여력은 남아 있음."})
        elif eq < 0 and ((safe_ or 0) > 0 or (alt or 0) > 0):
            dest = " · ".join(n for n, v in (("채권", safe_), ("금·원자재·인프라·코인", alt)) if (v or 0) > 0)
            out.append({"tone": "rot", "title": f"주식 → {dest} 로테이션",
                        "detail": f"주식 ETF 4주 {B9(eq)}, 대체·안전자산으로 이동. 현금 대기가 아니라 다른 시장으로 빠지는 흐름이라 주식에는 비우호."})
        elif eq > 0 and mmf4 is not None and mmf4 < 0:
            out.append({"tone": "on", "title": "대기자금 투입 (MMF → 주식)",
                        "detail": f"주식 ETF 4주 {B9(eq)} 유입, MMF 4주 {B9(mmf4 * 1e9)} 감소. 현금이 위험자산으로 이동하는 리스크온."})
        elif eq > 0:
            out.append({"tone": "on", "title": "주식 순유입 지속", "detail": f"주식 ETF 4주 {B9(eq)} 유입. MMF 4주 {B9(mmf4 * 1e9) if mmf4 is not None else '자료 부족'} — 대기자금 소진 전이면 추가 여력."})
    for b in ("em_eq", "kr_eq"):
        x = B.get(b)
        if x and x.get("pct4w") is not None and abs(x["pct4w"]) >= 0.03:
            out.append({"tone": "on" if x["pct4w"] > 0 else "off", "title": f"{x['name']} 4주 AUM 대비 {x['pct4w'] * 100:+.1f}%",
                        "detail": "이머징·한국 ETF 설정/환매는 외국인 패시브 수급의 선행 신호로 봄 (EWY 환매 확대 = 외국인 매도 압력)."})
    K = kr or {}
    dp, cr = K.get("deposit"), K.get("credit")
    if dp and cr:
        if dp["chg20"] > 0 and cr["chg20_pct"] > 0.05:
            out.append({"tone": "on", "title": "국내 개인 자금 유입 + 레버리지 확대",
                        "detail": f"투자자예탁금 20일 {dp['chg20'] / 1e12:+.1f}조, 신용융자 20일 {cr['chg20_pct'] * 100:+.1f}%. 대기자금과 빚투가 함께 늘어나는 국면 — 추세는 강하지만 과열 경계."})
        elif dp["chg20"] < 0 and cr["chg20_pct"] < -0.03:
            out.append({"tone": "off", "title": "국내 디레버리징",
                        "detail": f"예탁금 20일 {dp['chg20'] / 1e12:+.1f}조, 신용융자 20일 {cr['chg20_pct'] * 100:+.1f}%. 개인 자금 이탈과 신용 축소가 동시에 진행."})
        elif dp["chg20"] > 0 and cr["chg20_pct"] <= 0.02:
            out.append({"tone": "on", "title": "국내 대기자금 적립 (레버리지는 잠잠)",
                        "detail": f"예탁금 20일 {dp['chg20'] / 1e12:+.1f}조 증가, 신용융자는 {cr['chg20_pct'] * 100:+.1f}%. 현금으로 들어와 대기 중 — 매수 여력."})
    fr = {r["ctg"]: r for r in (K.get("funds") or {}).get("rows", [])}
    mmf_kr, eqf = fr.get("단기금융"), fr.get("주식형")
    if mmf_kr and abs(mmf_kr["chg20"]) >= 5e12:
        out.append({"tone": "off" if mmf_kr["chg20"] > 0 else "on",
                    "title": f"국내 MMF 20일 {mmf_kr['chg20'] / 1e12:+.1f}조",
                    "detail": ("법인·기관 단기자금이 MMF로 대기 — 위험자산 투입 전 파킹." if mmf_kr["chg20"] > 0 else
                               "MMF 자금 이탈 — 주식·채권 등으로 이동했거나 분기말·납세 자금 수요.") +
                              (f" (CMA 20일 {K['cma']['chg20'] / 1e12:+.1f}조)" if K.get("cma") else "")})
    fc = K.get("forced")
    if fc and fc.get("pct") and fc["pct"] >= max(3, fc["pct_avg20"] * 2):
        out.append({"tone": "warn", "title": f"반대매매 비중 {fc['pct']:.1f}% (20일 평균 {fc['pct_avg20']:.1f}%)",
                    "detail": "미수금 대비 반대매매가 급증 — 신용·미수 물량의 강제 청산이 하락을 키우는 구간."})
    for r in (cf or {}).get("rows", []):
        if r["key"] in ("es", "nq") and r.get("pct52") is not None:
            top = max(1, round(100 - r["pct52"]))
            if r["pct52"] <= 10:
                t = "순숏 과밀" if r["net"] < 0 else "순롱 급감"
                out.append({"tone": "warn", "title": f"{r['name']} 레버리지 펀드 {t} (1년 범위 하단, 하위 {max(1, round(r['pct52']))}%)",
                            "detail": "헤지펀드·CTA가 1년 중 가장 숏 쪽으로 기운 상태 — 반등 시 숏커버링으로 상승이 가팔라질 수 있음."})
            elif r["pct52"] >= 90:
                t = "순롱 과밀" if r["net"] > 0 else "순숏 급감(숏커버링 진행)"
                out.append({"tone": "warn", "title": f"{r['name']} 레버리지 펀드 {t} (1년 범위 상단, 상위 {top}%)",
                            "detail": "헤지펀드·CTA 포지션이 1년 중 가장 롱 쪽 — 추가 매수 여력이 줄고, 악재 시 디레버리징 매물 출회 리스크."})
    return out


def collect() -> dict:
    etf = safe(etf_flows, {}, "ETF 자금흐름") or {}
    ic = safe(ici, {}, "ICI") or {}
    cf = safe(cftc, {}, "CFTC") or {}
    kr = safe(kofia, {}, "금투협") if os.environ.get("DATA_GO_KR_KEY") else {}
    import data_credit
    credit = safe(data_credit.collect, {}, "BDC·CLO 크레딧") or {}
    return {"credit": credit, "etf": etf, "ici": ic, "cftc": cf, "kr": kr or {}, "signals": signals(etf, ic, cf, kr),
            "notes": "ETF 순유입 = 상장주식수 변화 × 종가 추정(설정·환매). MMF는 구조적 증가 추세라 13주 평균 대비 변화로 판단. "
                     "CFTC는 매주 화요일 기준·금요일 공표, '레버리지 펀드' = 헤지펀드·CTA 등."}
