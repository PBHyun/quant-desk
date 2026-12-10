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
from util import log, now_kst, read_json, session, write_json

API = "https://opendart.fss.or.kr/api"
CORP_CACHE = os.path.join(C.STATE_DIR, "dart_corp.json")
KEY = lambda: os.environ.get("DART_API_KEY")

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
POLICY_VER = 3          # 2: 현금성자산·차입금(순현금), 3: 유휴자산(투자부동산·관계기업·투자증권) → 예전 캐시는 다시 받음
CASH_NM = ("현금및현금성자산", "단기금융상품", "단기금융자산", "단기투자자산", "단기예금")
IDLE_NM = ("투자부동산", "관계기업투자", "관계기업및공동기업투자", "공동기업및관계기업투자", "관계기업투자주식", "지분법적용투자주식",
           "관계기업및조인트벤처투자", "장기투자증권", "매도가능금융자산", "장기매도가능증권", "장기금융상품",
           "기타포괄손익-공정가치측정금융자산", "기타포괄손익공정가치측정금융자산", "기타포괄손익-공정가치금융자산")
DEBT_NM = ("단기차입금", "유동성장기차입금", "유동성장기부채", "유동성사채", "장기차입금", "사채", "차입금", "유동성차입금")


def _bs_cash_debt(corp: str, tries: list[tuple[int, str]]) -> dict:
    """최신 분기/반기/사업보고서 재무상태표에서 현금성자산(현금+단기금융상품)과 이자부 차입금(차입금+사채).
    계정명은 회사마다 달라 이름으로 찾음 (확실하지 않은 계정은 빠질 수 있음, 리스부채 제외)."""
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
        cash = debt = idle = 0.0
        seen = set()
        for r in bs:
            nm = (r.get("account_nm") or "").replace(" ", "")
            v = _amt(r.get("thstrm_amount"))
            if v is None or nm in seen:
                continue
            if nm in CASH_NM:
                cash += v
                seen.add(nm)
            elif nm in DEBT_NM:
                debt += v
                seen.add(nm)
            elif nm in IDLE_NM:
                idle += v
                seen.add(nm)
        if cash or debt:
            return {"cash": cash, "debt": debt, "idle": idle, "bs_period": f"{y}-{rc}"}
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
    for r in _dart_list("stockTotqySttus.json", corp, recent):
        if "보통" in (r.get("se") or ""):
            iss, tre = _amt(r.get("istc_totqy")), _amt(r.get("tesstk_co"))
            if iss:
                out["issued"], out["treasury"] = iss, tre or 0.0
                out["treasury_pct"] = round((tre or 0.0) / iss * 100, 2)
            break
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
        try:
            return c, _policy_one(cmap[c])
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
    return {c: v for c, v in cache.items() if c in set(codes)}
