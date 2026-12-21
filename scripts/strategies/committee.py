"""AI 직원 위원회 — 버핏·멍거·그레이엄·린치·드러켄밀러 5인의 판단 규칙.

구조는 virattt/ai-hedge-fund (MIT License, (c) 2024 Virat Singh) 를 따름:
  재무 스냅샷(최소 4개 기간) → 5명이 각자 사자/팔자/중립 + 확신도(0~100) + 근거
  → 전략별 가중 블렌드(딥밸류·펀더멘털 롱숏·인플렉션) → 목표 비중 → 종목당 25% 한도.
원 저장소는 LLM 이 페르소나 체크리스트로 판단하지만, 여기서는 같은 체크리스트를
숫자 규칙으로 옮겨 무료·재현 가능하게 계산한다 (ANTHROPIC_API_KEY 가 있으면 llm_committee 가 덮어씀).
각 판단에는 '무엇이 바뀌면 의견이 바뀌는지(뒤집힘 조건)'를 숫자로 붙인다."""
import math
import re

import numpy as np

AGENTS = {
    "buffett": {"name": "워렌 버핏", "approach": "long_only", "horizon": "1년+",
                "role": "사업가의 눈: 해자·자본배분·재무체력·적정가"},
    "munger": {"name": "찰리 멍거", "approach": "long_only", "horizon": "1년+",
               "role": "뒤집어 생각하기: 실패 요인부터, 애매하면 '너무 어려움' 더미"},
    "graham": {"name": "벤저민 그레이엄", "approach": "long_only", "horizon": "1년+",
               "role": "방어적 투자자: 안전마진·재무건전성·이익 안정성"},
    "lynch": {"name": "피터 린치", "approach": "long_only", "horizon": "1년+",
              "role": "분류 + PEG: 보이는 이익성장을 싸게 사기"},
    "druckenmiller": {"name": "스탠리 드러켄밀러", "approach": "long_short", "horizon": "6개월",
                      "role": "변곡점: 최근 기간의 가속·감속, 비대칭일 때만 크게"},
}
STRATEGIES = {
    "deep_value": {"name": "딥 밸류", "weights": {"graham": 2.0, "buffett": 1.0, "munger": 1.0}, "mode": "long_only",
                   "desc": "그레이엄 2배 + 버핏·멍거 1배. 안전마진 있는 우량주, 롱 온리"},
    "fundamental_ls": {"name": "펀더멘털 롱숏", "weights": {a: 1.0 for a in AGENTS}, "mode": "dollar_neutral",
                       "desc": "5명 동일 가중. 숏(회피)은 드러켄밀러의 매도 의견이 있어야 성립, 롱·숏 금액 동일"},
    "inflections": {"name": "인플렉션", "weights": {"druckenmiller": 1.0, "lynch": 1.0}, "mode": "long_short",
                    "desc": "드러켄밀러 + 린치. 펀더멘털 가속·감속을 멀티플보다 먼저 포착"},
}
MAX_POSITION = 0.25
MIN_PERIODS = 4
SIGN = {"bullish": 1, "bearish": -1, "neutral": 0}
LABEL = {"bullish": "사자", "bearish": "팔자", "neutral": "중립"}


# ------------------------------------------------------------------ 스냅샷
def _f(x):
    try:
        x = float(x)
        return x if math.isfinite(x) else None
    except Exception:
        return None


def _vals(periods, k):
    return [_f(p.get(k)) for p in periods]


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return float(np.mean(xs)) if xs else None


def _cagr(new, old, n):
    if new is None or old is None or old <= 0 or new <= 0 or n <= 0:
        return None
    return (new / old) ** (1 / n) - 1


def _mgap(a, b):
    """두 기간 끝(YYYY-MM) 사이 개월 수 (a 가 더 최근)."""
    try:
        return (int(a[:4]) - int(b[:4])) * 12 + int(a[5:7]) - int(b[5:7])
    except Exception:
        return 12


def _dedupe(periods):
    """기간 간격이 6개월 미만이면(예: TTM 2026.12 vs 결산 2026.09, 또는 결산 직후 같은 시점) 최신 것만 남긴다.
    3개월 간격 비교를 연율화하면 잡음이 4배로 커져 '가짜 가속·감속'이 생기기 때문."""
    out = []
    for p in periods:
        if out and out[-1].get("end") and p.get("end") and _mgap(out[-1]["end"], p["end"]) < 6:
            continue
        out.append(p)
    return out


def _g(new, old, months):
    """연율 성장률. 간격이 12개월이 아니어도(TTM↔연간) 비교 가능하게."""
    if new is None or old is None or old <= 0 or new <= 0 or months < 3:
        return None
    return (new / old) ** (12 / months) - 1


def _known_all_pos(xs, need=3):
    """값이 3개 이상 있을 때만 '전 기간 +' 판정. 비어 있는 값은 적자로 보지 않는다 (None = 판단 불가)."""
    k = [x for x in xs if x is not None]
    return all(x > 0 for x in k) if len(k) >= need else None


def snapshot(periods: list[dict], price: float, market: str, is_fin: bool = False) -> dict:
    p = _dedupe(periods)
    ends = [q.get("end") for q in p]
    gap = lambda i, j: _mgap(ends[i], ends[j]) if ends[i] and ends[j] else 12 * (j - i)
    eps, bvps, roe, opm = _vals(p, "eps"), _vals(p, "bvps"), _vals(p, "roe"), _vals(p, "op_margin")
    de, fcf, gm = _vals(p, "de"), _vals(p, "fcfps"), _vals(p, "gross_margin")
    rv = _vals(p, "revenue")
    # 매출 성장률은 중복 제거 후 다시 계산 (간격 기준 연율)
    rg = [(_g(rv[k], rv[k + 1], gap(k, k + 1)) if k + 1 < len(rv) else None) for k in range(len(rv))]
    nde = next((x for x in _vals(p, "net_debt_ebitda") if x is not None), None)
    last = len(p) - 1
    e0 = eps[0] if eps else None
    years = gap(0, last) / 12 if last > 0 else 0
    # 주당 FCF 성장 (자사주 매입 기업은 BPS 가 줄어 품질을 과소평가하므로 대체 지표로 사용)
    fi = [i for i, x in enumerate(fcf) if x is not None and x > 0]
    fcf_cagr = _g(fcf[fi[0]], fcf[fi[-1]], gap(fi[0], fi[-1])) if len(fi) >= 2 and gap(fi[0], fi[-1]) >= 12 else None
    s = {
        "market": market, "n": len(p), "price": price,
        "e0_missing": e0 is None,
        "pe": price / e0 if e0 and e0 > 0 else None,
        "pb": price / bvps[0] if bvps and bvps[0] and bvps[0] > 0 else None,
        "eps": eps, "roe": roe, "opm": opm, "de": de, "rg": rg, "fcf": fcf, "gm": gm, "nde": nde,
        "roe_avg": _avg(roe), "roe_min": min([x for x in roe if x is not None], default=None),
        "opm_trend": (opm[0] - opm[-1]) if opm and opm[0] is not None and opm[-1] is not None else None,
        "opm_recent": (opm[0] - opm[1]) if len(opm) > 1 and opm[0] is not None and opm[1] is not None else None,
        "gm_trend": (gm[0] - gm[-1]) if gm and gm[0] is not None and gm[-1] is not None else None,
        "de0": de[0] if de else None,
        "de_trend": (de[0] - de[-1]) if de and de[0] is not None and de[-1] is not None else None,
        "cr0": _f(p[0].get("current_ratio")),
        "bvps_cagr": _g(bvps[0], bvps[-1], gap(0, last)) if bvps and last else None,
        "fcf_cagr": fcf_cagr,
        "eps_cagr": _g(eps[0], eps[-1], gap(0, last)) if eps and last else None,
        "eps_yoy": _g(eps[0], eps[1], gap(0, 1)) if len(eps) > 1 else None,
        "eps_yoy_prev": _g(eps[1], eps[2], gap(1, 2)) if len(eps) > 2 else None,
        "eps_all_pos": _known_all_pos(eps),
        "eps_any_neg": any(x is not None and x <= 0 for x in eps),
        "eps_known": sum(x is not None for x in eps),
        "fcf_all_pos": _known_all_pos(fcf),
        "rg0": rg[0] if rg else None,
        "rg_old": _avg(rg[1:]) if len(rg) > 1 else None,
        "years": years,
        # 국내 '부채비율'은 총부채/자본, 미국 D/E 는 총차입금/자본 → 기준을 다르게
        "lev_ok": 0.5 if market == "US" else 1.0, "lev_bad": 1.5 if market == "US" else 2.0,
        # 미국·DART 는 유동비율, 네이버 폴백은 당좌비율 → 기준 완화
        "cr_ok": 1.0 if market == "US" else (1.5 if p[0].get("source") == "DART" else 1.0),
        "source": p[0].get("source", "Yahoo" if market == "US" else "네이버"),
        "eps_est": any(q.get("eps_est") for q in p),
    }
    if is_fin:  # 은행·보험·증권은 부채가 영업자산 → 부채·유동성 기준 제외
        s.update(de0=None, de_trend=None, cr0=None, nde=None)
    s["is_fin"] = is_fin
    swings = [abs(eps[i] / eps[i + 1] - 1) for i in range(len(eps) - 1)
              if eps[i] is not None and eps[i + 1] and eps[i + 1] > 0]
    s["eps_max_swing"] = max(swings) if swings else None
    # 레버리지 판정: 순차입금/EBITDA 가 있으면 그것으로 (자사주로 자본이 줄어든 회사의 D/E 왜곡 방지)
    if s["nde"] is not None:
        s["lev_txt"] = f"순차입금/EBITDA {s['nde']:.1f}배"
        s["lev_good"], s["lev_terrible"] = s["nde"] <= 2.0, s["nde"] > 3.5
    elif s["de0"] is not None:
        s["lev_txt"] = f"{s['de0']:.2f}배"
        s["lev_good"], s["lev_terrible"] = s["de0"] <= s["lev_ok"], s["de0"] > s["lev_bad"]
    else:
        s["lev_txt"], s["lev_good"], s["lev_terrible"] = "-", None, False
    return s


def _abstain(reason):
    return {"signal": "neutral", "label": "기권", "confidence": 0, "value": 0.0, "hold_value": 0.0, "kind": None,
            "reasons": [reason], "flips": ["자료가 채워지면 판단"], "checks": [], "abstained": True}


def pct(x, d=0):
    return "-" if x is None else f"{x * 100:+.{d}f}%"


def pp(x):
    return "-" if x is None else f"{x * 100:.1f}%"


def _out(signal, conf, reasons, flips, checks, kind=None):
    """kind: 약세의 성격 — 'price'(좋은 회사지만 지금 가격이 비쌈: 신규 매수만 보류) / 'fund'(펀더멘털 훼손: 보유도 매도)."""
    conf = float(np.clip(conf, 5, 98))
    v = SIGN[signal] * conf / 100
    label = "비쌈" if signal == "bearish" and kind == "price" else LABEL[signal]
    return {"signal": signal, "label": label, "confidence": round(conf), "kind": kind if signal == "bearish" else None,
            "value": v, "hold_value": 0.0 if (signal == "bearish" and kind == "price") else v,
            "reasons": reasons, "flips": flips, "checks": checks, "abstained": False}


def _chk(label, ok, value):
    return {"label": label, "ok": None if ok is None else bool(ok), "value": value}


def P(s, x):
    if x is None or not math.isfinite(x):
        return "-"
    return f"${x:,.2f}" if s["market"] == "US" else f"{x:,.0f}원"


def _price_at(pe_target, s):
    """보정 PER 이 pe_target 이 되는 주가 (보정 계수 pe_k 를 되돌려 원 PER 로 환산)."""
    e = s["eps"][0]
    return pe_target / (s.get("pe_k") or 1.0) * e if e and e > 0 else None


# ------------------------------------------------------------------ 5인
def _growth_chk(s, th):
    """주당 가치 복리 성장: 주당 FCF 성장이 있으면 그것(자사주 기업 공정), 없으면 BPS."""
    if s["fcf_cagr"] is not None:
        return _chk(f"주당 FCF 연 {th * 100:.0f}%+ 성장", s["fcf_cagr"] >= th, pct(s["fcf_cagr"], 1))
    return _chk(f"BPS 연 {th * 100:.0f}%+ 복리", None if s["bvps_cagr"] is None else s["bvps_cagr"] >= th, pct(s["bvps_cagr"], 1))


def buffett(s):
    if s["e0_missing"]:
        return _abstain("최신 EPS 자료 없음 — 가격 판단 불가 (적자 아님)")
    pe = s["pe"]
    ck = [_chk("ROE 평균 ≥15%", s["roe_avg"] is not None and s["roe_avg"] >= 0.15, pp(s["roe_avg"])),
          _chk("ROE 최저 ≥12% (지속성)", s["roe_min"] is not None and s["roe_min"] >= 0.12, pp(s["roe_min"])),
          _chk("영업이익률 유지/개선", None if s["opm_trend"] is None else s["opm_trend"] >= -0.02, pct(s["opm_trend"], 1) + "p"),
          _growth_chk(s, 0.07),
          _chk("잉여현금흐름 꾸준히 +", s["fcf_all_pos"], "-" if s["fcf_all_pos"] is None else ("전 기간 +" if s["fcf_all_pos"] else "적자 기간 있음")),
          _chk("부채 적정", s["lev_good"], s["lev_txt"]),
          _chk("유동성 양호", None if s["cr0"] is None else s["cr0"] >= s["cr_ok"], f"{s['cr0']:.2f}" if s["cr0"] is not None else "-"),
          _chk("이익 꾸준(전 기간 흑자)", s["eps_all_pos"], "-" if s["eps_all_pos"] is None else ("흑자" if s["eps_all_pos"] else "적자 기간 있음"))]
    av = [c for c in ck if c["ok"] is not None]
    q = sum(c["ok"] for c in av) / len(av) if av else 0
    good = [c["label"] for c in av if c["ok"]]
    bad = [c["label"] for c in av if not c["ok"]]
    pe_txt = f"PER {pe:.1f}" if pe else "적자(PER 산출 불가)"
    reasons = [f"품질 체크 {len(good)}/{len(av)} 통과" + (f" — 강점: {', '.join(good[:3])}" if good else ""),
               f"가격: {pe_txt}" + ("" if not bad else f" / 약점: {', '.join(bad[:3])}")]
    flips = []
    kind = "price"
    if not pe or s["eps_any_neg"] or pe > 50 or q <= 0.4:
        kind = "fund" if (not pe or s["eps_any_neg"] or q <= 0.4) else "price"
        sig, conf = "bearish", 55 + 35 * (0.6 - min(q, 0.6)) / 0.6 + (10 if pe and pe > 50 else 0)
        if q <= 0.4: flips.append(f"품질 체크를 {math.ceil(len(av) * 0.75)}개 이상 통과해야 매수 검토 (현재 {len(good)}개)")
        if pe and pe > 50: flips.append(f"PER 25 이하 = 주가 {P(s, _price_at(25, s))} 이하일 때 가격 기준 통과")
    elif q >= 0.75 and pe <= 25:
        sig, conf = "bullish", 60 + 30 * (q - 0.75) / 0.25 + (8 if pe <= 15 else 0)
        flips.append(f"PER 25 초과(주가 {P(s, _price_at(25, s))} 이상) 또는 ROE 평균 15% 하회 시 중립")
    elif q >= 0.75:
        sig, conf = "neutral", 55
        reasons.append("훌륭한 사업이지만 가격이 과함 — 좋은 회사를 적정가에")
        flips.append(f"주가 {P(s, _price_at(25, s))} 이하(PER 25)로 내려오면 사자")
    else:
        sig, conf = "neutral", 35 + 20 * q
        flips.append(f"품질 체크 {math.ceil(len(av) * 0.75)}개 이상 통과 + PER 25 이하면 사자 (현재 {len(good)}개 통과)")
    return _out(sig, conf, reasons, flips, ck, kind)


def munger(s):
    if s["e0_missing"]:
        return _abstain("최신 EPS 자료 없음 — 가격 판단 불가 (적자 아님)")
    pe = s["pe"]
    flags = []
    if s["opm_trend"] is not None and s["opm_trend"] < -0.03: flags.append(f"영업이익률 악화 {pct(s['opm_trend'], 1)}p")
    if s["nde"] is not None:
        if s["nde"] > 3.0: flags.append(f"순차입금/EBITDA {s['nde']:.1f}배")
    elif s["de_trend"] is not None and s["de_trend"] > (0.3 if s["market"] == "US" else 0.5): flags.append(f"레버리지 증가 +{s['de_trend']:.2f}배")
    if s["roe"] and s["roe"][0] is not None and s["roe_avg"] is not None and s["roe"][0] < s["roe_avg"] - 0.05 \
            and s["roe"][0] < s["roe_avg"] * 0.8:   # 상대적으로도 20% 넘게 하락해야 (ROE 100%+ 자사주 기업의 미세 변동 제외)
        flags.append(f"ROE 하락 (최근 {pp(s['roe'][0])} vs 평균 {pp(s['roe_avg'])})")
    if s["fcf_all_pos"] is False: flags.append("잉여현금흐름 적자 기간")
    if s["eps_any_neg"]: flags.append("적자 기간")
    ck = [_chk("ROE 전 기간 ≥15%", s["roe_min"] is not None and s["roe_min"] >= 0.15, pp(s["roe_min"])),
          _growth_chk(s, 0.08),
          _chk("현금흐름 진짜이고 성장", (lambda k: (k[0] > k[-1] > 0) if len(k) >= 2 else None)([x for x in s["fcf"] if x is not None])
               if s["fcf_all_pos"] else (None if s["fcf_all_pos"] is None else False),
               "-" if s["fcf_all_pos"] is None else "확인"),
          _chk("실패 요인(빨간불) 없음", not flags, f"{len(flags)}개"),
          _chk("가격이 어리석지 않음 (PER ≤25)", pe is not None and pe <= 25, f"{pe:.1f}" if pe else "적자")]
    q = [c for c in ck[:3] if c["ok"] is not None]
    quality = all(c["ok"] for c in q) if q else False
    reasons = ["뒤집어 보면: " + ("; ".join(flags) if flags else "뚜렷한 실패 요인 없음"),
               "품질: " + ("일관되게 높은 자본수익률" if quality else f"ROE 최저 {pp(s['roe_min'])}, BPS 성장 {pct(s['bvps_cagr'], 1)} — 한결같지 않음")]
    flips = []
    kind = None
    if len(flags) >= 2 or (s["roe_avg"] is not None and s["roe_avg"] < 0.08) or (pe and pe > 50):
        kind = "fund" if (len(flags) >= 2 or (s["roe_avg"] is not None and s["roe_avg"] < 0.08)) else "price"
        sig, conf = "bearish", 60 + 8 * min(len(flags), 3) + (10 if pe and pe > 50 else 0)
        flips.append("빨간불이 1개 이하로 줄고 ROE 평균 8% 이상이어야 중립 검토")
    elif quality and not flags and pe is not None and pe <= (30 if (s["eps_cagr"] or 0) > 0.15 else 25):
        sig, conf = "bullish", 72 + (12 if pe <= 18 else 0)
        flips.append("빨간불 1개라도 생기면(마진 −3%p, 레버리지 상승, ROE 급락) 중립")
    else:
        sig, conf = "neutral", 35
        reasons.append("너무 어려움 더미 — 대부분은 여기에 속한다")
        if quality and pe and pe > 25: flips.append(f"주가 {P(s, _price_at(25, s))} 이하(PER 25)면 사자")
        elif not quality: flips.append("ROE 전 기간 15% 이상 + BPS 8% 복리 성장이 확인돼야 사자")
        if flags: flips.append(f"빨간불 해소 필요: {', '.join(flags)}")
    return _out(sig, conf, reasons, flips, ck, kind)


def graham(s):
    if s["e0_missing"]:
        return _abstain("최신 EPS 자료 없음 — 가격 판단 불가 (적자 아님)")
    pe, pb = s["pe"], s["pb"]
    e0 = s["eps"][0]
    b0 = s["price"] / pb if pb else None
    gn = math.sqrt(22.5 * e0 * b0) if e0 and b0 and e0 > 0 and b0 > 0 else None
    mos = gn / s["price"] - 1 if gn else None
    strong_bs = (s["cr0"] is None or s["cr0"] >= s["cr_ok"]) and (bool(s["lev_good"]) or s["is_fin"])
    stable = None if s["eps_all_pos"] is None else (s["eps_all_pos"] and (s["eps_max_swing"] is None or s["eps_max_swing"] <= 0.5))
    ck = [_chk("PER ≤15", pe is not None and pe <= 15, f"{pe:.1f}" if pe else "적자"),
          _chk("PBR ≤1.5", pb is not None and pb <= 1.5, f"{pb:.2f}" if pb else "-"),
          _chk("PER×PBR ≤22.5", pe is not None and pb is not None and pe * pb <= 22.5, f"{pe * pb:.1f}" if pe and pb else "-"),
          _chk("유동비율 충분", None if s["cr0"] is None else s["cr0"] >= s["cr_ok"], f"{s['cr0']:.2f}" if s["cr0"] is not None else "-"),
          _chk("부채 적정", s["lev_good"], s["lev_txt"]),
          _chk("전 기간 흑자·급변 없음", stable, f"최대 변동 {pct(s['eps_max_swing'])}" if s["eps_max_swing"] is not None else "-")]
    reasons = [f"그레이엄 넘버 {P(s, gn)} vs 주가 {P(s, s['price'])} → 안전마진 {pct(mos)}" if gn else "적자 또는 자본잠식 — 그레이엄 넘버 산출 불가",
               "재무: " + ("견실" if strong_bs else "약함") + " / 이익: " + ("판단 불가" if stable is None else "안정" if stable else "불안정")]
    flips = []
    kind = None
    if (pe is None) or s["eps_any_neg"] or (pe and pe > 25) or s["lev_terrible"]:
        sig = "bearish"
        kind = "fund" if (pe is None or s["eps_any_neg"] or s["lev_terrible"]) else "price"
        conf = 60 + (15 if pe and pe > 40 else 0) + (10 if s["eps_any_neg"] else 0)
        reasons.append("고평가 자체가 약세 근거 — 성장 기대에 값을 치르지 않는다")
        if gn: flips.append(f"주가가 {P(s, gn)}(그레이엄 넘버) 이하로 내려오면 사자 검토, {P(s, _price_at(20, s))}(PER 20) 이하면 중립")
    elif gn and mos >= 0 and strong_bs and stable is not False:
        sig, conf = "bullish", 60 + 30 * min(mos, 0.5) / 0.5
        flips.append(f"주가 {P(s, gn)} 초과(안전마진 소멸) 또는 부채·유동성 기준 이탈 시 중립")
    else:
        sig, conf = "neutral", 45
        reasons.append("건전한 기업이나 안전마진 부족")
        if gn and mos < 0: flips.append(f"주가 {P(s, gn)} 이하(현재가 대비 {pct(mos)})면 사자")
        if not strong_bs: flips.append(f"부채 기준·유동성 {s['cr_ok']} 이상 회복 필요")
    return _out(sig, conf, reasons, flips, ck, kind)


def lynch(s):
    if s["e0_missing"] or s["eps_known"] < 2:
        return _abstain("EPS 기간 자료 부족 — 성장률·PEG 산출 불가 (역성장 아님)")
    pe = s["pe"]
    g = s["eps_cagr"] if s["eps_cagr"] is not None else s["eps_yoy"]
    if s["eps"] and len(s["eps"]) > 1 and s["eps"][0] and s["eps"][0] > 0 and s["eps"][-1] is not None and s["eps"][-1] <= 0:
        cat = "회생주"
    elif g is None:
        cat = "판단 불가"
    elif g < 0:
        cat = "역성장"
    else:
        cat = "고성장주" if g >= 0.2 else "대형우량주" if g >= 0.1 else "저성장주"
    peg = pe / (g * 100) if pe and g and g > 0 else None
    e0 = s["eps"][0] if s["eps"] and s["eps"][0] and s["eps"][0] > 0 else None
    at_peg = lambda k: k * g * 100 * e0 if (g and g > 0 and e0) else None
    story = (s["rg0"] or 0) > 0 and (s["eps_yoy"] or 0) > 0 and (s["opm_trend"] is None or s["opm_trend"] >= -0.01)
    decel = s["eps_yoy"] is not None and s["eps_yoy_prev"] is not None and s["eps_yoy"] < s["eps_yoy_prev"] - 0.1
    bs_ok = bool(s["lev_good"]) or s["is_fin"]
    ck = [_chk("PEG ≤1", peg is not None and peg <= 1, f"{peg:.2f}" if peg else "-"),
          _chk("이익성장 확인(≥10%)", g is not None and g >= 0.1, pct(g)),
          _chk("매출→이익 스토리 일관(마진 유지)", story, f"매출 {pct(s['rg0'])}, EPS {pct(s['eps_yoy'])}, 마진 {pct(s['opm_trend'], 1)}p"),
          _chk("성장 감속 아님", not decel, f"EPS {pct(s['eps_yoy_prev'])}→{pct(s['eps_yoy'])}"),
          _chk("부채 적음", None if s["is_fin"] or s["lev_good"] is None else bs_ok, s["lev_txt"])]
    reasons = [f"분류: {cat} (EPS 연 {pct(g)})", f"PEG {peg:.2f}" if peg else "PEG 산출 불가 (적자 또는 역성장)"]
    flips = []
    if (peg and peg > 2 and decel) or (cat == "역성장" and pe and pe > 20):
        sig, conf = "bearish", 65 + (10 if decel else 0)
        reasons.append("식어가는 숫자에 비싼 이야기 값 — 돈을 잃는 전형")
        if g and g > 0: flips.append(f"PEG 1.5 이하 = 주가 {P(s, at_peg(1.5))} 이하면 중립")
    elif peg and peg <= 1 and g >= 0.1 and story and not s["lev_terrible"]:
        sig, conf = "bullish", 70 + 20 * (1 - peg) + (5 if bs_ok else 0)
        flips.append(f"PEG 1 초과 = 주가 {P(s, at_peg(1))} 이상이거나 EPS 성장 10% 하회 시 중립")
    elif peg and peg <= 1.3 and story:
        sig, conf = "bullish", 60
        flips.append(f"PEG 1.3 초과(주가 {P(s, at_peg(1.3))} 이상) 시 중립")
    else:
        sig, conf = "neutral", 40
        reasons.append("좋은 회사일 수 있으나 이미 값이 다 반영됐거나 이야기가 불분명")
        if g and g > 0: flips.append(f"주가 {P(s, at_peg(1))} 이하(PEG 1)면 사자")
        else: flips.append("EPS 성장률이 10% 이상으로 돌아서야 판단 가능")
    return _out(sig, conf, reasons, flips, ck, "fund")


def druckenmiller(s):
    pe = s["pe"]
    acc, dec, notes = 0, 0, []
    if s["rg0"] is not None and s["rg_old"] is not None:
        d = s["rg0"] - s["rg_old"]
        notes.append(f"매출성장 {pct(s['rg_old'])}→{pct(s['rg0'])}")
        acc += d > 0.03; dec += d < -0.03
    if s["opm_recent"] is not None:
        notes.append(f"영업이익률 최근 {pct(s['opm_recent'], 1)}p")
        acc += s["opm_recent"] > 0.01; dec += s["opm_recent"] < -0.01
    if s["eps_yoy"] is not None and s["eps_yoy_prev"] is not None:
        notes.append(f"EPS 증가율 {pct(s['eps_yoy_prev'])}→{pct(s['eps_yoy'])}")
        acc += s["eps_yoy"] > s["eps_yoy_prev"] + 0.05; dec += s["eps_yoy"] < s["eps_yoy_prev"] - 0.05
    lev_bad = bool(s["lev_terrible"])
    ck = [_chk("매출 가속", None if s["rg0"] is None or s["rg_old"] is None else s["rg0"] - s["rg_old"] > 0.03, notes[0] if notes else "-"),
          _chk("마진 상향 변곡", None if s["opm_recent"] is None else s["opm_recent"] > 0.01, pct(s["opm_recent"], 1) + "p"),
          _chk("EPS 모멘텀 강화", None if s["eps_yoy"] is None or s["eps_yoy_prev"] is None else s["eps_yoy"] > s["eps_yoy_prev"] + 0.05,
               f"{pct(s['eps_yoy_prev'])}→{pct(s['eps_yoy'])}"),
          _chk("레버리지 위험 없음", None if s["lev_good"] is None else not lev_bad, s["lev_txt"]),
          _chk("가격이 극단적이지 않음 (PER<60)", pe is not None and pe < 60, f"{pe:.1f}" if pe else "적자")]
    reasons = ["궤적: " + (", ".join(notes) if notes else "비교 가능한 최근 기간 부족"),
               f"가속 {acc}개 / 감속 {dec}개" + (" — 감속 + 레버리지는 계좌가 터지는 조합" if dec >= 2 and lev_bad else "")]
    flips = []
    if dec >= 2:
        sig, conf = "bearish", 60 + 10 * (dec - 2) + (15 if lev_bad else 0) + (5 if pe and pe > 30 else 0)
        flips.append("매출·마진·EPS 중 2개 이상이 다시 가속하면 중립 이상")
    elif acc >= 2 and dec == 0 and pe is not None and pe < 60 and not lev_bad:
        sig, conf = "bullish", 62 + 12 * (acc - 2) + (8 if pe < 25 else 0)
        flips.append("다음 실적에서 가속 지표가 1개 이하로 줄면 중립 — 평범하면 포지션은 0")
    else:
        sig, conf = "neutral", 35
        reasons.append("뚜렷한 변곡 없음 — 평범한 셋업이면 정답은 '안 하기'")
        flips.append("매출·마진·EPS 중 2개 이상 가속(감속 0개)이면 사자, 2개 이상 감속이면 팔자")
    return _out(sig, conf, reasons, flips, ck, "fund")


FUNCS = {"buffett": buffett, "munger": munger, "graham": graham, "lynch": lynch, "druckenmiller": druckenmiller}


FIN_WORDS = ("금융", "은행", "증권", "보험", "화재", "생명", "캐피탈", "카드", "투자", "지주", "Bank", "Financial", "Insurance")


def is_financial(name: str = "", sector: str = "") -> bool:
    if sector and (sector in ("Financials", "Financial Services") or any(k in sector for k in ("은행", "증권", "보험", "금융"))):
        return True
    return any(w in (name or "") for w in FIN_WORDS[:9])


def evaluate(periods: list[dict] | None, price: float, market: str, is_fin: bool = False,
             fund: dict | None = None) -> tuple[dict, dict | None]:
    """fund 에 업종 보정 계수(pe_k·pb_k)가 있으면 PER·PBR 기준을 '업종 보정치'로 판단:
    보정 PER = 원 PER × (시장 중앙 PER ÷ 업종 중앙 PER). 예) 은행 PER 6, 업종 5, 시장 12 → 보정 14.4 / 반도체 PER 20, 업종 25 → 9.6"""
    if not periods or len(periods) < MIN_PERIODS:
        reason = f"자료 부족 ({len(periods or [])}개 기간 < {MIN_PERIODS})"
        return {a: _abstain(reason) for a in AGENTS}, None
    s = snapshot(periods, price, market, is_fin)
    fund = fund or {}
    k, kb = fund.get("pe_k") or 1.0, fund.get("pb_k") or 1.0
    s["pe_raw"], s["pb_raw"], s["pe_k"], s["pb_k"] = s["pe"], s["pb"], k, kb
    if s["pe"] is not None:
        s["pe"] = s["pe"] * k
    if s["pb"] is not None:
        s["pb"] = s["pb"] * kb
    note = None
    if abs(k - 1) > 0.05 and s["pe_raw"]:
        note = (f"PER·PBR은 업종 보정치로 판단: 원 PER {s['pe_raw']:.1f} → 보정 {s['pe']:.1f} "
                f"(업종 중앙 {fund.get('sec_per') or 0:.1f} · 시장 중앙 {fund.get('mkt_per') or 0:.1f})")
    out = {}
    for a, fn in FUNCS.items():
        try:
            out[a] = fn(s)
            if is_fin:
                out[a]["reasons"].append("금융업: 부채·유동성 기준은 적용하지 않음")
            if note:
                out[a]["reasons"].append(note)
        except Exception as e:  # 개별 직원 오류는 기권 처리
            out[a] = _abstain(f"계산 오류: {e}")
    return out, s


# 점수표 기반 가중치 (원 저장소 AllocationPolicy): weight = 기본 × clip(1 + slope × t, floor, cap)
ALLOC = {"min_evidence": 20, "slope": 0.15, "floor": 0.6, "cap": 1.5}   # 2026-12: 한 직원이 전략을 지배하지 않게 범위 축소(기존 0.25~2.0)


def multiplier(t_stat, n_dates) -> float:
    if t_stat is None or n_dates < ALLOC["min_evidence"]:
        return 1.0
    return float(min(ALLOC["cap"], max(ALLOC["floor"], 1 + ALLOC["slope"] * t_stat)))


def spearman(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 3 or x.std() == 0 or y.std() == 0:
        return None
    rx = _avg_rank(x); ry = _avg_rank(y)
    dx, dy = rx - rx.mean(), ry - ry.mean()
    den = math.sqrt(float((dx * dx).sum()) * float((dy * dy).sum()))
    return float((dx * dy).sum() / den) if den else None


def _avg_rank(v):
    _, inv, cnt = np.unique(v, return_inverse=True, return_counts=True)
    last = np.cumsum(cnt)
    return (last - (cnt - 1) / 2)[inv]


def ic_stats(ics: list) -> tuple:
    """날짜별 IC 목록 → (평균, t값, 날짜 수)."""
    ics = [x for x in ics if x is not None]
    if len(ics) < 2:
        return (float(np.mean(ics)) if ics else None), None, len(ics)
    m, s = float(np.mean(ics)), float(np.std(ics, ddof=1))
    return m, (m / s * math.sqrt(len(ics)) if s else None), len(ics)


# ------------------------------------------------------------------ 거장 의견 가중치 (12/21, BruceLanLan/augur 방식)
# 최종 가중치 = 기본 × 성적표 배수(위 ALLOC) × 자료 충분도 배수 × 업종 적합도 배수 × 실제 13F 근거 배수 → FIT_RANGE 로 자름.
#  - 자료 충분도: 그 직원 체크리스트 중 값이 있는 항목 비율 c → 0.7 + 0.3 × c  (자료가 비면 목소리를 줄임)
#  - 업종 적합도: 아래 표 (각 거장이 실제로 잘 다뤘다고 알려진 업종을 높게 — Claude의 의견으로 정한 초기값, 직접 고쳐도 됨)
#  - 실제 13F 근거(미국만): 버핏=버크셔, 드러켄밀러=듀케인 13F. 그 종목을 실제로 보유 ×1.10, 같은 업종 비중 15%+ ×1.05,
#    상위 보유 비중이 큰데 그 업종이 0% ×0.95. 13F 분기 수가 적으면(4분기 미만) 효과를 비례해 줄임.
FIT_RANGE = (0.4, 2.0)
SECTOR_CATS = [   # (분류, 키워드) — 위에서부터 먼저 맞는 것. 영문=Yahoo·GICS, 국문=KRX·DART(KSIC)
    ("reit", ["real estate", "부동산", "리츠"]),
    ("fin", ["financial", "finance", "은행", "증권", "보험", "금융"]),
    ("health", ["health", "제약", "바이오", "의약", "의료", "헬스케어"]),
    ("comm", ["communication", "telecom", "통신", "미디어", "엔터", "인터넷", "게임", "오락", "방송", "출판"]),
    ("util", ["utilities", "전기·가스", "전기가스", "가스", "수도"]),
    ("energy", ["energy", "정유", "석유"]),
    ("tech", ["technology", "반도체", "전자", "it", "소프트웨어", "디스플레이", "컴퓨터"]),
    ("staples", ["defensive", "staples", "음식료", "식료품", "담배", "음료", "생활용품"]),
    ("discr", ["cyclical", "discretionary", "유통", "의류", "섬유", "자동차", "호텔", "레저", "가구", "교육", "음식점", "화장품"]),
    ("materials", ["materials", "화학", "철강", "금속", "비금속", "종이", "목재", "고무", "광업", "광물"]),
    ("indust", ["industrial", "기계", "조선", "건설", "운송", "운수", "항공", "방산", "전기장비", "2차전지", "사업서비스", "장비"]),
]
CAT_KO = {"tech": "IT", "comm": "커뮤니케이션", "discr": "경기소비재", "staples": "필수소비재", "health": "헬스케어", "fin": "금융",
          "indust": "산업재", "energy": "에너지", "materials": "소재", "util": "유틸리티", "reit": "부동산"}
SECTOR_FIT = {     # 1.0 = 보통. Claude의 의견으로 정한 초기값
    "buffett": {"staples": 1.2, "fin": 1.2, "energy": 1.1, "discr": 1.0, "indust": 1.0, "comm": 1.0, "util": 1.0,
                "tech": 0.9, "health": 0.9, "materials": 0.9, "reit": 0.8},
    "munger": {"staples": 1.15, "fin": 1.1, "tech": 1.0, "discr": 1.0, "comm": 1.0, "indust": 1.0, "health": 0.9,
               "energy": 0.85, "materials": 0.85, "util": 0.9, "reit": 0.8},
    "graham": {"util": 1.15, "indust": 1.1, "materials": 1.1, "energy": 1.1, "staples": 1.05, "discr": 1.0, "fin": 0.9,
               "comm": 0.9, "reit": 0.9, "health": 0.85, "tech": 0.8},
    "lynch": {"discr": 1.2, "staples": 1.1, "indust": 1.05, "health": 1.0, "tech": 1.0, "comm": 1.0, "fin": 0.95,
              "energy": 0.9, "materials": 0.9, "util": 0.85, "reit": 0.85},
    "druckenmiller": {"tech": 1.2, "comm": 1.1, "energy": 1.1, "materials": 1.05, "indust": 1.0, "fin": 1.0, "discr": 1.0,
                      "health": 0.95, "reit": 0.9, "staples": 0.85, "util": 0.85},
}
GURU_FUND = {"buffett": "berkshire", "druckenmiller": "duquesne"}     # 직원 ↔ 실제 13F 펀드 (멍거·그레이엄·린치는 13F 없음)


def sector_cat(sector: str | None) -> str | None:
    s = (sector or "").lower()
    if not s:
        return None
    for cat, kws in SECTOR_CATS:
        for k in kws:
            if (k == "it" and re.search(r"(^|[^a-z])it([^a-z]|$)", s)) or (k != "it" and k in s):
                return cat
    return None


def coverage(sig: dict) -> float | None:
    ck = sig.get("checks") or []
    return sum(c.get("ok") is not None for c in ck) / len(ck) if ck else None


def fund_exposure(funds: list[dict], sector_of: dict) -> dict:
    """13F 거장 펀드 카드(inst13f 결과의 guru funds) → {펀드키: {cats:{분류: 비중}, tickers:{...}, n_q, covered}}."""
    out = {}
    for f in funds or []:
        if f.get("key") not in GURU_FUND.values() or f.get("stale"):
            continue
        cats, tick, covered = {}, {}, 0.0
        for h in f.get("top", []):
            t = h.get("ticker")
            if not t or h.get("act") == "청산":
                continue
            w = float(h.get("w") or 0)
            tick[t] = w
            c = sector_cat(sector_of.get(t))
            if c:
                cats[c] = cats.get(c, 0.0) + w
                covered += w
        out[f["key"]] = {"cats": cats, "tickers": tick, "n_q": len(f.get("periods") or []), "covered": covered,
                         "period": f.get("period"), "label": (f.get("label") or "").split(" (")[0]}
    return out


def agent_weights(agents: dict, sector: str | None, market: str, code: str, card: dict | None, funds: dict | None) -> dict:
    """종목 하나에 대해 직원별 최종 가중치 배수와 구성. → {직원: {w, card, cov, fit, f13, cat, why}}"""
    cat = sector_cat(sector)
    out = {}
    for a in AGENTS:
        sig = agents.get(a) or {}
        cm = float((card or {}).get(a, 1.0))
        cv = coverage(sig)
        cvm = 1.0 if cv is None else 0.7 + 0.3 * cv
        ft = SECTOR_FIT.get(a, {}).get(cat, 1.0) if cat else 1.0
        fm, why = 1.0, ""
        fk = GURU_FUND.get(a)
        fx = (funds or {}).get(fk) if (market == "US" and fk) else None
        if fx and fx["covered"] >= 0.3:          # 상위 보유 중 업종을 확인한 비중이 30% 이상일 때만
            k = min(fx["n_q"], 4) / 4
            share = fx["cats"].get(cat, 0.0) if cat else None
            if code in fx["tickers"]:
                fm, why = 1 + 0.10 * k, f"{fx['label']} 13F 상위 보유({fx['tickers'][code] * 100:.1f}%)"
            elif share is not None and share >= 0.15:
                fm, why = 1 + 0.05 * k, f"{fx['label']} 13F에서 {CAT_KO.get(cat, cat)} 비중 {share * 100:.0f}%"
            elif share == 0 and fx["covered"] >= 0.6:
                fm, why = 1 - 0.05 * k, f"{fx['label']} 13F 상위 보유에 {CAT_KO.get(cat, cat)} 없음"
        w = float(min(FIT_RANGE[1], max(FIT_RANGE[0], cm * cvm * ft * fm)))
        out[a] = {"w": round(w, 3), "card": round(cm, 3), "cov": None if cv is None else round(cv, 2), "cov_m": round(cvm, 3),
                  "fit": round(ft, 3), "f13": round(fm, 3), "cat": CAT_KO.get(cat), "why": why}
    return out


def convictions(agents: dict, mult: dict | None = None) -> dict:
    """저장소 blend_signals 와 같은 규칙으로 종목별 확신(conviction)과 사이징 점수 계산.
    기권 제외, 중립은 투표, 롱 온리 직원의 '팔자'는 보유 비중은 낮추지만 숏 근거는 되지 않는다."""
    res = {}
    for k, st in STRATEGIES.items():
        ws = ss = wt = 0.0
        for a, w in st["weights"].items():
            w = w * (mult or {}).get(a, 1.0)
            sig = agents.get(a)
            if not sig or sig["abstained"]:
                continue
            v = sig["value"]
            sv = v if AGENTS[a]["approach"] == "long_short" else max(v, 0.0)
            ws += w * v; ss += w * sv; wt += w
        conv = ws / wt if wt else 0.0
        short = ss / wt if wt else 0.0
        score = max(conv, 0.0) + (min(short, 0.0) if st["mode"] != "long_only" else 0.0)
        res[k] = {"conv": round(conv, 4), "short": round(short, 4), "score": round(score, 4)}
    return res


def market_card(raw: dict) -> dict:
    """노션 스킬의 '시황 카드': 국면(상승/조정/약세) × 분위기(차분/불안/공포)."""
    out = {}
    for mk, idx, vol in (("US", "SPX", "VIX"), ("KR", "KOSPI", None)):
        s = raw.get(idx)
        if s is None or len(s) < 220:
            continue
        last, hi = float(s.iloc[-1]), float(s.tail(252).max())
        dd = last / hi - 1
        above = last > float(s.rolling(200).mean().iloc[-1])
        phase = "상승장" if dd > -0.1 and above else "조정장" if dd > -0.2 else "약세장"
        if vol and raw.get(vol) is not None:
            v = float(raw[vol].iloc[-1])
            mood, vtxt = ("차분" if v < 16 else "불안" if v < 24 else "공포"), f"VIX {v:.1f}"
        else:
            rv = float(s.pct_change().tail(20).std() * np.sqrt(252) * 100)
            mood, vtxt = ("차분" if rv < 15 else "불안" if rv < 25 else "공포"), f"20일 변동성 {rv:.0f}%"
        out[mk] = {"phase": phase, "mood": mood, "drawdown": dd, "above200": above, "vol_text": vtxt,
                   "index": "S&P500" if mk == "US" else "코스피", "last": last}
    return out


def verdict(agents: dict) -> dict:
    """종목 의견을 '신규 진입'과 '보유 중' 두 관점으로 분리.
    - 신규: 비싸다는 의견도 반영 (매수 / 관망 / 회피)
    - 보유: '비쌈'은 매도 사유가 아님. 펀더멘털 훼손(fund) 약세만 반영 (보유 / 매도)"""
    act = [x for x in agents.values() if not x["abstained"]]
    if not act:
        return {"entry": "자료부족", "hold": "자료부족", "entry_score": 0.0, "hold_score": 0.0}
    es = float(np.mean([x["value"] for x in act]))
    hs = float(np.mean([x.get("hold_value", x["value"]) for x in act]))
    bull = sum(x["signal"] == "bullish" for x in act)
    fund = sum(x["signal"] == "bearish" and x.get("kind") != "price" for x in act)
    entry = "매수" if es >= 0.15 and bull >= 2 and fund == 0 else ("회피" if fund >= 2 or es <= -0.35 else "관망")
    hold = "매도" if (hs <= -0.25 or fund >= 3) else "보유"
    return {"entry": entry, "hold": hold, "entry_score": round(es, 3), "hold_score": round(hs, 3)}
