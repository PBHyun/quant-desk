"""AI 직원 위원회 — 버핏·멍거·그레이엄·린치·드러켄밀러 5인의 판단 규칙.

구조는 virattt/ai-hedge-fund (MIT License, (c) 2024 Virat Singh) 를 따름:
  재무 스냅샷(최소 4개 기간) → 5명이 각자 사자/팔자/중립 + 확신도(0~100) + 근거
  → 전략별 가중 블렌드(딥밸류·펀더멘털 롱숏·인플렉션) → 목표 비중 → 종목당 25% 한도.
원 저장소는 LLM 이 페르소나 체크리스트로 판단하지만, 여기서는 같은 체크리스트를
숫자 규칙으로 옮겨 무료·재현 가능하게 계산한다 (ANTHROPIC_API_KEY 가 있으면 llm_committee 가 덮어씀).
각 판단에는 '무엇이 바뀌면 의견이 바뀌는지(뒤집힘 조건)'를 숫자로 붙인다."""
import math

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


def snapshot(periods: list[dict], price: float, market: str, is_fin: bool = False) -> dict:
    p = periods
    eps, bvps, roe, opm = _vals(p, "eps"), _vals(p, "bvps"), _vals(p, "roe"), _vals(p, "op_margin")
    de, rg, fcf, gm = _vals(p, "de"), _vals(p, "rev_growth"), _vals(p, "fcfps"), _vals(p, "gross_margin")
    n = len(p) - 1
    e0 = eps[0] if eps else None
    s = {
        "market": market, "n": len(p), "price": price,
        "pe": price / e0 if e0 and e0 > 0 else None,
        "pb": price / bvps[0] if bvps and bvps[0] and bvps[0] > 0 else None,
        "eps": eps, "roe": roe, "opm": opm, "de": de, "rg": rg, "fcf": fcf, "gm": gm,
        "roe_avg": _avg(roe), "roe_min": min([x for x in roe if x is not None], default=None),
        "opm_trend": (opm[0] - opm[-1]) if opm and opm[0] is not None and opm[-1] is not None else None,
        "opm_recent": (opm[0] - opm[1]) if len(opm) > 1 and opm[0] is not None and opm[1] is not None else None,
        "gm_trend": (gm[0] - gm[-1]) if gm and gm[0] is not None and gm[-1] is not None else None,
        "de0": de[0] if de else None,
        "de_trend": (de[0] - de[-1]) if de and de[0] is not None and de[-1] is not None else None,
        "cr0": _f(p[0].get("current_ratio")),
        "bvps_cagr": _cagr(bvps[0], bvps[-1], n) if bvps else None,
        "eps_cagr": _cagr(eps[0], eps[-1], n) if eps else None,
        "eps_yoy": (eps[0] / eps[1] - 1) if len(eps) > 1 and eps[0] is not None and eps[1] and eps[1] > 0 else None,
        "eps_yoy_prev": (eps[1] / eps[2] - 1) if len(eps) > 2 and eps[1] is not None and eps[2] and eps[2] > 0 else None,
        "eps_all_pos": all(x is not None and x > 0 for x in eps),
        "eps_any_neg": any(x is not None and x <= 0 for x in eps),
        "fcf_all_pos": (all(x is not None and x > 0 for x in fcf) if any(x is not None for x in fcf) else None),
        "rg0": rg[0] if rg else None,
        "rg_old": _avg(rg[1:]) if len(rg) > 1 else None,
        # 국내 '부채비율'은 총부채/자본, 미국 D/E 는 총차입금/자본 → 기준을 다르게
        "lev_ok": 0.5 if market == "US" else 1.0, "lev_bad": 1.5 if market == "US" else 2.0,
        # 미국·DART 는 유동비율, 네이버 폴백은 당좌비율 → 기준 완화
        "cr_ok": 1.5 if market == "US" or p[0].get("source") == "DART" else 1.0,
        "source": p[0].get("source", "Yahoo" if market == "US" else "네이버"),
    }
    if is_fin:  # 은행·보험·증권은 부채가 영업자산 → 부채·유동성 기준 제외
        s.update(de0=None, de_trend=None, cr0=None)
    s["is_fin"] = is_fin
    swings = [abs(eps[i] / eps[i + 1] - 1) for i in range(len(eps) - 1)
              if eps[i] is not None and eps[i + 1] and eps[i + 1] > 0]
    s["eps_max_swing"] = max(swings) if swings else None
    return s


def pct(x, d=0):
    return "-" if x is None else f"{x * 100:+.{d}f}%"


def pp(x):
    return "-" if x is None else f"{x * 100:.1f}%"


def _out(signal, conf, reasons, flips, checks):
    conf = float(np.clip(conf, 5, 98))
    return {"signal": signal, "label": LABEL[signal], "confidence": round(conf),
            "value": SIGN[signal] * conf / 100, "reasons": reasons, "flips": flips, "checks": checks, "abstained": False}


def _chk(label, ok, value):
    return {"label": label, "ok": None if ok is None else bool(ok), "value": value}


def P(s, x):
    if x is None or not math.isfinite(x):
        return "-"
    return f"${x:,.2f}" if s["market"] == "US" else f"{x:,.0f}원"


def _price_at(pe_target, s):
    e = s["eps"][0]
    return pe_target * e if e and e > 0 else None


# ------------------------------------------------------------------ 5인
def buffett(s):
    pe = s["pe"]
    ck = [_chk("ROE 평균 ≥15%", s["roe_avg"] is not None and s["roe_avg"] >= 0.15, pp(s["roe_avg"])),
          _chk("ROE 최저 ≥12% (지속성)", s["roe_min"] is not None and s["roe_min"] >= 0.12, pp(s["roe_min"])),
          _chk("영업이익률 유지/개선", s["opm_trend"] is not None and s["opm_trend"] >= -0.02, pct(s["opm_trend"], 1) + "p"),
          _chk("BPS 연 7%+ 복리", s["bvps_cagr"] is not None and s["bvps_cagr"] >= 0.07, pct(s["bvps_cagr"], 1)),
          _chk("잉여현금흐름 꾸준히 +", s["fcf_all_pos"], "-" if s["fcf_all_pos"] is None else ("전 기간 +" if s["fcf_all_pos"] else "적자 기간 있음")),
          _chk("부채 적정", None if s["de0"] is None else s["de0"] <= s["lev_ok"], f"{s['de0']:.2f}배" if s["de0"] is not None else "-"),
          _chk("유동성 양호", s["cr0"] is not None and s["cr0"] >= s["cr_ok"], f"{s['cr0']:.2f}" if s["cr0"] is not None else "-"),
          _chk("이익 꾸준(전 기간 흑자)", s["eps_all_pos"], "흑자" if s["eps_all_pos"] else "적자 기간 있음")]
    av = [c for c in ck if c["ok"] is not None]
    q = sum(c["ok"] for c in av) / len(av) if av else 0
    good = [c["label"] for c in av if c["ok"]]
    bad = [c["label"] for c in av if not c["ok"]]
    pe_txt = f"PER {pe:.1f}" if pe else "적자(PER 산출 불가)"
    reasons = [f"품질 체크 {len(good)}/{len(av)} 통과" + (f" — 강점: {', '.join(good[:3])}" if good else ""),
               f"가격: {pe_txt}" + ("" if not bad else f" / 약점: {', '.join(bad[:3])}")]
    flips = []
    if not pe or s["eps_any_neg"] or pe > 50 or q <= 0.4:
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
    return _out(sig, conf, reasons, flips, ck)


def munger(s):
    pe = s["pe"]
    flags = []
    if s["opm_trend"] is not None and s["opm_trend"] < -0.03: flags.append(f"영업이익률 악화 {pct(s['opm_trend'], 1)}p")
    if s["de_trend"] is not None and s["de_trend"] > (0.3 if s["market"] == "US" else 0.5): flags.append(f"레버리지 증가 +{s['de_trend']:.2f}배")
    if s["roe"] and s["roe"][0] is not None and s["roe_avg"] is not None and s["roe"][0] < s["roe_avg"] - 0.05:
        flags.append(f"ROE 하락 (최근 {pp(s['roe'][0])} vs 평균 {pp(s['roe_avg'])})")
    if s["fcf_all_pos"] is False: flags.append("잉여현금흐름 적자 기간")
    if s["eps_any_neg"]: flags.append("적자 기간")
    ck = [_chk("ROE 전 기간 ≥15%", s["roe_min"] is not None and s["roe_min"] >= 0.15, pp(s["roe_min"])),
          _chk("BPS 연 8%+ 복리", s["bvps_cagr"] is not None and s["bvps_cagr"] >= 0.08, pct(s["bvps_cagr"], 1)),
          _chk("현금흐름 진짜이고 성장", (s["fcf"][0] > s["fcf"][-1] > 0) if s["fcf_all_pos"] else (None if s["fcf_all_pos"] is None else False),
               "-" if s["fcf_all_pos"] is None else "확인"),
          _chk("실패 요인(빨간불) 없음", not flags, f"{len(flags)}개"),
          _chk("가격이 어리석지 않음 (PER ≤25)", pe is not None and pe <= 25, f"{pe:.1f}" if pe else "적자")]
    q = [c for c in ck[:3] if c["ok"] is not None]
    quality = all(c["ok"] for c in q) if q else False
    reasons = ["뒤집어 보면: " + ("; ".join(flags) if flags else "뚜렷한 실패 요인 없음"),
               "품질: " + ("일관되게 높은 자본수익률" if quality else f"ROE 최저 {pp(s['roe_min'])}, BPS 성장 {pct(s['bvps_cagr'], 1)} — 한결같지 않음")]
    flips = []
    if len(flags) >= 2 or (s["roe_avg"] is not None and s["roe_avg"] < 0.08) or (pe and pe > 50):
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
    return _out(sig, conf, reasons, flips, ck)


def graham(s):
    pe, pb = s["pe"], s["pb"]
    e0 = s["eps"][0]
    b0 = s["price"] / pb if pb else None
    gn = math.sqrt(22.5 * e0 * b0) if e0 and b0 and e0 > 0 and b0 > 0 else None
    mos = gn / s["price"] - 1 if gn else None
    strong_bs = (s["cr0"] is None or s["cr0"] >= s["cr_ok"]) and ((s["de0"] is not None and s["de0"] <= s["lev_ok"]) or s["is_fin"])
    stable = s["eps_all_pos"] and (s["eps_max_swing"] is None or s["eps_max_swing"] <= 0.5)
    ck = [_chk("PER ≤15", pe is not None and pe <= 15, f"{pe:.1f}" if pe else "적자"),
          _chk("PBR ≤1.5", pb is not None and pb <= 1.5, f"{pb:.2f}" if pb else "-"),
          _chk("PER×PBR ≤22.5", pe is not None and pb is not None and pe * pb <= 22.5, f"{pe * pb:.1f}" if pe and pb else "-"),
          _chk("유동비율 충분", None if s["cr0"] is None else s["cr0"] >= s["cr_ok"], f"{s['cr0']:.2f}" if s["cr0"] is not None else "-"),
          _chk("부채 적정", None if s["de0"] is None else s["de0"] <= s["lev_ok"], f"{s['de0']:.2f}배" if s["de0"] is not None else "-"),
          _chk("전 기간 흑자·급변 없음", stable, f"최대 변동 {pct(s['eps_max_swing'])}" if s["eps_max_swing"] is not None else "-")]
    reasons = [f"그레이엄 넘버 {P(s, gn)} vs 주가 {P(s, s['price'])} → 안전마진 {pct(mos)}" if gn else "적자 또는 자본잠식 — 그레이엄 넘버 산출 불가",
               "재무: " + ("견실" if strong_bs else "약함") + " / 이익: " + ("안정" if stable else "불안정")]
    flips = []
    if (pe is None) or s["eps_any_neg"] or (pe and pe > 25) or (s["de0"] is not None and s["de0"] > s["lev_bad"]):
        sig = "bearish"
        conf = 60 + (15 if pe and pe > 40 else 0) + (10 if s["eps_any_neg"] else 0)
        reasons.append("고평가 자체가 약세 근거 — 성장 기대에 값을 치르지 않는다")
        if gn: flips.append(f"주가가 {P(s, gn)}(그레이엄 넘버) 이하로 내려오면 사자 검토, {P(s, _price_at(20, s))}(PER 20) 이하면 중립")
    elif gn and mos >= 0 and strong_bs and stable:
        sig, conf = "bullish", 60 + 30 * min(mos, 0.5) / 0.5
        flips.append(f"주가 {P(s, gn)} 초과(안전마진 소멸) 또는 부채·유동성 기준 이탈 시 중립")
    else:
        sig, conf = "neutral", 45
        reasons.append("건전한 기업이나 안전마진 부족")
        if gn and mos < 0: flips.append(f"주가 {P(s, gn)} 이하(현재가 대비 {pct(mos)})면 사자")
        if not strong_bs: flips.append(f"부채 {s['lev_ok']}배 이하·유동성 {s['cr_ok']} 이상 회복 필요")
    return _out(sig, conf, reasons, flips, ck)


def lynch(s):
    pe = s["pe"]
    g = s["eps_cagr"] if s["eps_cagr"] is not None else s["eps_yoy"]
    if s["eps"] and len(s["eps"]) > 1 and s["eps"][0] and s["eps"][0] > 0 and s["eps"][-1] is not None and s["eps"][-1] <= 0:
        cat = "회생주"
    elif g is None or g < 0:
        cat = "역성장"
    else:
        cat = "고성장주" if g >= 0.2 else "대형우량주" if g >= 0.1 else "저성장주"
    peg = pe / (g * 100) if pe and g and g > 0 else None
    e0 = s["eps"][0] if s["eps"] and s["eps"][0] and s["eps"][0] > 0 else None
    at_peg = lambda k: k * g * 100 * e0 if (g and g > 0 and e0) else None
    story = (s["rg0"] or 0) > 0 and (s["eps_yoy"] or 0) > 0 and (s["opm_trend"] is None or s["opm_trend"] >= -0.01)
    decel = s["eps_yoy"] is not None and s["eps_yoy_prev"] is not None and s["eps_yoy"] < s["eps_yoy_prev"] - 0.1
    bs_ok = (s["de0"] is not None and s["de0"] <= s["lev_ok"]) or s["is_fin"]
    ck = [_chk("PEG ≤1", peg is not None and peg <= 1, f"{peg:.2f}" if peg else "-"),
          _chk("이익성장 확인(≥10%)", g is not None and g >= 0.1, pct(g)),
          _chk("매출→이익 스토리 일관(마진 유지)", story, f"매출 {pct(s['rg0'])}, EPS {pct(s['eps_yoy'])}, 마진 {pct(s['opm_trend'], 1)}p"),
          _chk("성장 감속 아님", not decel, f"EPS {pct(s['eps_yoy_prev'])}→{pct(s['eps_yoy'])}"),
          _chk("부채 적음", None if s["is_fin"] else bs_ok, f"{s['de0']:.2f}배" if s["de0"] is not None else "-")]
    reasons = [f"분류: {cat} (EPS 연 {pct(g)})", f"PEG {peg:.2f}" if peg else "PEG 산출 불가 (적자 또는 역성장)"]
    flips = []
    if (peg and peg > 2 and decel) or (cat == "역성장" and pe and pe > 20):
        sig, conf = "bearish", 65 + (10 if decel else 0)
        reasons.append("식어가는 숫자에 비싼 이야기 값 — 돈을 잃는 전형")
        if g and g > 0: flips.append(f"PEG 1.5 이하 = 주가 {P(s, at_peg(1.5))} 이하면 중립")
    elif peg and peg <= 1 and g >= 0.1 and story and (s["de0"] is None or s["de0"] <= s["lev_bad"]):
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
    return _out(sig, conf, reasons, flips, ck)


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
    lev_bad = s["de0"] is not None and s["de0"] > s["lev_bad"]
    ck = [_chk("매출 가속", None if s["rg0"] is None or s["rg_old"] is None else s["rg0"] - s["rg_old"] > 0.03, notes[0] if notes else "-"),
          _chk("마진 상향 변곡", None if s["opm_recent"] is None else s["opm_recent"] > 0.01, pct(s["opm_recent"], 1) + "p"),
          _chk("EPS 모멘텀 강화", None if s["eps_yoy"] is None or s["eps_yoy_prev"] is None else s["eps_yoy"] > s["eps_yoy_prev"] + 0.05,
               f"{pct(s['eps_yoy_prev'])}→{pct(s['eps_yoy'])}"),
          _chk("레버리지 위험 없음", not lev_bad, f"{s['de0']:.2f}배" if s["de0"] is not None else "-"),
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
    return _out(sig, conf, reasons, flips, ck)


FUNCS = {"buffett": buffett, "munger": munger, "graham": graham, "lynch": lynch, "druckenmiller": druckenmiller}


FIN_WORDS = ("금융", "은행", "증권", "보험", "화재", "생명", "캐피탈", "카드", "투자", "지주", "Bank", "Financial", "Insurance")


def is_financial(name: str = "", sector: str = "") -> bool:
    if sector:
        return sector in ("Financials", "Financial Services")
    return any(w in (name or "") for w in FIN_WORDS[:9])


def evaluate(periods: list[dict] | None, price: float, market: str, is_fin: bool = False) -> tuple[dict, dict | None]:
    if not periods or len(periods) < MIN_PERIODS:
        reason = f"자료 부족 ({len(periods or [])}개 기간 < {MIN_PERIODS})"
        return {a: {"signal": "neutral", "label": "기권", "confidence": 0, "value": 0.0, "reasons": [reason],
                    "flips": ["재무 기간이 4개 이상 쌓이면 판단"], "checks": [], "abstained": True} for a in AGENTS}, None
    s = snapshot(periods, price, market, is_fin)
    out = {}
    for a, fn in FUNCS.items():
        try:
            out[a] = fn(s)
            if is_fin:
                out[a]["reasons"].append("금융업: 부채·유동성 기준은 적용하지 않음")
        except Exception as e:  # 개별 직원 오류는 기권 처리
            out[a] = {"signal": "neutral", "label": "기권", "confidence": 0, "value": 0.0, "reasons": [f"계산 오류: {e}"],
                      "flips": [], "checks": [], "abstained": True}
    return out, s


# 점수표 기반 가중치 (원 저장소 AllocationPolicy): weight = 기본 × clip(1 + slope × t, floor, cap)
ALLOC = {"min_evidence": 20, "slope": 0.25, "floor": 0.25, "cap": 2.0}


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
