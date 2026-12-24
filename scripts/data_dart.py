"""국내 재무: 금융감독원 DART 오픈API (환경변수 DART_API_KEY, opendart.fss.or.kr 무료 발급).
종목당 2~4회 호출:
  1) 최신 사업보고서(11011) → 당기·전기·전전기 3개 연도 (손익·현금흐름은 연간, 재무상태는 기말)
  2) 올해 최신 분기/반기 보고서(11014→11012→11013) → TTM = 직전 연간 + 올해 누적 − 전년 동기 누적
지배주주 순이익·지배지분 자본 기준으로 ROE/BPS 계산, 주식수 = 지배순이익 ÷ 기본주당이익으로 추정.
연결(CFS) 우선, 없으면 별도(OFS). 실패하면 data_fin 이 네이버로 폴백."""
import io
import os
import time
import zipfile
import xml.etree.ElementTree as ET

import config as C
from util import log, now_kst, read_json, write_json
from util import session as _base_session

API = "https://opendart.fss.or.kr/api"
CORP_CACHE = os.path.join(C.STATE_DIR, "dart_corp.json")
KEY = lambda: os.environ.get("DART_API_KEY")

# ── 연결 차단기: DART 서버가 응답하지 않으면(접속 타임아웃) 호출마다 최대 2분씩 기다리며 실행이 1시간 넘게 늘어짐.
#    연속 5번 접속 실패하면 이번 실행에서는 DART 를 건너뛰고 저장된 자료(캐시)를 그대로 씀. ──
_DOWN = {"fails": 0, "down": False, "warned": False}
DART_FAIL_LIMIT = 5


class _DartSession:
    def __init__(self):
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry
        self._s = _base_session()
        retry = Retry(total=2, connect=1, backoff_factor=0.8, status_forcelist=[429, 500, 502, 503, 504])
        self._s.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
        self._exc = (requests.exceptions.ConnectTimeout, requests.exceptions.ConnectionError)

    def get(self, url, timeout=30, **kw):
        if _DOWN["down"]:
            raise RuntimeError("DART 연결 차단 중(이번 실행 건너뜀)")
        try:
            r = self._s.get(url, timeout=(8, timeout), **kw)
        except self._exc:
            _DOWN["fails"] += 1
            if _DOWN["fails"] >= DART_FAIL_LIMIT and not _DOWN["down"]:
                _DOWN["down"] = True
                log.warning("DART 서버 접속 %d회 연속 실패 → 이번 실행은 DART 건너뛰고 저장된 자료 사용", _DOWN["fails"])
            raise
        _DOWN["fails"] = 0
        return r


def session():
    return _DartSession()


def dart_down() -> bool:
    return _DOWN["down"]

# (키, account_id 후보, account_nm 후보, 재무제표 구분)
ACCOUNTS = [
    ("revenue", ["ifrs-full_Revenue", "ifrs_Revenue", "ifrs-full_InsuranceRevenue", "ifrs-full_RevenueFromInterest",
                 "ifrs-full_InterestRevenueCalculatedUsingEffectiveInterestMethod"],
     ["매출액", "수익(매출액)", "영업수익", "매출", "순영업수익", "보험수익", "이자수익", "순이자이익"], ("IS", "CIS")),  # 뒤쪽은 은행·보험·증권 대체
    ("gross", ["ifrs-full_GrossProfit", "ifrs_GrossProfit"], ["매출총이익"], ("IS", "CIS")),
    ("op", ["dart_OperatingIncomeLoss"], ["영업이익", "영업이익(손실)"], ("IS", "CIS")),
    ("ni", ["ifrs-full_ProfitLoss", "ifrs_ProfitLoss"], ["당기순이익", "당기순이익(손실)", "분기순이익", "반기순이익"], ("IS", "CIS")),
    ("ni_parent", ["ifrs-full_ProfitLossAttributableToOwnersOfParent"], ["지배기업의 소유주에게 귀속되는 당기순이익", "지배기업 소유주지분"], ("IS", "CIS")),
    ("eps", ["ifrs-full_BasicEarningsLossPerShare", "ifrs_BasicEarningsLossPerShare"], ["기본주당이익", "기본주당이익(손실)", "기본주당순이익", "기본주당순이익(손실)", "기본및희석주당이익",
      "기본및희석주당이익(손실)", "기본및희석주당순이익", "기본및희석주당순이익(손실)", "보통주기본주당이익", "보통주기본주당이익(손실)",
      "보통주기본주당순이익", "보통주식기본주당이익"], ("IS", "CIS")),
    ("equity", ["ifrs-full_Equity", "ifrs_Equity"], ["자본총계"], ("BS",)),
    ("equity_parent", ["ifrs-full_EquityAttributableToOwnersOfParent"], ["지배기업 소유주지분", "지배기업의 소유주에게 귀속되는 자본"], ("BS",)),
    ("liab", ["ifrs-full_Liabilities", "ifrs_Liabilities"], ["부채총계"], ("BS",)),
    ("ca", ["ifrs-full_CurrentAssets", "ifrs_CurrentAssets"], ["유동자산"], ("BS",)),
    ("cl", ["ifrs-full_CurrentLiabilities", "ifrs_CurrentLiabilities"], ["유동부채"], ("BS",)),
    ("ocf", ["ifrs-full_CashFlowsFromUsedInOperatingActivities"], ["영업활동현금흐름", "영업활동으로 인한 현금흐름"], ("CF",)),
    ("capex", ["ifrs-full_PurchaseOfPropertyPlantAndEquipment"], ["유형자산의 취득"], ("CF",)),
]
FLOW = {"revenue", "gross", "op", "ni", "ni_parent", "eps", "ocf", "capex"}


def _amt(x):
    if x in (None, "", "-"):
        return None
    try:
        return float(str(x).replace(",", ""))
    except ValueError:
        return None


def corp_map() -> dict:
    """종목코드 → DART 고유번호(8자리). 30일 캐시."""
    cache = read_json(CORP_CACHE, {}) or {}
    if cache.get("_date", "") >= (now_kst().strftime("%Y-%m") + "-00") and len(cache) > 1000:
        return cache
    r = session().get(f"{API}/corpCode.xml", params={"crtfc_key": KEY()}, timeout=60)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    root = ET.fromstring(z.read(z.namelist()[0]))
    m = {"_date": now_kst().strftime("%Y-%m-%d")}
    for el in root.iter("list"):
        sc = (el.findtext("stock_code") or "").strip()
        if sc:
            m[sc] = el.findtext("corp_code").strip()
    write_json(CORP_CACHE, m)
    log.info("DART 고유번호 %d개", len(m) - 1)
    return m


def _report(corp: str, year: int, code: str) -> list | None:
    s = session()
    for fs in ("CFS", "OFS"):
        j = s.get(f"{API}/fnlttSinglAcntAll.json", timeout=30, params={
            "crtfc_key": KEY(), "corp_code": corp, "bsns_year": str(year), "reprt_code": code, "fs_div": fs}).json()
        time.sleep(0.12)
        if j.get("status") == "000" and j.get("list"):
            return j["list"]
        if j.get("status") == "020":
            raise RuntimeError("DART 일일 호출 한도 초과")
    return None


def _pick(rows: list, key: str):
    _, ids, names, sjs = next(a for a in ACCOUNTS if a[0] == key)
    cand = [r for r in rows if r.get("sj_div") in sjs]
    for i in ids:
        for r in cand:
            if r.get("account_id") == i:
                return r
    for n in names:
        for r in cand:
            if r.get("account_nm", "").replace(" ", "") == n.replace(" ", ""):
                return r
    if key == "eps":  # 회사마다 다른 표기: '…기본…주당…이익' 이면서 우선주·희석 전용이 아닌 첫 행
        for r in cand:
            nm = r.get("account_nm", "").replace(" ", "")
            if "주당" in nm and "이익" in nm and "우선주" not in nm and ("기본" in nm or "희석" not in nm):
                return r
    return None


def _shares(corp: str, year: int, code: str) -> float | None:
    """EPS 계정을 끝내 못 찾을 때: 주식의 총수 현황 API 의 보통주 유통주식수."""
    try:
        j = session().get(f"{API}/stockTotqySttus.json", timeout=30, params={
            "crtfc_key": KEY(), "corp_code": corp, "bsns_year": str(year), "reprt_code": code}).json()
        for r in j.get("list") or []:
            if "보통" in (r.get("se") or "") or (r.get("se") or "") in ("합계",):
                v = _amt(r.get("distb_stock_co")) or _amt(r.get("istc_totqy"))
                if v:
                    return v
    except Exception:
        return None
    return None


def _cols(rows: list, cols: list[str]) -> list[dict]:
    """여러 열(당기/전기/전전기 …)을 기간별 dict 로."""
    out = [{} for _ in cols]
    for key, *_ in ACCOUNTS:
        r = _pick(rows, key)
        if r is None:
            continue
        for i, c in enumerate(cols):
            out[i][key] = _amt(r.get(c))
    return out


def _derive(d: dict, label: str) -> dict:
    div = lambda a, b: a / b if a is not None and b not in (None, 0) else None
    ni_p = d.get("ni_parent") if d.get("ni_parent") is not None else d.get("ni")
    eq_p = d.get("equity_parent") if d.get("equity_parent") is not None else d.get("equity")
    shares = div(ni_p, d.get("eps")) if d.get("eps") else None
    if shares is not None and shares <= 0:
        shares = None
    fcf = (d["ocf"] - abs(d["capex"])) if d.get("ocf") is not None and d.get("capex") is not None else None
    rev = d.get("revenue")
    return {"period": label, "revenue": rev, "gross_margin": div(d.get("gross"), rev), "op_margin": div(d.get("op"), rev),
            "net_margin": div(d.get("ni"), rev), "roe": div(ni_p, eq_p), "de": div(d.get("liab"), d.get("equity")),
            "current_ratio": div(d.get("ca"), d.get("cl")), "eps": d.get("eps"), "bvps": div(eq_p, shares),
            "fcfps": div(fcf, shares), "dps": None, "rev_growth": None, "source": "DART",
            "_ni": ni_p, "_eq": eq_p, "_fcf": fcf}


def _has(d: dict) -> bool:
    """기간 채택 조건: 매출(또는 금융사 영업수익)이나 순이익 중 하나라도 있으면 사용 — 금융주 전원 기권 방지."""
    return d.get("revenue") is not None or d.get("ni") is not None or d.get("ni_parent") is not None


def history(stock_code: str, cmap: dict) -> list[dict] | None:
    corp = cmap.get(stock_code)
    if not corp:
        return None
    y = now_kst().year
    annual, fy = None, None
    for yr in (y - 1, y - 2):
        annual = _report(corp, yr, "11011")
        if annual:
            fy = yr
            break
    if not annual:
        return None
    a = _cols(annual, ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"])
    periods = [_derive(a[i], f"{fy - i}.12") for i in range(3) if _has(a[i])]

    # 최신 분기 TTM
    for code, mm in (("11014", "09"), ("11012", "06"), ("11013", "03")):
        if fy + 1 > y:
            break
        q = _report(corp, fy + 1, code)
        if not q:
            continue
        cur_add = _cols(q, ["thstrm_add_amount"])[0]
        cur_amt = _cols(q, ["thstrm_amount"])[0]
        prev_add = _cols(q, ["frmtrm_add_amount"])[0]
        prev_amt = _cols(q, ["frmtrm_amount"])[0]
        ttm = {}
        for k, *_ in ACCOUNTS:
            if k in FLOW:
                # 손익: 누적(add) 값, 1분기 보고서는 누적 칸이 비어 당기 값 사용. 현금흐름은 thstrm 자체가 누적
                ytd = cur_add.get(k) if cur_add.get(k) is not None else cur_amt.get(k)
                pytd = prev_add.get(k) if prev_add.get(k) is not None else prev_amt.get(k)
                base = a[0].get(k)
                ttm[k] = base + ytd - pytd if None not in (base, ytd, pytd) else None
            else:
                ttm[k] = cur_amt.get(k)  # 재무상태: 분기말 잔액
        if _has(ttm):
            periods.insert(0, _derive(ttm, f"TTM {fy + 1}.{mm}"))
        break
    if len(periods) < 4:  # TTM 이 없으면(연초) 한 해 더 과거 사업보고서로 4개 기간 확보
        old = _report(corp, fy - 3, "11011")
        if old:
            d = _cols(old, ["thstrm_amount"])[0]
            if _has(d):
                periods.append(_derive(d, f"{fy - 3}.12"))
    if any(p.get("eps") is None for p in periods):
        sh = _shares(corp, fy, "11011")
        if sh:
            for p in periods:
                if p.get("eps") is None and p.get("_ni") is not None:
                    p["eps"] = p["_ni"] / sh
                    p["eps_est"] = True
                    if p.get("bvps") is None and p.get("_eq") is not None:
                        p["bvps"] = p["_eq"] / sh
                    if p.get("fcfps") is None and p.get("_fcf") is not None:
                        p["fcfps"] = p["_fcf"] / sh
    for p in periods:
        for k in ("_ni", "_eq", "_fcf"):
            p.pop(k, None)
        p["end"] = p["period"].replace("TTM ", "").replace(".", "-")[:7]
    for i in range(len(periods) - 1):
        a0, b0 = periods[i]["revenue"], periods[i + 1]["revenue"]
        m = _months_between(periods[i + 1]["end"], periods[i]["end"])
        periods[i]["rev_growth"] = ((a0 / b0) ** (12 / m) - 1) if a0 and b0 and a0 > 0 and b0 > 0 and m >= 3 else None
    return periods or None


def _months_between(a: str, b: str) -> int:
    try:
        return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])
    except Exception:
        return 12


def next_earnings(codes: list[str], cmap: dict) -> dict:
    """국내 실적 발표 예상일 추정: 최근 '영업(잠정)실적' 공정공시 접수일 + 91일 단위 (30일 캐시).
    잠정실적을 공시하지 않는 회사는 추정하지 않음."""
    from datetime import datetime, timedelta
    path = os.path.join(C.STATE_DIR, "kr_earnings.json")
    cache = read_json(path, {}) or {}
    today = now_kst().date()
    s = session()
    todo = [c for c in codes if c in cmap and (c not in cache or cache[c].get("ts", "") < (today - timedelta(days=30)).isoformat())][:80]
    for c in todo:
        try:
            j = s.get(f"{API}/list.json", timeout=20, params={
                "crtfc_key": KEY(), "corp_code": cmap[c], "bgn_de": (today - timedelta(days=400)).strftime("%Y%m%d"),
                "end_de": today.strftime("%Y%m%d"), "pblntf_ty": "I", "page_count": 100}).json()
            dates = sorted(x["rcept_dt"] for x in j.get("list", []) if "잠정" in x.get("report_nm", "") and "실적" in x.get("report_nm", ""))
            cache[c] = {"ts": today.isoformat(), "last": dates[-1] if dates else None}
        except Exception as e:  # noqa
            log.warning("DART 실적일 %s: %s", c, e)
        time.sleep(0.12)
    write_json(path, cache)
    out = {}
    for c in codes:
        last = (cache.get(c) or {}).get("last")
        if not last:
            continue
        d = datetime.strptime(last, "%Y%m%d").date()
        while d < today - timedelta(days=1):
            d += timedelta(days=91)
        out[c] = d.isoformat()
    return out


def last_year_results(codes: list[str], cmap: dict, days: int = 45) -> dict:
    """1년 전 같은 시기의 분기 잠정실적 공시일 + 364일(같은 요일) → {종목: [예상일]}. 월별 판매실적 공시와 섞이지 않게 연결기준만."""
    from datetime import datetime, timedelta
    today, s, out = now_kst().date(), session(), {}
    lo, hi = today - timedelta(days=364), today - timedelta(days=364 - days)
    for c in codes:
        if c not in cmap:
            continue
        try:
            j = s.get(f"{API}/list.json", timeout=20, params={"crtfc_key": KEY(), "corp_code": cmap[c], "bgn_de": lo.strftime("%Y%m%d"),
                                                               "end_de": hi.strftime("%Y%m%d"), "pblntf_ty": "I", "page_count": 100}).json()
            ds = {x["rcept_dt"] for x in j.get("list", []) if "연결재무제표기준영업(잠정)실적" in x.get("report_nm", "").replace(" ", "") and "정정" not in x.get("report_nm", "")}
            out[c] = [(datetime.strptime(d, "%Y%m%d").date() + timedelta(days=364)).isoformat() for d in sorted(ds)]
        except Exception as e:  # noqa
            log.warning("DART 작년 실적일 %s: %s", c, str(e)[:120])
        time.sleep(0.12)
    return out


QKEYS = ("revenue", "op", "ni", "ni_parent", "eps")


def quarters_from_hist(h: dict, n: int = 8) -> list[dict]:
    """DART 과거공시 캐시(state/dart_hist) → 분기별 실적 (최신순).
    누적(YTD) 값으로 계산: 1Q=1분기보고서, 2Q=반기누적−1Q, 3Q=3분기누적−반기누적, 4Q=사업보고서−3분기누적."""
    reps = (h or {}).get("reports", {})
    years = sorted({int(k[:4]) for k in reps})
    out = []
    for yr in years:
        cum = {}
        for qi, rc in ((1, "11013"), (2, "11012"), (3, "11014"), (4, "11011")):
            r = reps.get(f"{yr}_{rc}")
            if not r or r == "none":
                continue
            cols = r["cols"]
            cur = cols.get("thstrm_amount", {}) or {}
            add = cols.get("thstrm_add_amount", {}) or {}
            c = {}
            for k in QKEYS:
                if rc == "11011" or qi == 1:
                    c[k] = add.get(k) if (qi == 1 and add.get(k) is not None) else cur.get(k)
                elif add.get(k) is not None:
                    c[k] = add[k]
                elif cum.get(qi - 1, {}).get(k) is not None and cur.get(k) is not None:
                    c[k] = cum[qi - 1][k] + cur[k]      # 누적 칸이 없으면 직전 누적 + 이번 분기
                else:
                    c[k] = None
            cum[qi] = c
        for qi in (1, 2, 3, 4):
            if qi not in cum:
                continue
            prev = cum.get(qi - 1) if qi > 1 else {}
            if qi > 1 and prev is None:
                continue
            q = {}
            for k in QKEYS:
                a = cum[qi].get(k)
                b = (prev or {}).get(k) if qi > 1 else 0.0
                q[k] = (a - b) if a is not None and b is not None else None
            ni = q["ni_parent"] if q.get("ni_parent") is not None else q.get("ni")
            out.append({"q": f"{yr}Q{qi}", "revenue": q["revenue"], "op": q["op"], "ni": ni, "eps": q["eps"],
                        "op_margin": (q["op"] / q["revenue"]) if q["op"] is not None and q["revenue"] else None})
    out.sort(key=lambda x: x["q"], reverse=True)
    by = {x["q"]: x for x in out}
    for x in out:  # 전년 동기 대비
        p = by.get(f"{int(x['q'][:4]) - 1}{x['q'][4:]}")
        for k in ("revenue", "op", "eps"):
            a, b = x.get(k), (p or {}).get(k)
            x[f"{k}_yoy"] = (a / b - 1) if a is not None and b and b > 0 else None
    return out[:n]


# ---------------- 정책 저PBR 스크리닝용: 자기주식·최대주주 지분·배당 (종목당 3회, 30일 캐시) ----------------
POLICY_CACHE = os.path.join(C.STATE_DIR, "dart_policy.json")
POLICY_MAX_AGE = 30
POLICY_PER_RUN = 180
DIAG = {}
POLICY_VER = 4          # 4: 차입금·현금·유휴자산을 계정 ID·이름 포함으로 찾도록 수정(3 이하는 차입금 0 오류) → 다시 받음
CASH_NM = ("현금및현금성자산", "단기금융상품", "단기금융자산", "단기투자자산", "단기예금")
IDLE_NM = ("투자부동산", "관계기업투자", "관계기업및공동기업투자", "공동기업및관계기업투자", "관계기업투자주식", "지분법적용투자주식",
           "관계기업및조인트벤처투자", "장기투자증권", "매도가능금융자산", "장기매도가능증권", "장기금융상품",
           "기타포괄손익-공정가치측정금융자산", "기타포괄손익공정가치측정금융자산", "기타포괄손익-공정가치금융자산")
DEBT_NM = ("단기차입금", "유동성장기차입금", "유동성장기부채", "유동성사채", "장기차입금", "사채", "차입금", "유동성차입금")


def _bs_kind(r: dict) -> str | None:
    """재무상태표 한 행을 현금성 / 차입금 / 유휴자산 / 무관 으로 분류 (계정 ID 우선, 없으면 계정명 포함 여부).
    회사마다 계정명이 달라('차입금', '단기차입금', '유동성장기부채', '사채' …) 정확히 같은 이름만 찾으면 대부분 놓침."""
    aid = (r.get("account_id") or "")
    nm = (r.get("account_nm") or "").replace(" ", "")
    if any(x in nm for x in ("할인발행차금", "상환할증금", "이자", "충당", "보증금", "미지급", "리스")):
        return None
    if aid in ("ifrs-full_CashAndCashEquivalents", "ifrs-full_ShortTermDepositsNotClassifiedAsCashEquivalents") or \
            nm in ("현금및현금성자산",) or any(x in nm for x in ("단기금융상품", "단기금융자산", "단기투자자산", "단기예금", "단기예치금")):
        return "cash"
    if ("Borrowings" in aid or "BondsIssued" in aid or "Debentures" in aid) or \
            (("차입금" in nm or nm.endswith("사채") or "유동성장기부채" in nm) and "대여" not in nm):
        return "debt"
    if aid in ("ifrs-full_InvestmentProperty", "ifrs-full_InvestmentsInAssociates", "ifrs-full_InvestmentsInJointVentures",
               "ifrs-full_InvestmentsInAssociatesAndJointVentures", "ifrs-full_InvestmentsAccountedForUsingEquityMethod") or \
            any(x in nm for x in ("투자부동산", "관계기업", "공동기업", "지분법", "장기투자증권", "매도가능", "장기금융상품")) or \
            ("기타포괄손익" in nm and "공정가치" in nm and "금융자산" in nm):
        return "idle"
    return None


def _bs_cash_debt(corp: str, tries: list[tuple[int, str]]) -> dict:
    """최신 분기/반기/사업보고서 재무상태표에서 현금성자산·이자부 차입금(차입금·사채)·유휴자산(투자부동산·관계기업·투자증권).
    합계 행(예: '차입금' 총계)과 세부 행이 같이 있으면 이중 계산을 막으려고 '총계 성격 행'(이름이 정확히 '차입금')은 세부가 없을 때만 씀."""
    for y, rc in tries:
        try:
            rows = _report(corp, y, rc)
        except RuntimeError:
            raise
        except Exception:  # noqa: BLE001
            rows = None
        if not rows:
            continue
        bs = [r for r in rows if r.get("sj_div") == "BS"]
        tot = {"cash": 0.0, "debt": 0.0, "idle": 0.0}
        seen, debt_total = set(), None
        for r in bs:
            k = _bs_kind(r)
            v = _amt(r.get("thstrm_amount"))
            if not k or v is None:
                continue
            key = (r.get("account_id"), (r.get("account_nm") or "").replace(" ", ""), v)
            if key in seen:
                continue
            seen.add(key)
            if k == "debt" and (r.get("account_nm") or "").replace(" ", "") in ("차입금", "차입금및사채", "차입부채"):
                debt_total = (debt_total or 0) + v
                continue
            tot[k] += v
        if not tot["debt"] and debt_total:
            tot["debt"] = debt_total
        if tot["cash"] or tot["debt"]:
            return {**tot, "bs_period": f"{y}-{rc}"}
    return {}


def _dart_list(path: str, corp: str, tries: list[tuple[int, str]]) -> list:
    """여러 (연도, 보고서) 조합을 차례로 시도해 처음으로 자료가 있는 list 를 돌려줌."""
    for y, rc in tries:
        try:
            j = session().get(f"{API}/{path}", timeout=30, params={
                "crtfc_key": KEY(), "corp_code": corp, "bsns_year": str(y), "reprt_code": rc}).json()
        except Exception:  # noqa: BLE001
            continue
        if j.get("status") == "000" and j.get("list"):
            return j["list"]
        time.sleep(0.05)
    return []


def _pct(x):
    v = _amt(str(x).replace("%", "")) if x not in (None, "") else None
    return v


def _policy_one(corp: str) -> dict:
    y = now_kst().year
    recent = [(y, "11014"), (y, "11012"), (y, "11013"), (y - 1, "11011")]   # 3분기 → 반기 → 1분기 → 직전 사업보고서
    out = {}
    # 1) 주식의 총수: 발행주식·자기주식 (보통주)
    for y, rc in recent:      # 보고서마다 확인 — 처음 자료가 있는 보고서에서 '보통주'(없으면 '합계') 행
        rows = _dart_list("stockTotqySttus.json", corp, [(y, rc)])
        pick = [r for r in rows if "보통" in (r.get("se") or "")] or [r for r in rows if "합계" in (r.get("se") or "")]
        for r in pick:
            iss = _amt(r.get("istc_totqy"))
            if not iss:
                a, b = _amt(r.get("now_to_isu_stock_totqy")), _amt(r.get("now_to_dcrs_stock_totqy"))
                iss = (a - (b or 0)) if a else None
            tre = _amt(r.get("tesstk_co"))
            if iss:
                out["issued"], out["treasury"] = iss, tre or 0.0
                out["treasury_pct"] = round((tre or 0.0) / iss * 100, 2)
                break
        if out.get("issued"):
            break
        if rows and not DIAG.get("stock"):
            DIAG["stock"] = True
            log.warning("DART 주식총수 응답 형식 확인 필요: se=%s, 필드=%s", [r.get("se") for r in rows][:4], sorted(rows[0].keys())[:20])
    # 2) 최대주주 및 특수관계인 지분 (보통주 '계' 행, 없으면 합산)
    rows = [r for r in _dart_list("hyslrSttus.json", corp, recent) if "보통" in (r.get("stock_knd") or "보통")]
    tot = [r for r in rows if (r.get("nm") or "").strip() in ("계", "합계")]
    vals = [_pct(r.get("trmend_posesn_stock_qota_rt")) for r in (tot or rows)]
    vals = [v for v in vals if v is not None]
    if vals:
        out["major_pct"] = round(vals[0] if tot else sum(vals), 2)
    # 3) 배당에 관한 사항 (직전 사업보고서): 주당배당금·배당성향·시가배당률
    out.update(_bs_cash_debt(corp, recent))
    for r in _dart_list("alotMatter.json", corp, [(y - 1, "11011"), (y - 2, "11011")]):
        se, knd = (r.get("se") or "").replace(" ", ""), r.get("stock_knd") or ""
        if knd and "보통" not in knd and "주당" in se:
            continue
        if "주당현금배당금" in se:
            out["dps"], out["dps_prev"] = _amt(r.get("thstrm")), _amt(r.get("frmtrm"))
        elif "현금배당성향" in se:
            out["payout"] = _pct(r.get("thstrm"))
        elif "현금배당수익률" in se:
            out["div_yield_dart"] = _pct(r.get("thstrm"))
    return out


def policy_info(codes: list[str], cmap: dict) -> dict:
    """자사주 비율·최대주주 지분·배당 (정책 저PBR 점수용). 30일 지난 것부터 실행당 최대 200종목 갱신."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime
    cache = read_json(POLICY_CACHE, {}) or {}
    now = now_kst()

    def age(c):
        try:
            if cache[c].get("v") != POLICY_VER:
                return 900
            return (now.replace(tzinfo=None) - datetime.fromisoformat(cache[c]["ts"]).replace(tzinfo=None)).days
        except Exception:  # noqa: BLE001
            return 999
    stale = sorted([c for c in codes if c in cmap and age(c) >= POLICY_MAX_AGE], key=age, reverse=True)[:POLICY_PER_RUN]

    def job(c):
        time.sleep(0.1)
        if _DOWN["down"]:
            return c, None
        try:
            d = _policy_one(cmap[c])
            return c, (None if _DOWN["down"] else d)   # 도중에 끊겼으면 반쪽 자료를 30일 캐시에 남기지 않음
        except Exception as e:  # noqa: BLE001
            log.warning("DART 정책지표 %s 실패: %s", c, str(e)[:100])
            return c, None
    got = 0
    with ThreadPoolExecutor(3) as ex:
        for c, d in ex.map(job, stale):
            if d:
                cache[c] = {"ts": now.isoformat(timespec="minutes"), "v": POLICY_VER, **d}
                got += 1
    write_json(POLICY_CACHE, cache)
    log.info("DART 자사주·최대주주·배당: 갱신 %d / 대상 %d / 보유 %d", got, len(stale), len(cache))
    out = {}
    for c, v in cache.items():
        if c not in set(codes):
            continue
        if v.get("v") != POLICY_VER:     # 예전 방식(차입금 0 오류)의 현금·차입금·유휴자산은 쓰지 않음 — 다시 받기 전까지 '자료 없음'
            v = {k: x for k, x in v.items() if k not in ("cash", "debt", "idle")}
        out[c] = v
    return out


# ---------------- 업종(표준산업분류 KSIC) — KRX·네이버 업종을 못 받을 때의 대체 업종 ----------------
INDUTY_CACHE = os.path.join(C.STATE_DIR, "dart_induty.json")
KSIC2 = {"01": "농림어업", "02": "농림어업", "03": "농림어업", "05": "광업", "06": "광업", "07": "광업", "08": "광업",
         "10": "음식료", "11": "음식료", "12": "담배", "13": "섬유·의류", "14": "섬유·의류", "15": "섬유·의류", "16": "목재·종이",
         "17": "목재·종이", "18": "인쇄", "19": "정유", "20": "화학", "21": "제약·바이오", "22": "고무·플라스틱", "23": "비금속광물",
         "24": "철강·금속", "25": "금속가공", "26": "전자·IT하드웨어", "27": "의료·정밀기기", "28": "전기장비", "29": "기계",
         "30": "자동차", "31": "조선·운송장비", "32": "가구", "33": "기타제조", "35": "전기·가스", "36": "수도·환경", "37": "수도·환경",
         "38": "수도·환경", "39": "수도·환경", "41": "건설", "42": "건설", "45": "유통", "46": "유통", "47": "유통", "49": "운송",
         "50": "운송", "51": "운송", "52": "운송", "55": "호텔·레저", "56": "음식점", "58": "소프트웨어·출판", "59": "미디어·콘텐츠",
         "60": "미디어·콘텐츠", "61": "통신", "62": "IT서비스", "63": "인터넷·플랫폼", "64": "금융", "65": "보험", "66": "증권·금융서비스",
         "68": "부동산", "70": "R&D·전문서비스", "71": "R&D·전문서비스", "72": "R&D·전문서비스", "73": "R&D·전문서비스",
         "74": "사업서비스", "75": "사업서비스", "85": "교육", "86": "헬스케어서비스", "90": "엔터·레저", "91": "엔터·레저"}
KSIC3 = {"261": "반도체", "262": "전자부품", "263": "IT하드웨어", "264": "통신장비", "265": "가전·영상기기", "271": "의료기기",
         "282": "2차전지", "301": "자동차", "303": "자동차부품", "311": "조선", "313": "항공·방산", "201": "화학", "202": "화학",
         "204": "화학", "211": "제약·바이오", "212": "제약·바이오", "213": "제약·바이오", "581": "게임·소프트웨어", "582": "게임·소프트웨어",
         "641": "은행", "649": "금융", "651": "보험", "652": "보험", "661": "증권", "662": "보험"}


def ksic_sector(code: str | None) -> str:
    c = str(code or "")
    return KSIC3.get(c[:3]) or KSIC2.get(c[:2]) or ""


def induty_map(codes: list[str], cmap: dict) -> dict:
    """종목코드 → KSIC 업종코드 (DART 기업개황, 한 번 받으면 계속 캐시)."""
    from concurrent.futures import ThreadPoolExecutor
    cache = read_json(INDUTY_CACHE, {}) or {}
    todo = [c for c in codes if c in cmap and c not in cache]

    def job(c):
        if _DOWN["down"]:
            return c, None
        time.sleep(0.05)
        try:
            j = session().get(f"{API}/company.json", timeout=20, params={"crtfc_key": KEY(), "corp_code": cmap[c]}).json()
            return c, j.get("induty_code") if j.get("status") == "000" else None
        except Exception:  # noqa: BLE001
            return c, None
    with ThreadPoolExecutor(4) as ex:
        for c, ind in ex.map(job, todo):
            if ind:
                cache[c] = ind
    if todo:
        write_json(INDUTY_CACHE, cache)
        log.info("DART 업종코드: 새로 %d / 보유 %d", len([c for c in todo if c in cache]), len(cache))
    return {c: cache[c] for c in codes if c in cache}


# ---------------- 기업개황 (수급 업종 → 종목 상세 화면용) ----------------
COMPANY_CACHE = os.path.join(C.STATE_DIR, "dart_company.json")
COMPANY_TTL_DAYS = 90      # 대표·주소·홈페이지는 자주 안 바뀜 → 90일마다 다시 받음
COMPANY_MAX_NEW = 400      # 한 번 실행에 새로 받는 최대 건수 (일일 호출 한도 보호)


def company_info(codes: list[str], cmap: dict) -> dict:
    """종목코드 → DART 기업개황 요약 {대표, 설립일, 결산월, 주소, 홈페이지, 영문명, 법인구분, KSIC}. 캐시 후 90일마다 갱신."""
    from concurrent.futures import ThreadPoolExecutor
    cache = read_json(COMPANY_CACHE, {}) or {}
    today = now_kst().strftime("%Y-%m-%d")

    def stale(c):
        t = (cache.get(c) or {}).get("t")
        if not t:
            return True
        try:
            return (now_kst().date() - __import__("datetime").date.fromisoformat(t)).days >= COMPANY_TTL_DAYS
        except ValueError:
            return True
    todo = [c for c in codes if c in cmap and stale(c)][:COMPANY_MAX_NEW]

    def job(c):
        if _DOWN["down"]:
            return c, None
        time.sleep(0.05)
        try:
            j = session().get(f"{API}/company.json", timeout=20, params={"crtfc_key": KEY(), "corp_code": cmap[c]}).json()
        except Exception:  # noqa: BLE001
            return c, None
        if j.get("status") != "000":
            return c, None
        est = str(j.get("est_dt") or "")
        hm = str(j.get("hm_url") or "").strip()
        if hm and not hm.startswith("http"):
            hm = "http://" + hm
        return c, {"ceo": (j.get("ceo_nm") or "").strip(), "est": f"{est[:4]}-{est[4:6]}-{est[6:8]}" if len(est) == 8 else "",
                   "acc_mt": (j.get("acc_mt") or "").strip(), "adres": (j.get("adres") or "").strip(), "hm": hm,
                   "eng": (j.get("corp_name_eng") or "").strip(), "cls": {"Y": "유가증권", "K": "코스닥", "N": "코넥스"}.get(j.get("corp_cls"), ""),
                   "induty": j.get("induty_code") or "", "corp": cmap[c], "t": today}
    got = 0
    with ThreadPoolExecutor(4) as ex:
        for c, v in ex.map(job, todo):
            if v:
                cache[c] = v
                got += 1
    if todo:
        write_json(COMPANY_CACHE, cache)
        log.info("DART 기업개황: 새로 %d / 보유 %d", got, len(cache))
    out = {}
    for c in codes:
        v = cache.get(c)
        if v:
            out[c] = {k: x for k, x in v.items() if k != "t"}
            out[c]["ksic"] = ksic_sector(v.get("induty"))
    return out
