"""Quant Desk 빌드: 수집 → 지표 → 전략 점수 → docs/data/*.json 생성.
실행: python scripts/build.py   (오프라인 테스트: QD_OFFLINE=1 python scripts/build.py)"""
import datetime
import logging
import os
import re
import shutil
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
from indicators import enrich, ret, volume_profile_poc  # noqa: E402
from strategies import committee, flow, gurus, regime, trend, value  # noqa: E402
from strategies.portfolio import sector_cap  # noqa: E402
import tracker  # noqa: E402
from util import log, now_kst, read_json, safe, write_json  # noqa: E402


class _Collect(logging.Handler):
    """경고를 종류별로 묶어 보관: 같은 실패가 수백 번 반복돼도 다른 경고(13F·NDX 등)가 잘리지 않게."""
    def __init__(self):
        super().__init__(logging.WARNING)
        self.groups = {}

    def emit(self, r):
        import re
        from util import scrub
        m = scrub(r.getMessage())
        head = m.split(":", 1)[0]
        key = re.sub(r"\b[0-9A-Z]{6}\b|\b\d+\b", "#", head)
        g = self.groups.setdefault(key, {"n": 0, "sample": m[:400]})
        g["n"] += 1

    @property
    def msgs(self):
        return [(f"[×{g['n']}] " if g["n"] > 1 else "") + g["sample"] for g in self.groups.values()][:150]


WARN = _Collect()
logging.getLogger("qd").addHandler(WARN)


def _f(x):
    try:
        x = float(x)
        return x if np.isfinite(x) else None
    except Exception:
        return None


def us_fund_norm(info: dict, px: float | None = None) -> dict:
    """Yahoo info 는 하루~이틀에 한 번 갱신되므로, 가격이 들어가는 지표(PER·PBR·시총·배당수익률·Fwd PER)는
    이번 실행의 최신 종가로 다시 계산 (EPS·BPS·주식수·주당배당금은 info 값 사용)."""
    g = lambda k: _f(info.get(k)) if info else None
    roe, de, dy = g("returnOnEquity"), g("debtToEquity"), g("dividendYield")
    eps, feps, bps, sh, dps = g("trailingEps"), g("forwardEps"), g("bookValue"), g("sharesOutstanding"), g("dividendRate")
    px = _f(px)
    live = lambda num, den: num / den if num and den and den > 0 else None
    per = live(px, eps) if px else None
    fpe = live(px, feps) if px else None
    pbr = live(px, bps) if px else None
    mcap = px * sh if px and sh else None
    dyl = dps / px if px and dps else None
    return {"per": per or g("trailingPE") or fpe or g("forwardPE"), "pbr": pbr or g("priceToBook"),
            "roe": roe * 100 if roe is not None else None,
            "de": de / 100 if de is not None else None, "fcf": g("freeCashflow"), "mcap": mcap or g("marketCap"),
            "eps_growth": g("earningsGrowth"), "q_eps_growth": g("earningsQuarterlyGrowth"), "rev_growth": g("revenueGrowth"),
            "op_margin": g("operatingMargins"), "inst": g("heldPercentInstitutions"),
            "div": dyl if dyl is not None else (dy / 100 if dy and dy > 0.2 else dy), "target": g("targetMeanPrice"),
            "fwd_pe": fpe or g("forwardPE"),
            "ev_ebitda": g("enterpriseToEbitda"), "rec": g("recommendationMean")}


FLOW_PICK = 25          # 순매수·순매도 강도 상·하위 몇 종목을 '관심'으로 표시할지
FLOW_MIN_INT = 0.05     # 5일 순매수(도)대금이 20일 평균 하루 거래대금의 5% 미만이면 관심 표시 안 함


def flow_rank(rows: list[dict], earn: dict) -> list[dict]:
    """수급현황: 5일 순매수 강도 백분위(buy)와 '순매수 관심 / 순매도 관심 / 중립' 표시, 설명 태그."""
    if not rows:
        return rows
    s = pd.Series([r["int5"] if r.get("int5") is not None else np.nan for r in rows])
    pr = s.rank(pct=True) * 100
    order = s.sort_values()
    lo = set(order.index[:FLOW_PICK]) & set(s.index[s <= -FLOW_MIN_INT])
    hi = set(order.index[::-1][:FLOW_PICK]) & set(s.index[s >= FLOW_MIN_INT])
    for i, r in enumerate(rows):
        r["buy"] = round(float(pr.iloc[i]), 1) if pr.iloc[i] == pr.iloc[i] else 0.0
        r["sell"] = round(100 - r["buy"], 1)
        r["signal"] = "순매수 관심" if i in hi else "순매도 관심" if i in lo else "중립"
        t = []
        if r["both_run"] >= 2: t.append(f"외인·기관 {r['both_run']}일 동반 순매수")
        if r["both_run"] <= -2: t.append(f"외인·기관 {-r['both_run']}일 동반 순매도")
        if abs(r["f_run"]) >= 5: t.append(f"외인 {abs(r['f_run'])}일 연속 {'순매수' if r['f_run'] > 0 else '순매도'}")
        if abs(r["i_run"]) >= 5: t.append(f"기관 {abs(r['i_run'])}일 연속 {'순매수' if r['i_run'] > 0 else '순매도'}")
        if r.get("fr_chg20") is not None and abs(r["fr_chg20"]) >= 0.5: t.append(f"외인보유율 20일 {r['fr_chg20']:+.1f}%p")
        if r["tv20"] < C.MIN_TRADING_VALUE["KR"]: t.append("거래대금 적음")
        e = earn.get(("KR", r["code"]))
        if e:
            r["earnings"] = e
        r["tags"] = t
    return sorted(rows, key=lambda r: -(r.get("int5") or 0))


HOLDCO_NAMES = {"SK", "LG", "CJ", "LS", "GS", "두산", "한화", "HD현대", "효성", "코오롱", "롯데지주", "한진칼", "DL", "HL홀딩스",
                "삼성물산", "아모레퍼시픽홀딩스", "한국앤컴퍼니", "SK디스커버리", "OCI홀딩스", "포스코홀딩스", "POSCO홀딩스", "세아홀딩스",
                "풀무원", "동원산업", "하림지주", "大成홀딩스", "BGF", "F&F홀딩스", "HDC", "KISCO홀딩스", "한솔홀딩스", "SK스퀘어"}
FIN_SECTORS = ("은행", "증권", "보험", "기타금융", "카드", "금융")
FIN_NAME_WORDS = ("금융", "은행", "증권", "보험", "화재", "해상", "손해", "생명", "캐피탈", "카드", "리츠", "저축")
FIN_NAMES = {"코리안리", "삼성카드", "기업은행", "카카오뱅크", "카카오페이", "메리츠금융지주"}


def kr_is_fin(name: str, sector: str = "", induty: str | None = None, gics: str = "") -> bool:
    """국내 금융업 판정: 업종명 → KSIC(64 금융·65 보험·66 금융서비스) → 거래소 GICS → 회사명 키워드.
    (업종 자료가 없을 때 이름 끝 '금융'만 보면 DB손해보험·삼성증권·코리안리 같은 보험·증권사가 비금융으로 섞였음)"""
    if any(k in (sector or "") for k in FIN_SECTORS):
        return True
    if induty and str(induty)[:2] in ("64", "65", "66"):
        return True
    if gics == "금융":
        return True
    return name in FIN_NAMES or any(w in (name or "") for w in FIN_NAME_WORDS)


def _lists() -> dict:
    """거래소 명단(config/*.csv, 사용자가 KRX 밸류업 포털에서 받은 파일): 저PBR 공표, 밸류업 고배당, 밸류업 우수기업."""
    import csv
    def rd(name):
        try:
            with open(os.path.join(C.ROOT, "config", name), encoding="utf-8") as f:
                return list(csv.DictReader(f))
        except Exception:  # noqa: BLE001
            return []
    norm = lambda n: re.sub(r"\s|\(주\)|㈜", "", str(n or ""))
    return {"lowpbr": {r["code"].zfill(6): r for r in rd("krx_lowpbr.csv")},
            "hdiv": {norm(r["name"]): r for r in rd("valueup_hdiv.csv")},
            "best": {r["code"].zfill(6): r for r in rd("valueup_best.csv")}, "norm": norm}


def _sector_pbr_pct(ctxs: list[dict], secval: dict | None = None) -> dict:
    """업종 안에서 PBR 백분위 (0=가장 쌈). KRX 전 종목 업종 분류가 있으면 그 기준, 없으면 분석 유니버스(4종목 미만 업종은 시장 기준)."""
    mp = (secval or {}).get("map") or {}
    if len(mp) > 500:
        by = {}
        for v in mp.values():
            if v and v[0] and v[2]:
                by.setdefault(v[0], []).append(v[2])
        out = {}
        for c in ctxs:
            pbr, sec = c["fund"].get("pbr"), c.get("sector") or ""
            arr = by.get(sec) or []
            if pbr and pbr > 0 and len(arr) >= 4:
                out[c["code"]] = sum(1 for x in arr if x <= pbr) / len(arr)
        if out:
            return out
    df = pd.DataFrame([{"code": c["code"], "sec": c.get("sector") or "", "pbr": c["fund"].get("pbr")} for c in ctxs])
    df = df[df["pbr"].notna() & (df["pbr"] > 0)]
    if df.empty:
        return {}
    allp = df["pbr"].rank(pct=True)
    cnt = df.groupby("sec")["pbr"].transform("count")
    secp = df.groupby("sec")["pbr"].rank(pct=True)
    out = secp.where(cnt >= 4, allp)
    return dict(zip(df["code"], out))


def lowpbr_screen(ctxs: list[dict], pol: dict, flows: dict, base, earn: dict, fin: dict | None = None,
                  secval: dict | None = None) -> list[dict]:
    """정책 저PBR (국내) — 금융/비금융을 따로 점수화 (0~100, 백테스트 전 가설 점수).
    비금융: 저평가 20(PBR 깊이 10 + 업종 내 PBR 순위 10) · 순현금·유휴자산 20((순현금 + 유휴자산×0.7)/시총) · 실적 25(ROE 10 + 매출성장 5 + 영업이익률 5 + FCF 5)
            · 자사주 20 · 주주환원 10(배당수익률 + 밸류업 고배당 명단 + 배당 증가) · 정책 명단 5(거래소 저PBR 공표 + 밸류업 우수)
    금융:   저평가 25(PBR 깊이 15 + 업종 내 10) · ROE 25 · 자사주 15 · 주주환원 25(배당수익률 15 + 배당성향 5 + 고배당 명단 5) · 정책 명단 10
    최대주주 지분·지주사 여부는 점수에 넣지 않고 참고로만 표시 (한국은 소액주주 권리 행사가 드물어 지배구조 이벤트를 점수로 기대하기 어렵다는 판단)."""
    L, fin = _lists(), fin or {}
    spct = _sector_pbr_pct(ctxs, secval or {})
    rows = []
    for c in ctxs:
        f, df, code = c["fund"], c["df"], c["code"]
        pbr, roe, per = f.get("pbr"), f.get("roe"), f.get("per")
        krx_lp = L["lowpbr"].get(code)
        if not pbr or pbr <= 0 or (pbr >= 1.0 and not (krx_lp and pbr < 1.3)):
            continue
        tv20 = float((df["close"] * df["volume"]).tail(20).mean())
        if tv20 < C.MIN_TRADING_VALUE["KR"] / 3:     # 거래대금 10억 미만 제외
            continue
        p = pol.get(code) or {}
        p0 = ((fin.get(("KR", code)) or [{}]) or [{}])[0]
        name, sec = c["name"], c.get("sector") or ""
        is_fin = kr_is_fin(name, sec, p.get("induty"), (krx_lp or {}).get("gics", ""))
        holdco = name in HOLDCO_NAMES or "홀딩스" in name or ("지주" in name and not is_fin)
        mcap = f.get("mcap") or (c["price"] * p["issued"] if p.get("issued") else None)
        tre, maj, pay = p.get("treasury_pct"), p.get("major_pct"), p.get("payout")
        dps = p.get("dps")
        dy = dps / c["price"] if dps and c["price"] else (p.get("div_yield_dart") / 100 if p.get("div_yield_dart") else None)
        netcash = (p["cash"] - p["debt"]) if p.get("cash") is not None and p.get("debt") is not None else None
        nc_ratio = netcash / mcap if netcash is not None and mcap else None
        idle = p.get("idle")
        # 순현금 + 유휴자산(투자부동산·관계기업·투자증권 장부가의 70%, 30% 할인) ÷ 시총 — 장부가 기준 추정치
        nav_ratio = (netcash + 0.7 * idle) / mcap if netcash is not None and idle is not None and mcap else nc_ratio
        hd = L["hdiv"].get(L["norm"](name))
        best = L["best"].get(code)
        rg, om, fcf = p0.get("rev_growth"), p0.get("op_margin"), p0.get("fcfps")
        sp = spct.get(code)
        above120 = bool(df["close"].iloc[-1] > df["close"].tail(120).mean()) if len(df) >= 120 else None
        fl = flows.get(code) or {}
        b, t = {}, []
        depth = min(1.0, max(0.0, (1 - min(pbr, 1.0)) / 0.7))
        rel = (1 - sp) if sp is not None else 0.5
        tre_pts = lambda hi: 0 if tre is None else hi if tre >= 15 else hi * 0.8 if tre >= 10 else hi * 0.5 if tre >= 5 else hi * 0.25 if tre >= 2 else 0
        if is_fin:
            b["PBR 깊이"] = round(depth * 15, 1)
            b["업종 내 저평가"] = round(rel * 10, 1)
            b["ROE"] = 0 if roe is None else 25 if roe >= 12 else 20 if roe >= 10 else 14 if roe >= 8 else 8 if roe >= 6 else 0
            b["자사주"] = round(tre_pts(15), 1)
            sh = (15 if (dy or 0) >= 0.06 else 11 if (dy or 0) >= 0.04 else 7 if (dy or 0) >= 0.03 else 0) + \
                 (5 if (pay or 0) >= 35 else 3 if (pay or 0) >= 25 else 0) + (5 if hd else 0)
            b["주주환원"] = min(25, sh)
            b["정책 명단"] = (5 if krx_lp else 0) + (5 if best else 0)
        else:
            b["PBR 깊이"] = round(depth * 10, 1)
            b["업종 내 저평가"] = round(rel * 10, 1)
            b["순현금·유휴자산"] = 0 if nav_ratio is None else 20 if nav_ratio >= 0.5 else 15 if nav_ratio >= 0.3 else 10 if nav_ratio >= 0.1 else 5 if nav_ratio >= 0 else 0
            perf = 0
            perf += 0 if roe is None else 10 if roe >= 12 else 7 if roe >= 8 else 4 if roe >= 5 else -10 if roe < 0 else 0
            perf += 0 if rg is None else 5 if rg >= 0.10 else 3 if rg >= 0 else 0
            perf += 0 if om is None else 5 if om >= 0.10 else 3 if om >= 0.05 else -5 if om < 0 else 0
            perf += 5 if fcf and fcf > 0 else 0
            b["실적"] = perf
            b["자사주"] = round(tre_pts(20), 1)
            sh = (5 if (dy or 0) >= 0.04 else 3 if (dy or 0) >= 0.02 else 0) + (3 if hd else 0) + \
                 (2 if hd and _f(hd.get("div_growth")) and _f(hd.get("div_growth")) > 0 else 0)
            b["주주환원"] = min(10, sh)
            b["정책 명단"] = (3 if krx_lp else 0) + (2 if best else 0)
        score = max(0.0, min(100.0, sum(b.values())))
        if roe is not None and roe >= 8 and pbr < 0.8: t.append(f"ROE {roe:.1f}%·PBR {pbr:.2f}")
        if nc_ratio is not None and nc_ratio >= 0.3: t.append(f"순현금 시총의 {nc_ratio * 100:.0f}%")
        if nav_ratio is not None and nc_ratio is not None and nav_ratio - nc_ratio >= 0.2:
            t.append(f"유휴자산 포함 시총의 {nav_ratio * 100:.0f}%")
        if tre is not None and tre >= 5: t.append(f"자사주 {tre:.1f}%")
        if rg is not None and rg >= 0.10: t.append(f"매출 +{rg * 100:.0f}%")
        if krx_lp: t.append("거래소 저PBR 공표")
        if hd: t.append("밸류업 고배당")
        if best: t.append(f"밸류업 우수({best.get('award', '')})")
        if holdco: t.append("지주사")
        if roe is not None and roe < 0: t.append("적자")
        rows.append({**base(c), "group": "금융" if is_fin else "비금융", "score": round(score, 1), "pbr": round(pbr, 3),
                     "sec_pbr_pct": round(sp * 100, 0) if sp is not None else None, "roe": roe, "per": per,
                     "nc_ratio": nc_ratio, "nav_ratio": nav_ratio, "rev_growth": rg, "op_margin": om, "fcf_pos": bool(fcf and fcf > 0),
                     "treasury_pct": tre, "major_pct": maj, "payout": pay if pay is not None else _f((hd or {}).get("payout")),
                     "div_yield": dy, "holdco": holdco, "fin": is_fin, "above120": above120, "int20": fl.get("int20"),
                     "krx_lowpbr": bool(krx_lp), "valueup_hdiv": bool(hd), "valueup_best": (best or {}).get("award"),
                     "tv20": tv20, "breakdown": b, "tags": t, "earnings": earn.get(("KR", code)),
                     "has_policy": any(k in p for k in ("treasury_pct", "major_pct", "payout", "cash")),
                     "has_cash": p.get("cash") is not None, "induty": p.get("induty")})
    rows.sort(key=lambda r: -r["score"])
    return [r for r in rows if r["group"] == "비금융"][:150] + [r for r in rows if r["group"] == "금융"][:60]


def attach_sector_val(ctxs: list[dict], kr_secval: dict):
    """업종 평균(중앙값) PER·PBR 대비 배수와 '업종 보정 계수'를 fund 에 붙임.
    국내: KRX 전 종목(업종 분류·PER·PBR) 기준 / 미국 또는 KRX 실패 시: 분석 유니버스 안 같은 업종(4종목 이상) 기준.
    보정 계수 pe_k = 시장 중앙 PER ÷ 업종 중앙 PER (0.5~2.0) → 위원회의 'PER ≤15' 같은 절대 기준에 업종 차이를 반영."""
    for mk in ("KR", "US"):
        sub = [c for c in ctxs if c["market"] == mk]
        if not sub:
            continue
        if mk == "KR" and kr_secval.get("sectors"):
            stats, mkt, src = kr_secval["sectors"], kr_secval.get("market") or {}, "KRX 전 종목"
        else:
            df = pd.DataFrame([{"sec": c.get("sector") or "", "per": c["fund"].get("per"), "pbr": c["fund"].get("pbr")} for c in sub])
            df["per"] = df["per"].where((df["per"] > 0) & (df["per"] < 200))
            df["pbr"] = df["pbr"].where(df["pbr"] > 0)
            stats = {sec: {"per": g["per"].median(), "pbr": g["pbr"].median(), "n": int(g["per"].notna().sum())}
                     for sec, g in df.groupby("sec") if sec and g["per"].notna().sum() >= 4}
            mkt, src = {"per": df["per"].median(), "pbr": df["pbr"].median()}, "분석 유니버스"
        mp, mb = _f(mkt.get("per")), _f(mkt.get("pbr"))
        for c in sub:
            f, st = c["fund"], stats.get(c.get("sector") or "") or {}
            sp, sb = _f(st.get("per")), _f(st.get("pbr"))
            per, pbr = f.get("per"), f.get("pbr")
            f["sec_per"], f["sec_pbr"], f["mkt_per"], f["mkt_pbr"], f["sec_src"] = sp, sb, mp, mb, src if st else "시장"
            f["per_rel"] = per / (sp or mp) if per and per > 0 and (sp or mp) else None
            f["pbr_rel"] = pbr / (sb or mb) if pbr and pbr > 0 and (sb or mb) else None
            f["pe_k"] = float(np.clip(mp / sp, 0.5, 2.0)) if mp and sp else 1.0
            f["pb_k"] = float(np.clip(mb / sb, 0.5, 2.0)) if mb and sb else 1.0


def lowpbr_track(rows: list[dict], ctxs: list[dict], raw: dict, t0) -> dict:
    """정책 저PBR 점수 검증: 매주 첫 실행에서 금융·비금융 상위 20종목(동일가중)을 기록하고
    지금까지·3개월(63거래일)·6개월(126거래일) 수익률을 코스피와 비교. state/lowpbr_track.json 에 누적."""
    path = os.path.join(C.STATE_DIR, "lowpbr_track.json")
    st = read_json(path, {}) or {}
    # v2: 금융 판정 수정(보험·증권이 비금융으로 섞였던 12/11 첫 기록은 버리고 다시 기록)
    cohorts = [c for c in st.get("cohorts", []) if c.get("v") == 2]
    iso = t0.isocalendar()
    wk, today = f"{iso[0]}-W{iso[1]:02d}", t0.strftime("%Y-%m-%d")
    kospi = raw.get("KOSPI")
    kospi = kospi.dropna() if kospi is not None else None
    for g in ("비금융", "금융"):
        if any(c["week"] == wk and c["group"] == g for c in cohorts):
            continue
        top = [r for r in rows if r.get("group") == g][:20]
        if len(top) >= 5:
            cohorts.append({"week": wk, "date": today, "group": g, "v": 2,
                            "bench0": float(kospi.iloc[-1]) if kospi is not None and len(kospi) else None,
                            "picks": [[r["code"], r["name"], r["price"], r["score"]] for r in top]})
    st["cohorts"] = cohorts[-120:]
    write_json(path, st)
    px = {c["code"]: c["df"]["close"] for c in ctxs if c["market"] == "KR"}

    def at(series, d0, n):
        s2 = series[series.index > pd.Timestamp(d0)]
        return float(s2.iloc[n - 1]) if len(s2) >= n else None
    out = []
    for c in cohorts:
        rets = {"now": [], "3m": [], "6m": []}
        for code, _, p0, _ in c["picks"]:
            s = px.get(code)
            if s is None or not p0:
                continue
            rets["now"].append(float(s.iloc[-1]) / p0 - 1)
            for k, n in (("3m", 63), ("6m", 126)):
                v = at(s, c["date"], n)
                if v is not None:
                    rets[k].append(v / p0 - 1)
        b0 = c.get("bench0")
        bn = float(kospi.iloc[-1]) / b0 - 1 if b0 and kospi is not None and len(kospi) else None
        b3 = (at(kospi, c["date"], 63) or 0) / b0 - 1 if b0 and kospi is not None and at(kospi, c["date"], 63) else None
        b6 = (at(kospi, c["date"], 126) or 0) / b0 - 1 if b0 and kospi is not None and at(kospi, c["date"], 126) else None
        avg = lambda x: float(np.mean(x)) if x else None
        out.append({"week": c["week"], "date": c["date"], "group": c["group"], "n": len(c["picks"]),
                    "ret": avg(rets["now"]), "bench": bn, "ret3m": avg(rets["3m"]), "bench3m": b3,
                    "ret6m": avg(rets["6m"]), "bench6m": b6, "names": [p[1] for p in c["picks"][:5]]})
    out.sort(key=lambda r: (r["date"], r["group"]), reverse=True)
    summ = {}
    for g in ("비금융", "금융"):
        for k, bk in (("ret3m", "bench3m"), ("ret6m", "bench6m")):
            ex = [r[k] - r[bk] for r in out if r["group"] == g and r[k] is not None and r[bk] is not None]
            summ[f"{g}_{k}"] = {"n": len(ex), "avg_excess": float(np.mean(ex)) if ex else None,
                                "hit": float(np.mean([e > 0 for e in ex])) if ex else None}
    return {"generated": today, "cohorts": out, "summary": summ}


def pct_rank(values: pd.Series, higher_better=True) -> pd.Series:
    r = values.rank(pct=True) * 100
    return r if higher_better else 100 - r


TIMES, _T = {}, {"t": None}


def mark(label: str):
    """단계별 소요 시간(분)을 last_run.json 의 timings 에 남김 — 실행이 길어질 때 원인 찾기용."""
    import time as _tm
    now = _tm.time()
    if _T["t"] is not None:
        TIMES[label] = round((now - _T["t"]) / 60, 2)
    _T["t"] = now


def collect():
    if C.OFFLINE:
        import synthetic as S
        log.info("=== OFFLINE(DEMO) 모드: 합성 데이터 ===")
        macro_raw = S.macro_raw()
        from data_macro import describe
        cards = {}
        for k, s in macro_raw.items():
            meta = C.YF_MACRO.get(k) or C.FRED_SERIES.get(k)
            if meta:
                cards[k] = describe(k, s, meta[1], meta[2], meta[3], "DEMO")
            elif k in C.ECOS_SERIES:
                m = C.ECOS_SERIES[k]
                cards[k] = describe(k, s, m[3], m[4], m[5], "DEMO")
        w = macro_raw["WALCL"]
        macro_raw["NETLIQ"] = (w - macro_raw["TGA"] - macro_raw["RRP"] * 1000) / 1e6
        macro_raw["CUGOLD"] = macro_raw["COPPER"] / macro_raw["GOLD"] * 1000
        macro_raw["CPI_YOY"] = macro_raw["CPI"].pct_change(12).dropna() * 100
        macro_raw["NFP_CHG"] = macro_raw["PAYEMS"].diff().dropna()
        cards["NETLIQ"] = describe("NETLIQ", macro_raw["NETLIQ"], "순유동성(연준자산-TGA-역레포)", "신용·유동성", "$tn", "DEMO", "pct")
        cards["CUGOLD"] = describe("CUGOLD", macro_raw["CUGOLD"], "구리/금 비율(×1000)", "원자재", "ratio", "DEMO")
        cards["CPI_YOY"] = describe("CPI_YOY", macro_raw["CPI_YOY"], "美 CPI YoY", "경제지표", "%", "DEMO", "diff")
        cards["NFP_CHG"] = describe("NFP_CHG", macro_raw["NFP_CHG"], "美 비농업고용 증감", "경제지표", "천명", "DEMO", "diff")
        fg = [[d.strftime("%Y-%m-%d"), float(v)] for d, v in zip(pd.bdate_range(end=pd.Timestamp.today(), periods=250),
                                                                    np.clip(50 + np.cumsum(np.random.default_rng(1).normal(0, 3, 250)), 5, 95))]
        macro = {"cards": cards, "sentiment": {"cnn": {"score": fg[-1][1], "rating": "demo", "series": fg},
                                                "crypto": {"score": 55, "rating": "demo", "series": fg}}}
        kr_uni, kr_px, kr_fl = S.kr_bundle()
        us_uni, us_px, us_fund = S.us_bundle()
        fin = {("KR", c): v for c, v in S.fin_hist(kr_uni["code"].tolist(), "KR", kr_px).items()}
        fin.update({("US", c): v for c, v in S.fin_hist(us_uni["code"].tolist(), "US", us_px).items()})
        secs = ["반도체와반도체장비", "은행", "자동차", "제약", "조선", "전기장비"]
        kr_sectors = {c: secs[i % len(secs)] for i, c in enumerate(kr_uni["code"])}
        earnings = {("KR", kr_uni["code"].iloc[0]): (pd.Timestamp.today() + pd.Timedelta(days=2)).strftime("%Y-%m-%d"),
                    ("US", us_uni["code"].iloc[0]): (pd.Timestamp.today() + pd.Timedelta(days=3)).strftime("%Y-%m-%d")}
        inds = ["반도체와반도체장비", "디스플레이장비및부품", "전기제품", "조선", "자동차부품", "제약", "화장품", "은행"]
        kr_ind = {"map": {c: inds[(i * 7) % len(inds)] for i, c in enumerate(kr_uni["code"])}, "src": "DEMO"}
        return dict(macro=macro, macro_raw=macro_raw, kr_uni=kr_uni, kr_px=kr_px, kr_fl=kr_fl, us_uni=us_uni, us_px=us_px, kr_ind=kr_ind,
                    us_fund=us_fund, f13=S.f13(), etf=S.etfs(), fin=fin, mode="DEMO", kr_sectors=kr_sectors, earnings=earnings,
                    kr_policy=S.kr_policy(list(kr_px.keys())), inst13=S.inst13())

    import data_13f, data_kr, data_macro, data_us
    mark("start")
    macro, macro_raw = data_macro.collect()
    mark("매크로")
    kr_uni = safe(data_kr.universe, pd.DataFrame(), "국내 유니버스")
    safe(data_kr.krx_login_check, False, "KRX 로그인 확인")   # 실패 시 이번 실행의 KRX 경로를 모두 끔
    mark("국내 유니버스·KRX 확인")
    kr_px, kr_fl = data_kr.bulk(kr_uni) if len(kr_uni) else ({}, {})
    mark("국내 일봉·수급")
    us_uni = data_us.universe()
    us_px = data_us.prices(us_uni["code"].tolist())
    mark("미국 유니버스·일봉")
    us_fund = data_us.fundamentals(list(us_px.keys()))
    mark("미국 펀더멘털")
    f13 = {}   # (12/12) 투자거장 13F 는 13F 거장·기관 탭(inst13)으로 통합
    inst13 = safe(data_13f.collect_inst, {}, "13F 기관") or {}
    mark("13F")
    etf = data_us.prices(["SPY", "TLT", "IEF", "GLD", "DBC", "VOO", "VTI", "VXUS", "BND"])
    for code in ["069500", "304660", "148070", "132030", "261220", "360750"]:
        d = data_kr.ohlcv_one(code, "KOSPI")
        if d is not None:
            etf[code] = d
    import data_fin
    fin = {("KR", c): v for c, v in data_fin.collect("KR", list(kr_px.keys())).items()}
    fin_us, q_us = data_fin.collect("US", list(us_px.keys()), us_fund), data_fin.cached_quarters("US")
    us_fund, fin_us, q_us = safe(lambda: data_fin.normalize_us(us_fund, fin_us, q_us), (us_fund, fin_us, q_us), "외국 기업 달러 환산")
    fin.update({("US", c): v for c, v in fin_us.items()})
    fin_q = {("US", c): q for c, q in q_us.items()}
    mark("ETF·재무 이력")
    kr_secval = safe(data_kr.sector_val, {}, "KRX 업종·PER") or {}
    kr_sectors = {k: v[0] for k, v in (kr_secval.get("map") or {}).items() if v and v[0]}
    if len(kr_sectors) < 100:
        kr_sectors = safe(data_kr.sectors, {}, "국내 업종") or {}
        if len(kr_sectors) < 100:
            log.warning("국내 업종 분류를 받지 못함 (KRX·네이버 모두 실패) → DART 업종코드(KSIC)로 대체")
    kr_ind = safe(lambda: data_kr.industry_map(list(kr_px.keys())), {}, "국내 소분류 업종") or {}
    earnings = {}
    now_ts = now_kst().timestamp()
    for code, info in (us_fund or {}).items():
        if code.startswith("_") or not info:
            continue
        ts = [x for x in (info.get("earningsTimestampStart"), info.get("earningsTimestamp")) if x and x > now_ts - 86400]
        if ts:
            earnings[("US", code)] = pd.Timestamp(min(ts), unit="s").strftime("%Y-%m-%d")
    if os.environ.get("DART_API_KEY"):
        import data_dart
        cmap = safe(data_dart.corp_map, {}, "DART 고유번호")
        for code, dt in (safe(lambda: data_dart.next_earnings(list(kr_px.keys()), cmap), {}, "국내 실적일") or {}).items():
            earnings[("KR", code)] = dt
        mark("업종·실적일")
        kr_policy = safe(lambda: data_dart.policy_info(list(kr_px.keys()), cmap or {}), {}, "DART 자사주·배당") or {}
        mark("DART 자사주·배당·현금")
        induty = safe(lambda: data_dart.induty_map(list(kr_px.keys()), cmap or {}), {}, "DART 업종코드") or {}
        for c, ind in induty.items():
            kr_policy.setdefault(c, {})["induty"] = ind
            if len(kr_sectors) < 100 or not kr_sectors.get(c):        # KRX·네이버 업종이 없으면 KSIC 업종으로
                sec = data_dart.ksic_sector(ind)
                if sec:
                    kr_sectors[c] = sec
        kr_company = safe(lambda: data_dart.company_info(list(kr_px.keys()), cmap or {}), {}, "DART 기업개황") or {}
    else:
        kr_policy, kr_company = {}, {}
    return dict(macro=macro, macro_raw=macro_raw, kr_uni=kr_uni, kr_px=kr_px, kr_fl=kr_fl, us_uni=us_uni, us_px=us_px,
                us_fund=us_fund, f13=f13, etf=etf, fin=fin, mode="LIVE", kr_sectors=kr_sectors, earnings=earnings, fin_q=fin_q,
                kr_policy=kr_policy, kr_secval=kr_secval, inst13=inst13, kr_company=kr_company, kr_ind=kr_ind)


def build():
    t0 = now_kst()
    d = collect()
    if os.path.isdir(C.DATA_DIR):
        shutil.rmtree(C.DATA_DIR)
    os.makedirs(os.path.join(C.DATA_DIR, "charts"), exist_ok=True)

    # ---------- 데이터 품질 점검: 수집률이 낮으면 신호 기록·모의매매를 건너뜀 ----------
    cov = {"KR": len(d["kr_px"]) / max(len(d["kr_uni"]), 1), "US": len(d["us_px"]) / max(len(d["us_uni"]), 1)}
    degraded = [mk for mk, v in cov.items() if v < 0.6]
    if degraded:
        log.warning("데이터 수집률 부족 %s → 신호 기록·모의매매 생략", {k: f"{v:.0%}" for k, v in cov.items()})

    # ---------- 종목 컨텍스트 ----------
    ctxs = []
    for r in d["kr_uni"].to_dict("records"):
        df = d["kr_px"].get(r["code"])
        if df is None:
            continue
        fl = d["kr_fl"].get(r["code"])
        frc = 0.0
        if fl is not None and len(fl) > 1:
            fr = fl["foreign_ratio"].dropna()
            frc = float(fr.iloc[-1] - fr.iloc[-min(20, len(fr))]) if len(fr) > 1 else 0.0
        ctxs.append({"code": r["code"], "name": r["name"], "market": "KR", "exchange": r["market"],
                     "sector": (d.get("kr_sectors") or {}).get(r["code"], ""),
                     "df": enrich(df), "flows": fl, "foreign_ratio_chg": frc,
                     "fund": {"per": _f(r.get("per")), "pbr": _f(r.get("pbr")), "roe": _f(r.get("roe")), "mcap": _f(r.get("mcap")),
                              "foreign_ratio": _f(r.get("foreign_ratio"))}})
    for r in d["us_uni"].to_dict("records"):
        df = d["us_px"].get(r["code"])
        if df is None:
            continue
        info = d["us_fund"].get(r["code"], {})
        ctxs.append({"code": r["code"], "name": (info or {}).get("shortName") or r.get("name") or r["code"], "market": "US",
                     "exchange": r.get("index", ""), "ndx": bool(r.get("ndx")), "sector": r.get("sector") or (info or {}).get("sector") or "",
                     "df": enrich(df), "flows": None, "fund": us_fund_norm(info, float(df["close"].iloc[-1]))})
    for c in ctxs:
        df = c["df"]
        c["price"] = float(df["close"].iloc[-1])
        f = c["fund"]
        per_hist = (d.get("fin") or {}).get((c["market"], c["code"]))
        if c["market"] == "KR" and per_hist and (f.get("per") is None or f.get("roe") is None):
            p0 = per_hist[0]
            eps, bps = _f(p0.get("eps")), _f(p0.get("bvps"))
            if f.get("per") is None and eps and eps > 0:
                f["per"] = c["price"] / eps
            if f.get("roe") is None and _f(p0.get("roe")) is not None:
                f["roe"] = _f(p0.get("roe")) * 100
            if bps and bps > 0:
                f["pbr"] = c["price"] / bps
        if c["market"] == "KR":   # DART 값이 없으면 KRX 전 종목 PER·PBR로 보충
            kv = ((d.get("kr_secval") or {}).get("map") or {}).get(c["code"])
            if kv:
                f["per"] = f.get("per") or kv[1]
                f["pbr"] = f.get("pbr") or kv[2]
                f["div_krx"] = kv[3]
        c["chg1d"] = float(df["close"].iloc[-1] / df["close"].iloc[-2] - 1)
        c["r3m"], c["r6m"], c["r12m"] = ret(df["close"], 63), ret(df["close"], 126), ret(df["close"], 250)
    attach_sector_val(ctxs, d.get("kr_secval") or {})
    for mk in ("KR", "US"):
        sub = [c for c in ctxs if c["market"] == mk]
        if not sub:
            continue
        r3 = pd.Series([c["r3m"] for c in sub]).rank(pct=True) * 100
        r6 = pd.Series([c["r6m"] for c in sub]).rank(pct=True) * 100
        for c, a, b in zip(sub, r3, r6):
            c["rs_pct"], c["rs6_pct"] = (a if a == a else 50), (b if b == b else 50)
        # 일자별 상대강도 (신호 검증 엔진과 동일 계산)
        closes = pd.DataFrame({c["code"]: c["df"]["close"] for c in sub})
        rsdf = (closes / closes.shift(63) - 1).rank(axis=1, pct=True) * 100
        for c in sub:
            c["rs_series"] = rsdf[c["code"]]
    log.info("분석 대상 %d 종목", len(ctxs))

    # ---------- 매크로 레짐 ----------
    raw = d["macro_raw"]
    breadth = {mk: float(np.mean([c["df"]["close"].iloc[-1] > c["df"]["ma50"].iloc[-1] for c in ctxs if c["market"] == mk]) * 100)
               if any(c["market"] == mk for c in ctxs) else np.nan for mk in ("KR", "US")}
    ff = 0.0
    for c in ctxs:
        if c["market"] == "KR" and c["flows"] is not None:
            t = c["flows"].tail(20)
            ff += float((t["foreign"] * t["close"]).sum())
    us_reg = regime.us_regime(raw, breadth["US"])
    kr_reg = regime.kr_regime(raw, breadth["KR"], ff, us_reg["score"])
    sentiment = d["macro"]["sentiment"]
    pend = regime.pendulum(raw, sentiment.get("cnn"), sentiment.get("crypto"))
    liq = regime.liquidity(raw)
    quad = regime.dalio_quadrant(raw)
    kr_fg = regime.kr_fear_greed(raw, breadth["KR"])
    reg_of = {"KR": kr_reg, "US": us_reg}
    write_json(os.path.join(C.DATA_DIR, "macro.json"), {
        **d["macro"], "regime": {"KR": kr_reg, "US": us_reg}, "breadth": breadth, "kr_foreign_20d": ff,
        "kr_fear_greed": kr_fg, "pendulum": pend, "liquidity": liq, "dalio": quad})

    # ---------- 전략 ----------
    def base(c):
        return {"asof": c["df"].index[-1].strftime("%Y-%m-%d"),
                "code": c["code"], "name": c["name"], "market": c["market"], "exchange": c["exchange"], "ndx": c.get("ndx", False), "sector": c["sector"],
                "price": c["price"], "chg1d": c["chg1d"], "r3m": c["r3m"], "rs": c.get("rs_pct"),
                "mcap": c["fund"].get("mcap"), "regime": reg_of[c["market"]]["score"]}

    st_sig = read_json(os.path.join(C.STATE_DIR, "sigtest_result.json"), {}) or {}
    cuts = st_sig.get("cuts", {}) if os.environ.get("QD_AUTO_CUT", "1") == "1" else {}
    earn = d.get("earnings", {})
    today_d = t0.date()

    def post_filter(row, mk):
        """실적 발표 임박 → 매수를 관심으로, 유동성 부족 → 매수 제외."""
        e = earn.get((mk, row["code"]))
        if e:
            dd = (pd.Timestamp(e).date() - today_d).days
            row["earnings"] = e
            if 0 <= dd <= C.EARNINGS_BLACKOUT:
                row["tags"] = row.get("tags", []) + [f"실적 D-{dd}"]
                if row["signal"] == "매수":
                    row["signal"] = "관심"
        tv = row.get("tv20")
        if tv is not None and tv < C.MIN_TRADING_VALUE[mk] and row["signal"] == "매수":
            row["signal"] = "관심"
            if "유동성 부족" not in row.get("tags", []):
                row["tags"] = row.get("tags", []) + ["유동성 부족"]
        return row

    # 신호 검증에서 기본안보다 앞 60%·뒤 40% 모두 나았던 개선안만 실시간에 반영 (추세추종)
    var_spec = {mk: ((st_sig.get("results") or {}).get(f"trend_{mk}") or {}).get("rec_spec") for mk in ("KR", "US")}
    mkt_ok = {}
    for mk, key in (("KR", "KOSPI"), ("US", "SPX")):
        sr = raw.get(key)
        mkt_ok[mk] = bool(sr.iloc[-1] > sr.tail(200).mean()) if sr is not None and len(sr.dropna()) >= 200 else True

    def apply_variant(row, c, mk):
        spec = var_spec.get(mk)
        if not spec:
            spec = [C.TREND_EXIT, False, False, None]
        mode, wide, mkt, band = spec
        mode = C.TREND_EXIT if C.TREND_EXIT == "ma" else mode   # 사용자 결정: 청산은 이평선 추적 익절로 고정(필터는 검증 추천을 따름)
        cut = cuts.get(f"trend_{mk}") or 70
        if mkt and not mkt_ok[mk] and row["signal"] == "매수":
            row["signal"] = "관심"
            row["tags"] = row.get("tags", []) + ["시장 필터: 지수 200일선 아래"]
        if band and row["buy"] >= cut + band and row["signal"] == "매수":
            row["signal"] = "관심"
            row["tags"] = row.get("tags", []) + ["점수 과열 구간"]
        # 진입 방식: 신호검증 '진입 비교'에서 앞·뒤 구간 모두 현재보다 나은 안이 있으면 그 조건으로 실제 '매수'를 바꿈 (사용자 결정 12/21)
        ec = (st_sig.get("entry_compare") or {}).get(mk)
        kind = (ec or {}).get("pick") or "current"
        if kind != "current":
            import sigtest as _SG
            ok = _SG.live_entry_ok(kind, c["df"], row, ec)
            blocked = any(str(t).startswith("실적 D-") for t in row.get("tags", [])) or "유동성 부족" in row.get("tags", []) \
                or (row.get("tv20") is not None and row["tv20"] < C.MIN_TRADING_VALUE[mk])
            if ok and not blocked:
                e = float(c["df"]["close"].iloc[-1])
                st_ = _SG._stop_for(c["df"], c["df"].index[-1], e)
                row.update(signal="매수", entry=round(e, 2 if mk == "US" else 0), stop=round(st_, 2 if mk == "US" else 0),
                           entry_type="현재가", risk_pct=(e - st_) / e)
                row["tags"] = row.get("tags", []) + [f"진입: {_SG.ENTRY_NAME[kind]}"]
            elif row["signal"] == "매수":
                row["signal"] = "관심"
                row["tags"] = row.get("tags", []) + [f"진입 방식 변경({_SG.ENTRY_NAME[kind]}) 조건 미충족"]
        row["entry_method"] = kind
        row["exit_mode"] = mode
        if mode == "ma":
            row["exit_rule"] = "고정 목표 없음 · 종가 20일선 이탈 → 다음 날 30% 매도 · 종가 50일선 이탈 → 나머지 전량 매도 · 초기 손절선은 유지 · 목표가는 참고(52주 고점/2.5R)"
        if mode == "trail" and row.get("entry") and row.get("stop"):
            e = float(row["entry"])
            stop = float(row["stop"])
            if wide:
                atr = float(c["df"]["atr"].iloc[-1])
                stop = min(stop, e * (1 - float(np.clip(2.5 * atr / e, 0.04, 0.15))))
            rp = (e - stop) / e
            row.update(stop=round(stop, 2 if mk == "US" else 0), risk_pct=rp, target=round(e * (1 + 2 * rp), 2 if mk == "US" else 0),
                       reward_pct=2 * rp, rr=2.0,
                       exit_rule="2R(목표가)에서 절반 익절 후 손절을 본전으로, 나머지는 최고 종가−3ATR 추적 손절, 최대 120일")
        return row

    out = {"trend": [], "value": [], "flow": []}
    for mk in ("KR", "US"):
        sub = [c for c in ctxs if c["market"] == mk]
        fdf = pd.DataFrame([c["fund"] for c in sub])
        if len(sub):
            # 업종 상대: 업종 중앙값 대비 배수로 순위 (업종 정보가 없으면 시장 중앙값 대비)
            pos_per = fdf["per_rel"].where(fdf["per"] > 0) if "per_rel" in fdf else fdf["per"].where(fdf["per"] > 0)
            pos_pbr = fdf["pbr_rel"].where(fdf["pbr"] > 0) if "pbr_rel" in fdf else fdf["pbr"].where(fdf["pbr"] > 0)
            ranks = {"per": pct_rank(pos_per, False).fillna(0), "pbr": pct_rank(pos_pbr, False).fillna(0),
                     "roe": pct_rank(fdf["roe"], True).fillna(0)}
        for i, c in enumerate(sub):
            b = base(c)
            t = safe(lambda: trend.score(c, cuts.get(f"trend_{mk}")), None, f"trend {c['code']}")
            if t:
                out["trend"].append(apply_variant(post_filter({**b, **t}, mk), c, mk))
            v = safe(lambda: value.score(c, {k: float(ranks[k].iloc[i]) for k in ranks}), None, f"value {c['code']}")
            if v:
                v["tv20"] = float((c["df"]["close"] * c["df"]["volume"]).tail(20).mean())
                fu = c["fund"]
                v.update({k: fu.get(k) for k in ("sec_per", "sec_pbr", "per_rel", "pbr_rel", "mkt_per", "sec_src")})
                v["tags"] = [t for t in v.get("tags", []) if t not in ("PER<8", "PBR<0.8")]
                if fu.get("per_rel") and fu["per_rel"] < 0.7: v["tags"].append(f"업종 PER의 {fu['per_rel']:.1f}배")
                if fu.get("pbr_rel") and fu["pbr_rel"] < 0.7: v["tags"].append(f"업종 PBR의 {fu['pbr_rel']:.1f}배")
                out["value"].append(post_filter({**b, **v}, mk))
            # 수급현황(국내 전용): 신호·손절가 없이 외국인·기관 순매수/순매도 강도만 집계
            if mk == "KR":
                fs = safe(lambda: flow.status_kr(c), None, f"flow {c['code']}")
                if fs:
                    out["flow"].append({**b, **fs})
    out["flow"] = flow_rank(out["flow"], earn)
    # 13F 기관: 최신 분기에 여러 펀드가 함께 산·판 미국 종목은 추세·가치 표에 태그
    ires = None
    if d.get("inst13"):
        import inst13f
        tick0 = d["inst13"].get("_tick") or read_json(os.path.join(C.STATE_DIR, "cusip_map.json"), {}) or {}
        ires = safe(lambda: inst13f.analyze(d["inst13"], tick0), None, "13F 기관 분석")
        if ires:
            if d["mode"] == "LIVE":
                import data_13f
                tick = safe(lambda: data_13f.map_tickers(ires["cusips"]), {}, "13F 티커")
            else:
                tick = d["inst13"].get("_tick") or {}
            ires = inst13f.fill_tickers(ires, tick or {})
            ires.update(generated=now_kst().strftime("%Y-%m-%d %H:%M"),
                        labels=C.INST_13F_LABELS)
            i_tags = inst13f.ticker_tags(ires)
            for k in ("trend", "value"):
                for r in out[k]:
                    if r["market"] == "US" and r["code"] in i_tags:
                        r["tags"] = r.get("tags", []) + i_tags[r["code"]]
                        r["inst13"] = i_tags[r["code"]]
    out["lowpbr"] = lowpbr_screen([c for c in ctxs if c["market"] == "KR"], d.get("kr_policy") or {},
                                  {r["code"]: r for r in out["flow"]}, base, earn, d.get("fin"), d.get("kr_secval") or {})
    if d["mode"] == "LIVE" or os.environ.get("QD_PAPER_DEMO"):
        lpt = safe(lambda: lowpbr_track(out["lowpbr"], ctxs, d["macro_raw"], t0), None, "저PBR 추적")
        if lpt:
            write_json(os.path.join(C.DATA_DIR, "lowpbr_track.json"), lpt)
    # (12/13) 시장별 상위 160 종목만 내보내던 제한 제거 → 전 종목 (화면에서 100개씩 페이지로 나눠 표시)
    for k in ("trend", "value"):
        out[k] = sorted(out[k], key=lambda r: -r["buy"])
    write_json(os.path.join(C.DATA_DIR, "strategies.json"),
               {**out, "cuts": {f"{k}_{mk}": cuts.get(f"{k}_{mk}") for k, mk in (("trend", "KR"), ("trend", "US"))},
                "variants": {mk: (st_sig.get("variants") or {}).get(f"trend_{mk}") for mk in ("KR", "US")}, "market_ok": mkt_ok})

    # ---------- AI 직원 위원회 ----------
    com_rows = []
    os.makedirs(os.path.join(C.DATA_DIR, "committee"), exist_ok=True)
    # 분기 실적: 국내는 DART 과거공시 캐시(매 실행 일부씩 수집), 미국은 Yahoo 분기 재무
    import backtest
    import data_dart
    kr_codes_all = [c["code"] for c in ctxs if c["market"] == "KR"]
    if d["mode"] == "LIVE":
        dart_h = safe(lambda: backtest.collect_hist(kr_codes_all), {}, "DART 분기") if os.environ.get("DART_API_KEY") else {}
    else:
        import synthetic as S
        dart_h = S.dart_hist(kr_codes_all)
    qtr_of = {("KR", c): safe(lambda h=h: data_dart.quarters_from_hist(h), [], f"분기 {c}") for c, h in (dart_h or {}).items()}
    for (mk, c), q in (d.get("fin_q") or {}).items():
        qtr_of[(mk, c)] = q
    # 거장 펀드 실제 13F 보유 (규칙으로 흉내 낸 '버핏 직원'의 판단과 실제 포트폴리오를 구분해 보여주기 위함)
    f13_of = {}
    for f in (((ires or {}).get("groups") or {}).get("guru") or {}).get("funds", []):
        if f.get("stale"):
            continue
        prof = f.get("profile") or [f.get("label", "")]
        for h in f.get("top", []):
            if h.get("ticker") and h.get("act") != "청산":
                f13_of.setdefault(h["ticker"], []).append({"guru": f["key"], "person": prof[0], "firm": f.get("label", "").split(" (")[0],
                                                           "weight": h.get("w"), "action": h.get("act"), "share_chg": None,
                                                           "period": f.get("period")})
    for c in ctxs:
        periods = d["fin"].get((c["market"], c["code"]))
        agents, snap = committee.evaluate(periods, c["price"], c["market"],
                                          committee.is_financial(c["name"], c["sector"] or ""), c["fund"])
        com_rows.append({"code": c["code"], "name": c["name"], "market": c["market"], "exchange": c["exchange"], "ndx": c.get("ndx", False),
                         "sector": c["sector"], "price": c["price"], "chg1d": c["chg1d"], "agents": agents,
                         "pe": snap["pe_raw"] if snap else None, "pb": snap["pb_raw"] if snap else None,
                         "pe_adj": snap["pe"] if snap else None, "sec_per": c["fund"].get("sec_per"),
                         "sec_pbr": c["fund"].get("sec_pbr"), "per_rel": c["fund"].get("per_rel"),
                         "mcap": c["fund"].get("mcap"), "_periods": (periods or [])[:5]})
    com_rows.sort(key=lambda r: -sum(a["value"] for a in r["agents"].values()))
    if d["mode"] == "LIVE":
        import llm_committee
        safe(lambda: llm_committee.run(com_rows, {(r["market"], r["code"]): r["_periods"] for r in com_rows}), 0, "LLM 위원회")
    # 점수표 가중치: 국내는 최근 백테스트(DART 시점 기준) 채점 결과로 직원 가중치를 조정, 미국은 채점 기록이 없어 기본값
    bt_prev = read_json(os.path.join(C.STATE_DIR, "backtest_result.json"), {}) or {}
    kr_mult = bt_prev.get("multipliers") if os.environ.get("QD_ADJUST_WEIGHTS", "1") == "1" else None
    for r in com_rows:
        r["conv"] = committee.convictions(r["agents"], kr_mult if r["market"] == "KR" else None)
        act = [a for a in r["agents"].values() if not a["abstained"]]
        r["n_bull"] = sum(a["signal"] == "bullish" for a in act)
        r["n_bear"] = sum(a["signal"] == "bearish" and a.get("kind") != "price" for a in act)   # 펀더멘털 약세만
        r["n_price"] = sum(a["signal"] == "bearish" and a.get("kind") == "price" for a in act)  # '비쌈'
        r["n_abst"] = len(r["agents"]) - len(act)
        r["abstained"] = not act
        r["split"] = r["n_bull"] > 0 and r["n_bear"] > 0
        r["verdict"] = committee.verdict(r["agents"])
        if r["market"] == "US":
            r["f13"] = f13_of.get(r["code"], [])
        write_json(os.path.join(C.DATA_DIR, "committee", f"{r['market']}_{r['code']}.json"),
                   {"agents": r["agents"], "periods": r.pop("_periods"), "verdict": r["verdict"], "f13": r.get("f13"),
                 "quarters": qtr_of.get((r["market"], r["code"]), [])})
    slim = [{**{k: v for k, v in r.items() if k != "agents"},
             "agents": {a: {"s": x["signal"], "l": x["label"], "c": x["confidence"], "v": x["value"], "ab": x["abstained"], "k": x.get("kind"),
                            "r": (x["reasons"] or [""])[0], "src": x.get("source", "규칙")} for a, x in r["agents"].items()}}
            for r in com_rows]
    # 주간 스냅샷: 지난주 대비 판단 변화 표시용 (종목당 5글자: B 사자 / S 팔자 / N 중립 / A 기권)

    iso = t0.isocalendar()
    wk = f"{iso[0]}-W{iso[1]:02d}"
    wpath = os.path.join(C.STATE_DIR, "committee_weekly.json")
    weekly = read_json(wpath, {}) or {}
    code_of = lambda x: "A" if x["abstained"] else ("P" if x["signal"] == "bearish" and x.get("kind") == "price"
                                                    else {"bullish": "B", "bearish": "S", "neutral": "N"}[x["signal"]])
    weekly[wk] = {f"{r['market']}:{r['code']}": "".join(code_of(r["agents"][a]) for a in committee.AGENTS) for r in com_rows}
    weekly = dict(sorted(weekly.items())[-12:])
    write_json(wpath, weekly)
    prev_wk = next((w for w in sorted(weekly, reverse=True) if w < wk), None)
    write_json(os.path.join(C.DATA_DIR, "committee_prev.json"), {"week": prev_wk, "this_week": wk, "signals": weekly.get(prev_wk, {})})

    write_json(os.path.join(C.DATA_DIR, "committee.json"), {
        "agents": committee.AGENTS, "strategies": committee.STRATEGIES, "max_position": committee.MAX_POSITION,
        "sector_cap": C.SECTOR_CAP,
        "market_card": committee.market_card(raw), "rows": slim,
        "multipliers": {"KR": kr_mult or {a: 1.0 for a in committee.AGENTS}, "US": {a: 1.0 for a in committee.AGENTS},
                        "source": bt_prev.get("generated"), "alloc": committee.ALLOC},
        "llm": bool(os.environ.get("ANTHROPIC_API_KEY")) and d["mode"] == "LIVE"})

    # ---------- 위원회 모의매매 ----------
    if (d["mode"] == "LIVE" or os.environ.get("QD_PAPER_DEMO")) and len(degraded) < 2:
        import paper
        iso = t0.isocalendar()
        bench = {mk: float(raw[k].dropna().iloc[-1]) for mk, k in (("KR", "KOSPI"), ("US", "SPX")) if raw.get(k) is not None}
        bars_now = {(c["market"], c["code"]): (c["df"].index[-1].strftime("%Y-%m-%d"), float(c["df"]["open"].iloc[-1])) for c in ctxs}
        pp = safe(lambda: paper.run(com_rows, {(c["market"], c["code"]): c["price"] for c in ctxs}, bench,
                                    t0.strftime("%Y-%m-%d"), f"{iso[0]}-W{iso[1]:02d}", bars_now,
                                    {(c["market"], c["code"]): c["sector"] for c in ctxs}, tuple(degraded)), None, "모의매매")
        if pp:
            import notify
            new_alerts = pp.pop("alerts", [])
            recent = notify.record(new_alerts)
            notify.email(new_alerts, d["mode"])
            write_json(os.path.join(C.DATA_DIR, "paper.json"), pp)
            write_json(os.path.join(C.DATA_DIR, "alerts.json"), {"recent": recent, "new": len(new_alerts)})

    # ---------- 주 1회: 장기 일봉 → 신호 검증(추세·수급) + 국내 위원회 백테스트(DART) ----------
    bt_state = os.path.join(C.STATE_DIR, "backtest_result.json")
    sg_state = os.path.join(C.STATE_DIR, "sigtest_result.json")
    _sg_prev = read_json(sg_state, {}) or {}
    weekly_due = os.environ.get("QD_BACKTEST") == "1" or (
        d["mode"] == "LIVE" and (_sg_prev.get("week") != wk or _sg_prev.get("version", 1) < 4
                                 or "rebal_days" not in ((read_json(bt_state, {}) or {}).get("rules") or {})))   # 검증·운용 규칙이 바뀌면 바로 재실행
    elapsed = (now_kst() - t0).total_seconds() / 60
    mark("전략·위원회·모의매매")
    if weekly_due and elapsed > 75 and os.environ.get("QD_BACKTEST") != "1":   # 워크플로 제한 180분 — 백테스트(약 20~40분) 여유
        # 첫 실행처럼 수집이 오래 걸린 회차는 주간 검증을 다음 실행으로 미뤄 90분 제한 안에 끝내고 캐시부터 저장
        log.warning("수집에 %.0f분 소요 → 주간 신호검증·백테스트는 다음 실행으로 연기", elapsed)
        weekly_due = False
    if weekly_due:
        import backtest
        import sigtest
        kr_codes = [c["code"] for c in ctxs if c["market"] == "KR"]
        us_codes = [c["code"] for c in ctxs if c["market"] == "US"]
        if d["mode"] == "LIVE":
            import data_kr
            import data_us
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(6) as ex:
                long_kr = dict(zip(kr_codes, ex.map(lambda c: data_kr.long_ohlcv(c), kr_codes)))
            long_kr = {c: v for c, v in long_kr.items() if v is not None and len(v) > 300}
            log.info("국내 장기일봉 %d / %d 종목", len(long_kr), len(kr_codes))
            long_us = data_us.prices(us_codes, "5y")
            kospi = safe(lambda: data_kr._naver_ohlcv("KOSPI", 1450)["close"], None, "코스피 장기")
            if kospi is None:
                def _ks():
                    import yfinance as yf
                    k = yf.Ticker("^KS11").history(period="5y", auto_adjust=False)["Close"]
                    k.index = pd.to_datetime(k.index).tz_localize(None)
                    return k
                kospi = safe(_ks, None, "코스피 장기 yahoo")
            if kospi is None and raw.get("KOSPI") is not None:
                kospi = raw["KOSPI"]
            spy = safe(lambda: data_us.prices(["SPY"], "5y").get("SPY"), None, "SPY 장기")
            bench = {"KR": kospi, "US": spy["close"] if spy is not None else raw.get("SPX")}
            hist = backtest.collect_hist(kr_codes) if os.environ.get("DART_API_KEY") else {}
        else:
            import synthetic as S
            hist = S.dart_hist(kr_codes)
            long_kr, kospi = S.long_prices(hist)
            long_us = {c: S.ohlcv(n=1300, start=float(c_df["close"].iloc[-1])) for c, c_df in d["us_px"].items()}
            for c, v in long_kr.items():
                v["high"], v["low"] = v[["open", "close"]].max(axis=1) * 1.01, v[["open", "close"]].min(axis=1) * 0.99
                v["volume"] = 1e6
            bench = {"KR": kospi, "US": None}
        # 신호 검증
        kr_flows = {c["code"]: c["flows"] for c in ctxs if c["market"] == "KR" and c["flows"] is not None}
        # 시점별 지수 구성종목 (생존자 편향 제거): 기록이 시작월부터 빠짐없이 있을 때만 적용
        pit = None
        if d["mode"] == "LIVE":
            import pit_universe as PIT
            pst = safe(PIT.collect, {}, "시점별 구성종목") or {}
            info = {"coverage": PIT.coverage(pst), "complete": PIT.complete(pst)}
            if info["complete"]:
                extra = sorted(PIT.all_codes(pst) - set(long_kr))
                def _removed_ohlcv(c):
                    # (12/29) DataFrame 에 `or` 를 쓰면 ValueError(truth value ambiguous)로 빌드 전체가 멈춰서 None·빈 표를 따로 확인
                    df = safe(lambda: data_kr.long_ohlcv(c), None, f"편출종목 일봉 {c}")
                    if df is None or df.empty:
                        df = PIT.ohlcv_krx(c)
                    return df

                with ThreadPoolExecutor(6) as ex:
                    got = dict(zip(extra, ex.map(_removed_ohlcv, extra)))
                got = {c: v for c, v in got.items() if v is not None and len(v) > 60}
                info.update(removed_codes=len(extra), removed_with_price=len(got))
                long_kr = {**long_kr, **got}
                pit = {"mem": PIT.membership(pst), "info": info}
            else:
                pit = {"mem": None, "info": info}
            log.info("시점별 구성종목: %s", info)
        sg = safe(lambda: sigtest.run(long_kr, long_us, kr_flows, bench, pit), None, "신호 검증")
        if sg:
            sg["week"] = wk
            write_json(sg_state, sg)
        # 국내 위원회 백테스트 (DART 시점 기준)
        names = {c["code"]: c["name"] for c in ctxs if c["market"] == "KR"}
        sector_of = {c["code"]: c["sector"] for c in ctxs if c["market"] == "KR"}
        bt_px = {c: v for c, v in long_kr.items() if c in hist}
        if len(bt_px) >= 20 and kospi is not None:
            res = safe(lambda: backtest.run(names, bt_px, hist, kospi, sector_of), None, "백테스트")
            if res:
                res["week"] = wk
                write_json(bt_state, res)
        else:
            log.info("위원회 백테스트 보류: 과거공시 확보 종목 %d개 (20개 이상 필요)", len(bt_px))
    sg = read_json(sg_state)
    if sg:
        write_json(os.path.join(C.DATA_DIR, "sigtest.json"), sg)
    bt = read_json(bt_state)
    if bt:
        write_json(os.path.join(C.DATA_DIR, "backtest.json"), bt)

    # ---------- 투자거장 ----------
    by_key = {(c["market"], c["code"]): c for c in ctxs}
    med_per = {mk: float(np.nanmedian([c["fund"].get("per") or np.nan for c in ctxs if c["market"] == mk and (c["fund"].get("per") or 0) > 0]))
               if any(c["market"] == mk for c in ctxs) else 20 for mk in ("KR", "US")}
    sec_perf = {}
    for c in ctxs:
        if c["market"] == "US" and c["sector"] and c["r3m"] == c["r3m"]:
            sec_perf.setdefault(c["sector"], []).append(c["r3m"])
    sec_rank = sorted(((s, float(np.median(v))) for s, v in sec_perf.items() if len(v) >= 3), key=lambda x: -x[1])
    top_secs = [s for s, _ in sec_rank[:3]]
    screens = {k: [] for k in ("lynch", "oneil")}   # (12/12) 13F 가 없는 거장만 원칙 스크린으로
    for c in ctxs:
        f = c["fund"]
        fv = value.fair_value(c["price"], f.get("pbr"), f.get("roe"), c["market"])
        up = fv / c["price"] - 1 if fv == fv else np.nan
        for k, fn in (("lynch", lambda: gurus.lynch(c)), ("oneil", lambda: gurus.oneil(c, reg_of[c["market"]]["score"]))):
            r = safe(fn, None, f"guru {k} {c['code']}")
            if r:
                screens[k].append(r)
    for k in screens:
        screens[k] = sorted(screens[k], key=lambda r: (-r["score"], -(r.get("rs6_pct") or 0)))[:60]
    for k in ("munger", "graham"):
        picks = [r for r in com_rows if r["agents"][k]["signal"] == "bullish"]
        picks.sort(key=lambda r: -r["agents"][k]["confidence"])
        screens[k] = [{"code": r["code"], "name": r["name"], "market": r["market"], "sector": r["sector"], "price": r["price"],
                       "score": r["agents"][k]["confidence"], "passed": sum(1 for x in r["agents"][k]["checks"] if x["ok"]),
                       "total": sum(1 for x in r["agents"][k]["checks"] if x["ok"] is not None),
                       "checks": [{"label": x["label"], "ok": x["ok"]} for x in r["agents"][k]["checks"]],
                       "reason": " / ".join(r["agents"][k]["reasons"][:2])} for r in picks[:60]]
    if ires:
        write_json(os.path.join(C.DATA_DIR, "inst13f.json"), ires)
    # ---------- 국내 시장 외국인·기관 수급 합산 (수급 탭 종목들의 일별 자료를 시장·업종 단위로 묶음) ----------
    def kr_market_flow():
        rows, fr_now, fr_old, w_sum = [], 0.0, 0.0, 0.0
        by_sec = {}
        for c in ctxs:
            if c["market"] != "KR" or c.get("flows") is None or not len(c["flows"]):
                continue
            fl, px = c["flows"], c["df"]["close"]
            mcap = c["fund"].get("mcap")
            fr = fl["foreign_ratio"].dropna() if "foreign_ratio" in fl else pd.Series(dtype=float)
            if mcap and mcap == mcap and len(fr) >= 20:
                fr_now += fr.iloc[-1] * mcap
                fr_old += fr.iloc[-20] * mcap
                w_sum += mcap
            def amt(col_amt, col_qty):
                if col_amt in fl and fl[col_amt].notna().tail(20).sum() >= 10:
                    return fl[col_amt].fillna(0)
                if col_qty in fl:
                    return (fl[col_qty].fillna(0) * px.reindex(fl.index).ffill()).fillna(0)
                return None
            fa, ia = amt("foreign_amt", "foreign"), amt("inst_amt", "inst")
            if fa is None:
                continue
            r = {"f5": float(fa.tail(5).sum()), "f20": float(fa.tail(20).sum()),
                 "i5": float(ia.tail(5).sum()) if ia is not None else 0.0, "i20": float(ia.tail(20).sum()) if ia is not None else 0.0}
            rows.append(r)
            sec = c.get("sector") or "기타"
            b = by_sec.setdefault(sec, {"sector": sec, "f5": 0.0, "i5": 0.0, "f20": 0.0, "i20": 0.0, "n": 0, "mcap": 0.0, "stocks": []})
            b["f5"] += r["f5"]; b["i5"] += r["i5"]
            b["f20"] += r["f20"]; b["i20"] += r["i20"]; b["n"] += 1; b["mcap"] += mcap if mcap and mcap == mcap else 0
            # 종목별 상세 (업종 행을 누르면 보여줄 표) — 금액은 원 단위
            dfp = c["df"]
            tv20 = float((dfp["close"] * dfp["volume"]).tail(20).sum()) if "volume" in dfp else None
            def last(sr, n):
                return float(sr.tail(n).sum()) if sr is not None else None
            sub = {k: (fl[k].fillna(0) if k in fl and fl[k].notna().tail(20).sum() >= 10 else None)
                   for k in ("pension_amt", "trust_amt", "pe_amt")}
            fa_d, ia_d = fa.tail(20), (ia.tail(20) if ia is not None else None)
            both = 0                 # 외국인·기관 동반 연속 순매수일
            if ia_d is not None:
                for x, y in zip(reversed(fa_d.tolist()), reversed(ia_d.tolist())):
                    if x > 0 and y > 0:
                        both += 1
                    else:
                        break
            fund = c["fund"]
            b["stocks"].append({
                "code": c["code"], "name": c["name"], "ex": c.get("exchange", ""), "price": c["price"], "chg1d": c.get("chg1d"),
                "mcap": mcap if mcap and mcap == mcap else None, "per": fund.get("per"), "pbr": fund.get("pbr"),
                "fr": float(fr.iloc[-1]) if len(fr) else None, "fr_chg20": float(fr.iloc[-1] - fr.iloc[-20]) if len(fr) >= 20 else None,
                "f1": float(fa.iloc[-1]) if len(fa) else None, "i1": float(ia.iloc[-1]) if ia is not None and len(ia) else None,
                "f5": r["f5"], "f20": r["f20"], "i5": r["i5"], "i20": r["i20"],
                "pen20": last(sub["pension_amt"], 20), "tru20": last(sub["trust_amt"], 20), "pe20": last(sub["pe_amt"], 20),
                "int20": (r["f20"] + r["i20"]) / tv20 if tv20 else None, "both": both})
        if not rows:
            return {}
        for b in by_sec.values():
            b["stocks"].sort(key=lambda x: -(x["f20"] + x["i20"]))
        secs = sorted((b for b in by_sec.values() if b["n"] >= 2), key=lambda b: -(b["f20"] + b["i20"]))
        return {"n": len(rows), "f5": sum(r["f5"] for r in rows), "f20": sum(r["f20"] for r in rows),
                "i5": sum(r["i5"] for r in rows), "i20": sum(r["i20"] for r in rows),
                "fr_now": fr_now / w_sum if w_sum else None, "fr_chg20": (fr_now - fr_old) / w_sum if w_sum else None,
                "sec_in": [b["sector"] for b in secs if b["f20"] + b["i20"] > 0][:6],
                "sec_out": [b["sector"] for b in reversed(secs) if b["f20"] + b["i20"] < 0][:6],
                "secs": secs}
    kr_mkt = safe(kr_market_flow, {}, "국내 수급 합산") or {}

    principle = ("graham", "munger", "lynch", "oneil")
    write_json(os.path.join(C.DATA_DIR, "gurus.json"), {
        "info": {k: gurus.GURU_INFO[k] for k in principle if k in gurus.GURU_INFO}, "order": list(principle), "screens": screens})
    # ---------- 요약 페이지: 자금흐름 지도 + 레짐 보조지표(달리오 4분면·올웨더·보글·막스 진자·유동성) ----------
    if d["mode"] == "LIVE":
        import data_flows
        flows = safe(data_flows.collect, {}, "자금흐름") or {}
    else:
        import synthetic as S
        flows = S.flows()
    write_json(os.path.join(C.DATA_DIR, "summary.json"), {
        "generated": now_kst().strftime("%Y-%m-%d %H:%M"), "flows": flows, "kr_market": kr_mkt,
        "all_weather": gurus.all_weather(d["etf"], quad), "bogle": gurus.bogle_table(d["etf"]), "top_sectors": sec_rank[:6],
        "dalio": quad, "pendulum": pend, "liquidity": liq, "regime": {"KR": kr_reg["score"], "US": us_reg["score"]}})

    if d.get("kr_company"):
        write_json(os.path.join(C.DATA_DIR, "kr_company.json"), d["kr_company"])
    # ---------- 섹터 탭: 종목 기준 업종 트래커 + 월별 업종 수익률 ----------
    import sectors as SECT
    sect = safe(lambda: SECT.build(ctxs, d, d.get("kr_ind")), None, "섹터 탭")
    sect_extra = []
    if sect:
        sect_extra = sect.pop("_extras", [])
        s_alerts = sect.pop("_alerts", [])
        write_json(os.path.join(C.DATA_DIR, "sectors.json"), sect)
        # Macro Insight 등 다른 페이지용 요약 (종목 목록 없이 업종별 수익률·상태·대표 종목 5개)
        def _breadth(mk):       # 시장 참여율: 20·60·120일선 위 종목 비율 (국내는 우선주·스팩 제외 전 종목)
            import data_kr
            xs = [x for x in sect["stocks"].values() if x["mk"] == mk and x.get("abv")
                  and (mk != "KR" or data_kr._is_common_stock(x.get("name") or "", x["code"]))]
            out = {}
            for i, n in ((2, 20), (3, 60), (4, 120)):
                v = [x["abv"][i] for x in xs if x["abv"][i] is not None]
                out[str(n)] = {"above": sum(v), "total": len(v)}
            return out
        def _slim(mk, g):
            st = [sect["stocks"].get(f"{mk}:{c}") for c in g.get("codes", [])[:5]]
            return {k: g.get(k) for k in ("name", "n", "mcap", "r1", "r5", "r10", "r20", "r60", "r120", "ytd", "label", "top5",
                                          "up20", "near_hi", "tv_chg", "opm", "per", "f20", "i20", "monthly", "pos")} | \
                {"top": [{"code": x["code"], "name": x["name"], "r20": x.get("r20"), "mcap": x.get("mcap")} for x in st if x]}
        # 아침 알림용 한 묶음 (state 에도 저장 → 예약 작업이 저장소에서 바로 읽음)
        def _brief():
            nw = sect.get("news") or {}
            st_ = sect["stocks"]
            def cands(mk, k=10):
                cs = (sect["markets"].get(mk) or {}).get("cands") or []
                out_ = []
                for c in cs[:k]:
                    x = st_.get(f"{mk}:{c['code']}") or {}
                    out_.append({"name": x.get("name"), "code": c["code"], "group": c["group"], "label": c["label"], "full": c.get("full"),
                                 "r20": x.get("r20"), "off_hi": x.get("off_hi"), "tv_chg": x.get("tv_chg"), "align": c.get("align"),
                                 "f5i5": (x.get("f5") or 0) + (x.get("i5") or 0) if mk == "KR" else None})
                return out_
            lead = []
            for mk, M in sect["markets"].items():
                for L in M["levels"]:
                    if L["key"] == "big":
                        continue
                    for g in L["groups"]:
                        if g.get("label") in ("주도 지속", "신규 부상") or (g.get("top5") or 0) >= 3:
                            lead.append({"mk": mk, "level": L["name"], "name": g["name"], "label": g.get("label"), "top5": g.get("top5"),
                                         "r5": g.get("r5"), "r20": g.get("r20"), "ytd": g.get("ytd")})
            lead.sort(key=lambda x: -(x["r20"] or -9))
            return {"asof": sect["asof"], "site": "https://pbhyun.github.io/quant-desk/#sector",
                    "rising": {"day": (sect.get("rising") or {}).get("day"), "hist": (sect.get("rising") or {}).get("hist"),
                               "themes": [{k: t[k] for k in ("name", "reason", "new", "days", "known", "n", "avg", "type")} | {"stocks": t["stocks"][:4]}
                                          for t in (sect.get("rising") or {}).get("themes", [])[:8]],
                               "reg": (sect.get("rising") or {}).get("reg") or []},
                    "news_spike": [{k: x.get(k) for k in ("name", "n", "avg7", "tone")} | {"head": (x["heads"] or [{}])[0].get("title")}
                                   for x in nw.get("themes", []) if x.get("spike")],
                    "news_top": [{k: x.get(k) for k in ("name", "n", "avg7", "tone")} | {"heads": [h["title"] for h in x["heads"][:2]]}
                                 for x in nw.get("themes", [])[:6]],
                    "newkw": [{"kw": k["kw"], "n": k["n"], "days": k.get("days"), "cands": [c["name"] for c in k.get("cands", [])[:5]]}
                              for k in nw.get("newkw", [])[:8]],
                    "cands_kr": cands("KR"), "cands_us": cands("US", 5), "lead": lead[:12],
                    "alerts": [a for a in s_alerts]}
        br = _brief()
        write_json(os.path.join(C.DATA_DIR, "brief.json"), br)
        write_json(os.path.join(C.STATE_DIR, "brief.json"), br)
        write_json(os.path.join(C.DATA_DIR, "sectors_summary.json"), {
            "asof": sect["asof"], "cur": sect["cur"], "src": "Quant Desk 종목 기준 대·소분류",
            "markets": {mk: {"bench": M["bench"], "n": M["n"], "breadth": _breadth(mk),
                             "levels": [{"key": L["key"], "name": L["name"], "src": L.get("src"), "groups": [_slim(mk, g) for g in L["groups"]]}
                                        for L in M["levels"]]} for mk, M in sect["markets"].items()},
            "news": {k: v for k, v in (sect.get("news") or {}).items() if k in ("asof", "themes", "newkw")}})
        if s_alerts:     # 섹터 상태 변화 알림 → 모의매매 알림과 같은 기록·메일 경로
            import notify
            recent = notify.record(s_alerts)
            notify.email(s_alerts, d["mode"])
            ap = os.path.join(C.DATA_DIR, "alerts.json")
            prev_new = (read_json(ap, {}) or {}).get("new", 0)
            write_json(ap, {"recent": recent, "new": prev_new + len(s_alerts)})

    # ---------- 오늘의 브리프 (첫 화면): 한국·미국·일본 한 장 요약 ----------
    if sect:
        import daily_brief
        import data_jp
        if d["mode"] == "LIVE":
            jp = safe(data_jp.collect, {}, "일본 요약") or {}
        else:
            import synthetic as S
            jp = S.jp()
        mc = {**d["macro"], "regime": {"KR": kr_reg, "US": us_reg}, "breadth": breadth, "pendulum": pend, "liquidity": liq}
        dbf = safe(lambda: daily_brief.build(sect, mc, out, com_rows, jp, WARN.msgs, now_kst().strftime("%Y-%m-%d %H:%M"), d["mode"]), None, "오늘의 브리프")
        if dbf:
            write_json(os.path.join(C.DATA_DIR, "daily.json"), dbf)
            # 아침 알림(예약 작업)이 읽는 state/brief.json 에 나라별 한 줄 요약을 함께 넣음
            for p_ in (os.path.join(C.STATE_DIR, "brief.json"), os.path.join(C.DATA_DIR, "brief.json")):
                b_ = read_json(p_, None)
                if b_:
                    write_json(p_, {**b_, "daily": {"asof": dbf["asof"], "lines": dbf["lines"], "fails": dbf["fails"]}})
        mark("오늘의 브리프·일본")

    # ---------- PB 투자 터미널용 요약 (state/ 에 저장 → 저장소에서 바로 읽힘) ----------
    import pb_export
    pbx = safe(lambda: pb_export.build(now_kst().strftime("%Y-%m-%d %H:%M"), out, com_rows, sect), None, "PB 내보내기")
    if pbx:
        write_json(os.path.join(C.STATE_DIR, "pb_export.json"), pbx)
    # 아침 알림에 PB 터미널 신호 한 줄: AI 위원회 '매수' 종목 수·상위 3, 그중 7일 안 실적 발표
    bp = os.path.join(C.STATE_DIR, "brief.json")
    br = read_json(bp, None) if os.path.exists(bp) else None
    if br and com_rows:
        today = now_kst().date()
        buy = sorted([r for r in com_rows if (r.get("verdict") or {}).get("entry") == "매수"],
                     key=lambda r: -((r.get("verdict") or {}).get("entry_score") or 0))
        earn = {}
        for k in ("trend", "value"):
            for r in out.get(k, []):
                if r.get("earnings"):
                    earn[(r["market"], r["code"])] = str(r["earnings"])[:10]
        soon = []
        for r in buy:
            e = earn.get((r["market"], r["code"]))
            try:
                if e and 0 <= (datetime.date.fromisoformat(e) - today).days <= 7:
                    soon.append(f"{r['name']}({e[5:]})")
            except ValueError:
                pass
        br["pb"] = {"buy_kr": sum(r["market"] == "KR" for r in buy), "buy_us": sum(r["market"] == "US" for r in buy),
                    "top": [f"{r['name']}" for r in buy[:3]], "earn_soon": soon[:5]}
        write_json(bp, br)
        write_json(os.path.join(C.DATA_DIR, "brief.json"), br)

    # ---------- 차트 데이터 ----------
    need = {(c["market"], c["code"]) for c in ctxs}  # AI 위원회가 전 종목을 다루므로 전체 차트 생성
    for k in out:
        for r in out[k]:
            need.add((r["market"], r["code"]))
    for k in screens:
        for r in screens[k]:
            need.add((r["market"], r["code"]))
    for g in (d["f13"] or {}).values():
        for h in g.get("holdings", []):
            if h.get("ticker"):
                need.add(("US", h["ticker"]))
    os.makedirs(os.path.join(C.DATA_DIR, "committee"), exist_ok=True)
    for c in sect_extra:
        by_key.setdefault((c["market"], c["code"]), c)
        need.add((c["market"], c["code"]))
        fp = os.path.join(C.DATA_DIR, "committee", f"{c['market']}_{c['code']}.json")
        if not os.path.exists(fp) and c.get("_periods"):      # 섹터 탭 종목 상세의 매출 추이용 (AI 위원회 판단은 없음)
            write_json(fp, {"periods": c["_periods"][:5], "quarters": []})
    n = 0
    for key in need:
        c = by_key.get(key)
        if not c:
            continue
        df = c["df"].tail(C.CHART_DAYS + 120)
        payload = {"code": c["code"], "name": c["name"], "market": c["market"],
                   "poc": safe(lambda: volume_profile_poc(c["df"]), None, "poc"),
                   "bars": [[i.strftime("%Y-%m-%d"), round(r.open, 4), round(r.high, 4), round(r.low, 4), round(r.close, 4), int(r.volume)]
                            for i, r in df[["open", "high", "low", "close", "volume"]].iterrows()]}
        if c["flows"] is not None:
            fl = c["flows"].tail(40)
            g = lambda r, k: (None if k not in fl or pd.isna(r[k]) else float(r[k]))      # KRX 원본에 빈 칸(None)이 섞여 올 수 있음
            # [날짜, 외국인 수량, 기관 수량, 외인보유율, 외국인 금액, 기관 금액, 연기금 금액, 투신 금액, 사모 금액] — 앞 4칸은 기존 형식 유지
            payload["flows"] = [[i.strftime("%Y-%m-%d"), g(r, "foreign"), g(r, "inst"), g(r, "foreign_ratio"), g(r, "foreign_amt"), g(r, "inst_amt"),
                                 g(r, "pension_amt"), g(r, "trust_amt"), g(r, "pe_amt")] for i, r in fl.iterrows()]
        write_json(os.path.join(C.DATA_DIR, "charts", f"{c['market']}_{c['code']}.json"), payload)
        n += 1

    # ---------- 신호 성과 추적 ----------
    sigs = []
    for k in ("trend", "value", "flow"):
        for r in out[k]:
            if r["signal"] == "매수":
                sigs.append({"asof": r.get("asof"), "strategy": k, "market": r["market"], "code": r["code"], "name": r["name"], "entry": r.get("entry"),
                             "stop": r.get("stop"), "target": r.get("target"), "entry_type": r.get("entry_type"), "buy": r["buy"],
                             "exit_mode": r.get("exit_mode", "fixed")})
    for r in screens["oneil"]:
        if r["score"] >= 85:
            sigs.append({"strategy": "oneil", "market": r["market"], "code": r["code"], "name": r["name"], "entry": r.get("entry"),
                         "stop": r.get("stop"), "target": r.get("target"), "entry_type": r.get("entry_type"), "buy": r["score"]})
    px = {(c["market"], c["code"]): c["df"] for c in ctxs}
    sigs = [s for s in sigs if s["market"] not in degraded]
    track = tracker.update(sigs if d["mode"] == "LIVE" or os.environ.get("QD_TRACK_DEMO") else [], px, t0.strftime("%Y-%m-%d"))
    write_json(os.path.join(C.DATA_DIR, "tracker.json"), track)

    meta = {"updated_at": now_kst().strftime("%Y-%m-%d %H:%M"), "started_at": t0.strftime("%Y-%m-%d %H:%M"), "mode": d["mode"],
            "counts": {"KR": sum(c["market"] == "KR" for c in ctxs), "US": sum(c["market"] == "US" for c in ctxs),
                       "charts": n, **{k: len(v) for k, v in out.items()}},
            "warnings": WARN.msgs[:60], "n_warnings": sum(g["n"] for g in WARN.groups.values()), "coverage": cov, "degraded": degraded}
    write_json(os.path.join(C.DATA_DIR, "meta.json"), meta)
    log.info("빌드 완료: %s", meta["counts"])


if __name__ == "__main__":
    # 어떤 오류가 나도 state/last_run.json 에 기록하고 정상 종료 → 다음 단계(state 커밋·페이지 게시)가 계속 진행되어
    # 저장소만 보고도 원인을 진단할 수 있게 함
    import time
    import traceback
    t_start = time.time()
    status = {"started": now_kst().strftime("%Y-%m-%d %H:%M:%S"), "mode": "DEMO" if C.OFFLINE else "LIVE"}
    try:
        build()
        status.update(ok=True)
    except BaseException as e:  # noqa
        status.update(ok=False, error=f"{type(e).__name__}: {e}", traceback=traceback.format_exc()[-6000:])
        log.error("빌드 실패: %s", status["error"])
        if not os.path.exists(os.path.join(C.DATA_DIR, "meta.json")):
            write_json(os.path.join(C.DATA_DIR, "meta.json"), {"updated_at": now_kst().strftime("%Y-%m-%d %H:%M"), "mode": "ERROR",
                                                              "warnings": [status["error"]], "n_warnings": 1, "counts": {}})
    status.update(finished=now_kst().strftime("%Y-%m-%d %H:%M:%S"), seconds=round(time.time() - t_start),
                  warnings=WARN.msgs, n_warnings=sum(g["n"] for g in WARN.groups.values()))
    mark("마무리(백테스트 포함)")
    status["timings_min"] = TIMES
    write_json(os.path.join(C.STATE_DIR, "last_run.json"), status)
