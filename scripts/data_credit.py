"""BDC·CLO·사모신용 크레딧 (시황 탭 '크레딧' 칸).

1) BDC  : SEC BDC Data Sets (DERA, BDC 가 낸 XBRL 공시 원자료, 매월 갱신)
          - NUM: 주당 순자산(NetAssetValuePerShare)·순자산(AssetsNet) → BDC별 NAV 추이, 전체 BDC 순자산 합계
          - SOI: 투자 명세(Schedule of Investments) 공정가치 → 업종별·투자유형별 대출 비중
          받은 파일 이름은 state 에 기록해 새 파일만 내려받음 (첫 실행은 여러 번에 나눠 채움).
2) CLO  : 연준 Z.1 금융계정 (FRED) — 해외(케이맨) 발행 CLO 채권 잔액, CLO 보유 미국 기업대출 (분기, 2~3개월 지연)
3) 뉴스 : Google News RSS 헤드라인 (+ ANTHROPIC_API_KEY 가 있으면 한국어 요약) → 화면에 '확실하지 않은 사실' 표기
※ 스프레드(하이일드·BB·CCC·투자등급 OAS, SLOOS)는 config.FRED_SERIES 로 시장 지표 카드에 들어가고 화면이 같이 묶어 보여줌.
※ ETF 자금흐름(CLO·레버리지론·BDC ETF)은 data_flows.ETF_BUCKETS 의 'credit' 칸으로 계산."""
import hashlib
import io
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import pandas as pd

import config as C
from util import KST, log, now_kst, read_json, safe, session, write_json

STATE = os.path.join(C.STATE_DIR, "credit_bdc.json")
NEWS_CACHE = os.path.join(C.STATE_DIR, "credit_news.json")
BASE = "https://www.sec.gov/files/datastandardsinnovation/data/business-development-company-bdc-data-sets/"
MAX_NEW_FILES = int(os.environ.get("QD_BDC_MAX_FILES", 6))   # 한 번 실행에 새로 받을 최대 파일 수

# 상장 대형 BDC: (티커, 표시 이름, EDGAR 이름(정규화), CIK 힌트)
BDCS = [
    ("ARCC", "Ares Capital", "ARES CAPITAL", "1287750"),
    ("BXSL", "Blackstone Secured Lending", "BLACKSTONE SECURED LENDING", "1736035"),
    ("OBDC", "Blue Owl Capital", "BLUE OWL CAPITAL", "1655888"),
    ("FSK", "FS KKR Capital", "FS KKR CAPITAL", "1422183"),
    ("MAIN", "Main Street Capital", "MAIN STREET CAPITAL", "1396440"),
    ("GBDC", "Golub Capital BDC", "GOLUB CAPITAL BDC", "1476765"),
    ("HTGC", "Hercules Capital", "HERCULES CAPITAL", "1280784"),
    ("TSLX", "Sixth Street Specialty Lending", "SIXTH STREET SPECIALTY LENDING", "1508655"),
    ("OCSL", "Oaktree Specialty Lending", "OAKTREE SPECIALTY LENDING", "1414932"),
    ("PSEC", "Prospect Capital", "PROSPECT CAPITAL", "1287032"),
]
CLO_FRED = {
    "clo_liab": ("BOGZ1FL263163063Q", "CLO 채권 잔액 (해외·케이맨 발행분)"),
    "clo_loans": ("BOGZ1FL263069563Q", "CLO 보유 미국 기업대출"),
}
SPREAD_KEYS = ["HYOAS", "BBOAS", "CCCOAS", "IGOAS", "SLOOS"]   # config.FRED_SERIES 키 (화면이 macro 카드에서 읽음)
NEWS_Q = [("en", "private credit"), ("en", "business development company BDC"),
          ("en", "CLO collateralized loan obligation"), ("ko", "사모신용")]

# ---------------------------------------------------------------- 분류 (업종·투자유형)
IND_MAP = [
    ("소프트웨어·IT", r"software|technology|internet|it services|information|computer|semiconductor|electronic|data|cyber"),
    ("헬스케어", r"health|pharma|biotech|medical|life science|drug"),
    ("금융·보험", r"financ|insurance|bank|capital markets|asset management|specialty finance|investment fund|reit"),
    ("기업서비스", r"business serv|commercial|professional|consult|outsourc|staffing|support serv"),
    ("소비자 서비스", r"consumer serv|hotel|leisure|gaming|restaurant|education|personal|recreation"),
    ("유통·소비재", r"retail|consumer|food|beverage|household|apparel|textile|distribut|wholesale|durable|cosmetic"),
    ("산업재", r"space|industrial|manufactur|machinery|capital goods|aerospace|defense|building|construction|engineer|electrical equip"),
    ("미디어·통신", r"media|entertain|telecom|communication|broadcast|advertis|publish|wireless"),
    ("에너지·유틸리티", r"energy|oil|gas|power|utilit|renewable|electric"),
    ("소재·화학", r"chemical|material|packag|metal|mining|paper|forest|container|plastic"),
    ("운송·물류", r"transport|logistic|airline|trucking|shipping|automo|auto |road|rail|marine"),
    ("부동산", r"real estate|property"),
    ("정부·공공", r"government|public"),
]
TYPE_MAP = [
    ("2순위 담보", r"second lien|2nd lien|second-lien|secondlien"),
    ("1순위 담보", r"first lien|1st lien|one stop|senior secured|unitranche|first-lien|firstlien|senior debt|senior loan|revolv|delayed draw"),
    ("후순위·무담보", r"subordinat|unsecured|mezzanine|junior|senior note|bond"),
    ("구조화·JV", r"structured|clo|joint venture|\bjv\b|asset backed|abs|subordinated certificate|income note"),
    ("주식·지분", r"equity|preferred|common|warrant|stock|membership|unit|partnership interest|ownership"),
]


def _norm_name(s: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", str(s).upper())
    toks = [t for t in s.split() if t not in ("INC", "CORP", "CORPORATION", "FUND", "LLC", "CO", "THE", "LP", "LTD")]
    return " ".join(toks)


def _member(v) -> str:
    """XBRL 멤버 → 사람이 읽는 이름 ('us-gaap:SoftwareSectorMember' → 'Software')."""
    s = str(v or "").strip()
    if not s or s.lower() == "nan":
        return ""
    s = s.split(";")[0].split("=")[-1].split("#")[-1]          # 확장 열거형(URL#멤버)
    s = re.sub(r"\s*\[Member\]$", "", s)
    s = re.sub(r"\(.*?\)", "", s).split(":")[-1].strip()
    s = re.sub(r"(Sector)?Member$", "", s)
    if " " not in s:
        s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    return s.replace("And", "and").strip()


def _axis_member(seg, pat: str) -> str:
    """'AxisA=MemA;AxisB=MemB;' 에서 축 이름이 pat 에 맞는 멤버만."""
    for pair in str(seg or "").split(";"):
        if "=" in pair and re.search(pat, pair.split("=")[0], re.I):
            return _member(pair)
    return ""


def _classify(name: str, table) -> str:
    low = name.lower()
    for cat, pat in table:
        if re.search(pat, low):
            return cat
    return "기타"


# ---------------------------------------------------------------- SEC 파일 목록·다운로드
def _candidates() -> list[str]:
    """받을 수 있는 파일 이름 (최신 순): 올해·작년 월간 + 2024~2025 분기."""
    now = now_kst()
    out = []
    for y in range(now.year, 2025, -1):
        for m in range(12, 0, -1):
            if (y, m) <= (now.year, now.month):
                out.append(f"{y}_{m:02d}_bdc.zip")
    for y in (2025, 2024):
        for q in (4, 3, 2, 1):
            out.append(f"{y}q{q}_bdc.zip")
    return out


def _read_tsv(zf: zipfile.ZipFile, stem: str, usecols=None, chunks=False):
    name = next((n for n in zf.namelist() if n.lower().rsplit("/", 1)[-1].startswith(stem)), None)
    if not name:
        return None
    kw = dict(sep="\t", dtype=str, quoting=3, on_bad_lines="skip", encoding="utf-8", encoding_errors="replace")
    if usecols:
        kw["usecols"] = lambda c: c in usecols
    if chunks:
        return pd.read_csv(zf.open(name), chunksize=400_000, **kw)
    return pd.read_csv(zf.open(name), **kw)


def _soi_cols(cols) -> dict:
    """SOI 는 피벗 보고서라 열 이름이 태그/라벨 형식 → 키워드로 찾음."""
    def find(*must, avoid=()):
        for c in cols:
            k = re.sub(r"[^a-z]", "", c.lower())
            if all(m in k for m in must) and not any(a in k for a in avoid):
                return c
        return None
    pick = lambda names: [c for n in names for c in cols if c == n]
    return {"ind": find("industry"), "typ": find("investmenttype"), "id": find("identifier"),
            # 업종·유형은 회사마다 다른 열에 적음 → 앞에서부터 처음 채워진 값을 씀
            "ind_all": pick(["Industry Sector Axis", "Investment, Industry Sector [Extensible Enumeration]",
                             "InvestmentsClassificationByIndustry", "TypeOfIndustry", "Products and Services Axis"]),
            "typ_all": pick(["Investment Type Axis", "Investment, Type [Extensible Enumeration]", "Lien Category Axis",
                             "Financial Instrument Axis", "Asset Class Axis", "InvestmentSecondaryCategorization1",
                             "Investment, Identifier Axis"]),
            "fv": find("fairvalue", avoid=("percent", "level", "change", "gain")) or find("fair"),
            "adsh": find("adsh"), "cik": find("cik"), "ddate": find("ddate"), "filed": find("filed"),
            "url": find("url")}


def _process(zf: zipfile.ZipFile, st: dict) -> None:
    sub = _read_tsv(zf, "sub", usecols={"adsh", "cik", "name", "form", "period", "filed", "inlineurl"})
    if sub is None or not len(sub):
        log.info("BDC: sub 표 없음 (재무 공시 없는 달)")
        return
    sub["cik"] = sub["cik"].str.lstrip("0")
    names = st.setdefault("names", {})
    tick = st.setdefault("tick", {})
    want = {nm: t for t, _, nm, _ in BDCS}
    hint = {h: t for t, _, _, h in BDCS}
    for _, r in sub.iterrows():
        names[r["cik"]] = r["name"]
        t = want.get(_norm_name(r["name"])) or hint.get(r["cik"])
        if t:
            tick[t] = r["cik"]
    meta = {r["adsh"]: (r["cik"], r.get("filed") or "", r.get("inlineurl") or "") for _, r in sub.iterrows()}

    # ---- NUM: 주당 NAV·순자산 (차원 없는 값만)
    nav, na = st.setdefault("nav", {}), st.setdefault("na", {})
    filed_of = st.setdefault("_filed", {})          # (cik|ddate|tag) → filed (정정 공시는 나중 것 우선)
    it = _read_tsv(zf, "num", usecols={"adsh", "tag", "ddate", "uom", "segments", "value", "qtrs", "dimn"}, chunks=True)
    seg_rows = []
    for ch in it or []:
        # 업종·유형별 공정가치 합계 (주석의 집중도 표): 축 하나짜리 InvestmentOwnedAtFairValue — 회사 고유 축도 여기엔 남아 있음
        # 축 1개 = 집중도 표 합계, 축 여러 개 = 종목별 명세(회사 고유 업종 축 포함 — SEC 의 SOI 표에선 빠지는 부분)
        sg = ch[(ch["tag"] == "InvestmentOwnedAtFairValue") & (ch["dimn"].fillna("0") != "0")]
        if len(sg):
            seg_rows.append(sg[sg["segments"].fillna("").str.contains(r"industr|sector|investmenttype|lien", case=False, regex=True)]
                            [["adsh", "ddate", "segments", "dimn", "value"]])
        ch = ch[ch["tag"].isin(["NetAssetValuePerShare", "AssetsNet"]) & (ch["segments"].fillna("") == "")]
        if "qtrs" in ch:
            ch = ch[ch["qtrs"].fillna("0") == "0"]   # 시점 값만
        for _, r in ch.iterrows():
            m = meta.get(r["adsh"])
            v = pd.to_numeric(r["value"], errors="coerce")
            if not m or pd.isna(v) or not str(r["ddate"]).isdigit():
                continue
            cik, filed, _ = m
            d = f"{r['ddate'][:4]}-{r['ddate'][4:6]}-{r['ddate'][6:8]}"
            key = f"{cik}|{d}|{r['tag']}"
            if filed < filed_of.get(key, ""):
                continue
            filed_of[key] = filed
            (nav if r["tag"] == "NetAssetValuePerShare" else na).setdefault(cik, {})[d] = float(v)

    # ---- NUM 집중도 표 → 회사별 최신 업종·유형 합계
    numix = st.setdefault("numix", {})
    if seg_rows:
        sg = pd.concat(seg_rows)
        sg["_v"] = pd.to_numeric(sg["value"], errors="coerce")
        sg = sg[sg["_v"] > 0]
        for adsh, g in sg.groupby("adsh"):
            m = meta.get(adsh)
            if not m:
                continue
            cik, filed, url = m
            dd = g["ddate"].max()
            g = g[g["ddate"] == dd]
            d = f"{dd[:4]}-{dd[4:6]}-{dd[6:8]}"
            cur = numix.get(cik)
            if cur and (cur["period"], cur["filed"]) >= (d, filed):
                continue
            rec = {"period": d, "filed": filed}
            for nm, pat in (("ind", r"industr|sector"), ("type", r"investmenttype|lien")):
                mem = g["segments"].map(lambda x, pat=pat: _axis_member(x, pat))
                part = g[mem != ""].assign(_m=mem[mem != ""])
                if not len(part):
                    continue
                one = part[part["dimn"] == "1"]
                if len(one):                                  # 집중도 표 합계
                    by = one.groupby("_m")["_v"].max()
                    rec[nm + "_how"] = "주석 집중도 표"
                else:                                         # 종목별 명세 합산 (가장 촘촘한 단계 = 행이 가장 많은 축 개수)
                    part = part.drop_duplicates("segments")
                    lvl = part["dimn"].value_counts().idxmax()
                    by = part[part["dimn"] == lvl].groupby("_m")["_v"].sum()
                    rec[nm + "_how"] = "공시 원문 투자명세"
                rec[nm] = {k: float(v) for k, v in by.items() if k}
            if "ind" in rec or "type" in rec:
                numix[cik] = rec

    # ---- SOI: 업종·투자유형별 공정가치
    soi = _read_tsv(zf, "soi")
    if soi is None or not len(soi):
        return
    cc = _soi_cols(list(soi.columns))
    st["soi_cols"] = {k: v for k, v in cc.items() if v}
    st.pop("soi_dbg", None)
    if not cc["fv"] or not cc["adsh"]:
        log.warning("BDC SOI 열을 못 찾음: %s", list(soi.columns)[:30])
        return
    soi["_fv"] = pd.to_numeric(soi[cc["fv"]].str.replace(",", ""), errors="coerce")
    soi = soi[soi["_fv"].notna() & (soi["_fv"] > 0)]
    if cc["id"]:
        soi = soi[soi[cc["id"]].fillna("").str.strip() != ""]     # 소계·합계 줄 제외
    mix = st.setdefault("mix", {})
    targets = set(tick.values())
    for adsh, g in soi.groupby(cc["adsh"]):
        m = meta.get(adsh)
        if not m:
            continue
        cik, filed, url = m
        d = str(g[cc["ddate"]].iloc[0]) if cc["ddate"] else ""
        d = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d.isdigit() else d
        cur = mix.get(cik)
        if cur and (cur["period"], cur["filed"]) >= (d, filed):
            continue
        tot = float(g["_fv"].sum())
        def first(cols, ok=lambda x: True):
            k = pd.Series("", index=g.index)
            for c in cols:
                v = g[c].map(_member)
                k = k.where(k != "", v.where(v.map(ok), ""))
            return k
        ind_raw = g.groupby(first(cc["ind_all"]))["_fv"].sum()
        # 유형: 현금 줄 등 유형과 무관한 값은 건너뜀 (분류표에 걸리는 값만)
        typ_raw = g.groupby(first(cc["typ_all"], lambda x: bool(x) and _classify(x, TYPE_MAP) != "기타"))["_fv"].sum()
        ind_cat, typ_cat = {}, {}
        for k, v in ind_raw.items():
            c = _classify(k, IND_MAP) if k else "미분류"
            ind_cat[c] = ind_cat.get(c, 0) + float(v)
        for k, v in typ_raw.items():
            c = _classify(k, TYPE_MAP) if k else "미분류"
            typ_cat[c] = typ_cat.get(c, 0) + float(v)
        ti = sum(v for k, v in ind_cat.items() if k != "미분류")
        tt = sum(v for k, v in typ_cat.items() if k != "미분류")
        rec = {"period": d, "filed": filed, "total": tot, "n": int(len(g)),
               "ind_cov": round(ti / tot, 3), "type_cov": round(tt / tot, 3),   # 표준 태그로 분류된 비중 (나머지는 공시 원문 확인)
               "ind": {k: round(v / ti, 4) for k, v in ind_cat.items() if k != "미분류"} if ti else {},
               "type": {k: round(v / tt, 4) for k, v in typ_cat.items() if k != "미분류"} if tt else {}}
        if cik in targets:
            raw = ind_raw[ind_raw.index != ""].sort_values(ascending=False)
            rec["raw"] = [[k, round(float(v) / tot, 4)] for k, v in raw.head(15).items()]
            rec["url"] = url
        mix[cik] = rec


def _bdc(st: dict) -> dict:
    done = set(st.get("done", []))
    s = session(C.SEC_USER_AGENT)
    new = 0
    for fn in _candidates():
        if fn in done or new >= MAX_NEW_FILES:
            continue
        r = s.get(BASE + fn, timeout=180)
        if r.status_code == 404:
            continue
        if r.status_code != 200 or not r.content.startswith(b"PK"):
            log.warning("BDC %s: HTTP %s", fn, r.status_code)
            continue
        try:
            _process(zipfile.ZipFile(io.BytesIO(r.content)), st)
            done.add(fn)
            new += 1
            log.info("BDC 자료 처리: %s (%.1fMB)", fn, len(r.content) / 1e6)
        except Exception as e:  # noqa: BLE001
            log.warning("BDC %s 처리 실패: %s", fn, e)
    st["done"] = sorted(done)
    st["pending"] = [f for f in _candidates() if f not in done]
    return st


def _prices(tickers: list[str]) -> dict:
    import yfinance as yf
    out = {}
    df = yf.download(tickers, period="5d", interval="1d", auto_adjust=False, group_by="ticker", progress=False, threads=True)
    for t in tickers:
        try:
            out[t] = float(df[t]["Close"].dropna().iloc[-1])
        except Exception:  # noqa: BLE001
            pass
    return out


# 집중도 표에 섞여 있는 합계·현금·구분 줄 (업종·유형이 아님)
NOT_CAT = re.compile(r"\btotal\b|cash|^investment portfolio$|investments? in securities|restricted securities|investments after|"
                     r"interest rate|fixed interest|floating interest|non ?accrual|^debt securities$|^investments?$", re.I)


def _cats(raw: dict, table) -> dict:
    out = {}
    for k, v in raw.items():
        c = _classify(k, table)
        out[c] = out.get(c, 0) + v
    t = sum(out.values())
    return {k: round(v / t, 4) for k, v in out.items()} if t else {}


def _merge_mix(soi: dict | None, nm: dict | None) -> dict:
    """SOI(종목별 명세)에서 업종·유형을 못 읽은 회사는 주석의 집중도 표(NUM) 값으로 채움."""
    m = dict(soi or {})
    if not nm:
        return m
    for key, table in (("ind", IND_MAP), ("type", TYPE_MAP)):
        raw = {k: v for k, v in (nm.get(key) or {}).items() if not NOT_CAT.search(k)}
        if not raw or nm["period"] < (m.get("period") or "")[:7]:
            continue
        how = nm.get(key + "_how", "주석 집중도 표")
        cov = 1.0 if how == "주석 집중도 표" or not m.get("total") else round(min(1.0, sum(raw.values()) / m["total"]), 3)
        if key == "type":   # 유형은 분류표에 안 걸린 줄(사업부 구분 등)만큼 덜 믿음
            cov = round(cov * sum(v for k, v in raw.items() if _classify(k, table) != "기타") / sum(raw.values()), 3)
        old = m.get(key + "_cov") if m.get(key) else 0
        if (old or 0) < 0.5 and cov > (old or 0) + 0.05:   # 종목별 명세가 절반 넘게 분류됐으면 그대로, 아니면 더 많이 분류된 쪽
            m[key] = _cats(raw, table)
            m[key + "_cov"] = None if how == "주석 집중도 표" else cov
            m[key + "_src"] = f"{how} ({nm['period']})"
            if key == "ind":
                t = sum(raw.values())
                m["raw"] = [[k, round(v / t, 4)] for k, v in sorted(raw.items(), key=lambda x: -x[1])[:15]]
    m.setdefault("period", nm["period"])
    return m


def _bdc_view(st: dict) -> dict:
    nav, na, mix, tick = st.get("nav", {}), st.get("na", {}), st.get("mix", {}), st.get("tick", {})
    px = safe(lambda: _prices([t for t, *_ in BDCS]), {}, "BDC 주가") or {}
    rows = []
    for t, label, _, _ in BDCS:
        cik = tick.get(t)
        ser = sorted((nav.get(cik) or {}).items())[-12:] if cik else []
        if not ser:
            rows.append({"ticker": t, "name": label, "ok": False})
            continue
        last = ser[-1][1]
        prev = ser[-2][1] if len(ser) > 1 else None
        yago = next((v for d, v in reversed(ser) if d <= str(int(ser[-1][0][:4]) - 1) + ser[-1][0][4:]), None)
        mx = _merge_mix(mix.get(cik), st.get("numix", {}).get(cik))
        rows.append({"ticker": t, "name": label, "ok": True, "cik": cik, "nav": last, "asof": ser[-1][0],
                     "qoq": last / prev - 1 if prev else None, "yoy": last / yago - 1 if yago else None,
                     "price": px.get(t), "p_nav": px.get(t) / last if px.get(t) and last else None,
                     "net_assets": (na.get(cik) or {}).get(ser[-1][0]), "series": ser,
                     "mix": {k: mx.get(k) for k in ("period", "filed", "total", "n", "ind", "type", "ind_cov", "type_cov", "ind_src", "type_src", "raw", "url")} if mx else None})
    # 전체 BDC 합계: 회사별 최신 SOI 를 공정가치로 가중 합산, 순자산은 분기말 합계
    agg_i, agg_t, tot, n, per = {}, {}, 0.0, 0, []
    latest = max((m["period"] for m in mix.values()), default="")
    cut = (pd.Timestamp(latest) - pd.Timedelta(days=200)).strftime("%Y-%m-%d") if latest else ""
    for cik0, m0 in mix.items():
        m = _merge_mix(m0, st.get("numix", {}).get(cik0))
        if m["period"] < cut:
            continue
        n += 1
        tot += m["total"]
        per.append(m["period"])
        for k, v in m["ind"].items():
            agg_i[k] = agg_i.get(k, 0) + v * m["total"] * (m.get("ind_cov") if m.get("ind_cov") is not None else 1)
        for k, v in m["type"].items():
            agg_t[k] = agg_t.get(k, 0) + v * m["total"] * (m.get("type_cov") if m.get("type_cov") is not None else 1)
    tot_na = {}
    for ser in na.values():
        for d, v in ser.items():
            if d[5:7] in ("03", "06", "09", "12"):
                tot_na[d] = tot_na.get(d, 0) + v
    tot_na = sorted(tot_na.items())[-12:]
    allv = {"n": n, "total": tot, "period_min": min(per) if per else None, "period_max": max(per) if per else None,
            "ind": {k: round(v / sum(agg_i.values()), 4) for k, v in agg_i.items()} if agg_i else {},
            "type": {k: round(v / sum(agg_t.values()), 4) for k, v in agg_t.items()} if agg_t else {},
            "ind_cov": round(sum(agg_i.values()) / tot, 3) if tot else None, "type_cov": round(sum(agg_t.values()) / tot, 3) if tot else None,
            "net_assets": tot_na[:-1] if len(tot_na) > 1 else tot_na}   # 마지막 분기는 공시 덜 모였을 수 있어 제외
    return {"rows": rows, "all": allv, "files": len(st.get("done", [])), "pending": len(st.get("pending", [])),
            "source": "SEC BDC Data Sets (DERA, XBRL 공시 원자료)"}


# ---------------------------------------------------------------- CLO (Z.1)
def _clo() -> dict:
    from data_macro import _fred
    start = (now_kst() - timedelta(days=365 * 6)).strftime("%Y-%m-%d")
    out = {}
    for k, (sid, nm) in CLO_FRED.items():
        s = safe(lambda sid=sid: _fred(sid, start), None, f"FRED {sid}")
        if s is None or not len(s):
            continue
        s = s.dropna()
        last = float(s.iloc[-1])
        out[k] = {"name": nm, "id": sid, "asof": s.index[-1].strftime("%Y-%m-%d"), "last": last,
                  "qoq": last / float(s.iloc[-2]) - 1 if len(s) > 1 else None,
                  "yoy": last / float(s.iloc[-5]) - 1 if len(s) > 4 else None,
                  "series": [[i.strftime("%Y-%m-%d"), round(float(v) / 1000, 1)] for i, v in s.items()]}   # $mn → $bn
    out["source"] = "연준 Z.1 금융계정 (FRED, 분기)"
    return out


# ---------------------------------------------------------------- 뉴스
def _news() -> dict:
    s = session()
    since = now_kst() - timedelta(days=3)
    items, seen = [], set()
    for lang, q in NEWS_Q:
        loc = "hl=en-US&gl=US&ceid=US:en" if lang == "en" else "hl=ko&gl=KR&ceid=KR:ko"
        try:
            root = ET.fromstring(s.get(f"https://news.google.com/rss/search?q={quote(q + ' when:3d')}&{loc}", timeout=20).content)
        except Exception as e:  # noqa: BLE001
            log.warning("크레딧 뉴스 %s: %s", q, e)
            continue
        for it in list(root.iter("item"))[:15]:
            title, src = it.findtext("title") or "", it.findtext("source") or ""
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3]
            k = re.sub(r"\W", "", title.lower())[:60]
            if not title or k in seen:
                continue
            try:
                pub = parsedate_to_datetime(it.findtext("pubDate")).astimezone(KST)
            except Exception:  # noqa: BLE001
                pub = now_kst()
            if pub < since:
                continue
            seen.add(k)
            items.append({"title": title, "link": it.findtext("link"), "source": src, "lang": lang,
                          "time": pub.strftime("%m/%d %H:%M"), "_t": pub.timestamp()})
    items.sort(key=lambda x: -x["_t"])
    items = items[:24]
    for x in items:
        x.pop("_t", None)
    return {"items": items, "summary": _summarize(items), "asof": now_kst().strftime("%Y-%m-%d %H:%M")}


def _summarize(items: list[dict]) -> list[str] | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key or not items:
        return None
    heads = "\n".join(f"- [{x['source']}] {x['title']}" for x in items[:20])
    h = hashlib.sha256(heads.encode()).hexdigest()[:20]
    cache = read_json(NEWS_CACHE, {}) or {}
    if cache.get("h") == h:
        return cache.get("summary")
    try:
        resp = session().post("https://api.anthropic.com/v1/messages", timeout=60, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": os.environ.get("QD_LLM_MODEL") or "claude-haiku-5-5", "max_tokens": 600, "thinking": {"type": "disabled"},
                  "system": "너는 크레딧 시장 담당 애널리스트다. 아래 뉴스 헤드라인만 근거로 사모신용·BDC·CLO 시장 동향을 한국어 3~5개 항목으로 요약하라. "
                            "헤드라인에 없는 숫자나 사실을 지어내지 말고, 숫자를 쓸 때는 어느 매체 보도인지 괄호로 밝혀라. "
                            'JSON 만 출력: {"points":["...","..."]}',
                  "messages": [{"role": "user", "content": heads}]}).json()
        txt = "".join(b.get("text", "") for b in resp.get("content", []))
        pts = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))["points"]
        pts = [str(p) for p in pts][:5]
        write_json(NEWS_CACHE, {"h": h, "summary": pts})
        return pts
    except Exception as e:  # noqa: BLE001
        log.warning("크레딧 뉴스 요약 실패: %s", e)
        return cache.get("summary")


SOI_VER = 5   # 업종·유형 분류 로직이 바뀌면 올려서 받은 파일을 다시 처리


def collect() -> dict:
    st = read_json(STATE, {}) or {}
    if st.get("ver") != SOI_VER:
        st.update({"ver": SOI_VER, "done": [], "mix": {}, "numix": {}})
    st = safe(lambda: _bdc(st), st, "SEC BDC 자료") or st
    write_json(STATE, st)
    return {"bdc": safe(lambda: _bdc_view(st), {}, "BDC 요약") or {},
            "clo": safe(_clo, {}, "CLO Z.1") or {},
            "news": safe(_news, {}, "크레딧 뉴스") or {},
            "spread_keys": SPREAD_KEYS}
