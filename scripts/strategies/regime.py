"""매크로 레짐 점수 (0~100). 각 구성요소를 -1~+1 신호로 만든 뒤 가중평균.
점수 → 권장 주식 비중, 전략별 신뢰도 보정에 사용."""
import numpy as np
import pandas as pd

from .levels import clamp


def _last(s):
    return float(s.dropna().iloc[-1]) if s is not None and len(s.dropna()) else np.nan


def _chg(s, days, pct=True):
    if s is None or len(s.dropna()) < 2:
        return np.nan
    s = s.dropna()
    ref = s[s.index <= s.index[-1] - pd.Timedelta(days=days)]
    if ref.empty:
        return np.nan
    a, b = float(s.iloc[-1]), float(ref.iloc[-1])
    return (a / b - 1) if pct else (a - b)


def _trend(s):
    """지수 추세: 200일선 위/아래 + 50/200 골든·데드."""
    if s is None or len(s) < 200:
        return np.nan, "데이터 부족"
    m50, m200, last = s.rolling(50).mean().iloc[-1], s.rolling(200).mean().iloc[-1], s.iloc[-1]
    if last > m200 and m50 > m200:
        return 1.0, f"200일선 위 +{(last / m200 - 1) * 100:.1f}%, 50>200 정배열"
    if last > m200:
        return 0.5, f"200일선 위 +{(last / m200 - 1) * 100:.1f}%"
    if m50 < m200:
        return -1.0, f"200일선 아래 {(last / m200 - 1) * 100:.1f}%, 50<200 역배열"
    return -0.5, f"200일선 아래 {(last / m200 - 1) * 100:.1f}%"


def _pctile(s, value=None, days=750):
    s = s.dropna().tail(days)
    if len(s) < 30:
        return np.nan
    v = s.iloc[-1] if value is None else value
    return float((s < v).mean() * 100)


def _comp(name, sig, w, val, note):
    return {"name": name, "signal": None if np.isnan(sig) else float(sig), "weight": w, "value": val, "note": note}


def _score(comps):
    num = sum(c["signal"] * c["weight"] for c in comps if c["signal"] is not None)
    den = sum(c["weight"] for c in comps if c["signal"] is not None)
    return clamp(50 + 50 * num / den) if den else 50.0


def _label(score):
    if score >= 65:
        return "공격 (Risk-On)", "risk-on"
    if score >= 45:
        return "중립", "neutral"
    return "방어 (Risk-Off)", "risk-off"


def _pack(comps):
    sc = _score(comps)
    lab, cls = _label(sc)
    return {"score": round(sc, 1), "label": lab, "cls": cls, "exposure": round(20 + 0.8 * sc), "components": comps}


def us_regime(r: dict, breadth_us: float) -> dict:
    c = []
    s, n = _trend(r.get("SPX"));               c.append(_comp("S&P500 추세", s, 2, None, n))
    s, n = _trend(r.get("NDX"));               c.append(_comp("나스닥100 추세", s, 1, None, n))
    v = _last(r.get("VIX"))
    s = np.nan if np.isnan(v) else (1 if v < 15 else .5 if v < 20 else 0 if v < 25 else -.5 if v < 30 else -1)
    c.append(_comp("VIX", s, 1.5, v, f"{v:.1f}" if not np.isnan(v) else "-"))
    hy, hy20 = _last(r.get("HYOAS")), _chg(r.get("HYOAS"), 30, pct=False)
    s = np.nan
    if not np.isnan(hy):
        s = (0.5 if hy < 3.5 else -1 if hy > 5 else 0) + (0.5 if hy20 < -0.15 else -0.5 if hy20 > 0.3 else 0)
    if not np.isnan(hy):
        c.append(_comp("하이일드 스프레드", float(np.clip(s, -1, 1)), 1.5, hy, f"{hy:.2f}%, 1M {hy20 * 100:+.0f}bp"))
    else:  # FRED 없을 때: HYG/IEF 1개월 상대성과 (하락 = 신용 위험 회피)
        hp = _chg(r.get("HY_PROXY"), 30)
        s = np.nan if np.isnan(hp) else (0.5 if hp > 0.01 else -1 if hp < -0.02 else -0.5 if hp < -0.005 else 0)
        c.append(_comp("하이일드 대용(HYG/IEF 1M)", s, 1.0, hp, f"{hp * 100:+.1f}%" if not np.isnan(hp) else "-"))
    cv = _last(r.get("T10Y3M"))
    s = np.nan if np.isnan(cv) else (0.5 if cv > 0.5 else 0 if cv >= 0 else -0.5)
    c.append(_comp("장단기차 10Y-3M", s, 0.5, cv, f"{cv:+.2f}%p" if not np.isnan(cv) else "-"))
    nl = _chg(r.get("NETLIQ"), 91)
    s = np.nan if np.isnan(nl) else (1 if nl > 0.02 else .5 if nl > 0 else -1 if nl < -0.02 else -.5)
    c.append(_comp("순유동성 3M", s, 1, nl, f"{nl * 100:+.1f}%" if not np.isnan(nl) else "-"))
    rr = _chg(r.get("REAL10Y"), 30, pct=False)
    s = np.nan if np.isnan(rr) else (0.5 if rr < -0.15 else -0.5 if rr > 0.2 else 0)
    c.append(_comp("실질금리 1M 변화", s, 0.5, rr, f"{rr * 100:+.0f}bp" if not np.isnan(rr) else "-"))
    dx = _chg(r.get("DXY"), 30)
    s = np.nan if np.isnan(dx) else (0.5 if dx < -0.015 else -0.5 if dx > 0.02 else 0)
    c.append(_comp("달러인덱스 1M", s, 0.5, dx, f"{dx * 100:+.1f}%" if not np.isnan(dx) else "-"))
    b = breadth_us
    s = np.nan if np.isnan(b) else (1 if b > 60 else .5 if b > 50 else -1 if b < 30 else -.5 if b < 40 else 0)
    c.append(_comp("시장폭(50일선 위 비율)", s, 1.5, b, f"{b:.0f}%" if not np.isnan(b) else "-"))
    return _pack(c)


def kr_regime(r: dict, breadth_kr: float, foreign_flow: float, us_score: float) -> dict:
    c = []
    s, n = _trend(r.get("KOSPI"));   c.append(_comp("코스피 추세", s, 2, None, n))
    s, n = _trend(r.get("KOSDAQ"));  c.append(_comp("코스닥 추세", s, 1, None, n))
    fx = _chg(r.get("USDKRW"), 30)
    s = np.nan if np.isnan(fx) else (0.5 if fx < -0.01 else -1 if fx > 0.02 else -0.5 if fx > 0.01 else 0)
    c.append(_comp("원/달러 1M", s, 1.5, fx, f"{fx * 100:+.1f}% (원화 {'약세' if fx > 0 else '강세'})" if not np.isnan(fx) else "-"))
    sox = r.get("SOX")
    s = np.nan
    if sox is not None and len(sox) > 50:
        s = 0.5 if sox.iloc[-1] > sox.rolling(50).mean().iloc[-1] else -0.5
    c.append(_comp("필라델피아 반도체", s, 1, None, "50일선 위" if s == 0.5 else "50일선 아래" if s == -0.5 else "-"))
    b = breadth_kr
    s = np.nan if np.isnan(b) else (1 if b > 60 else .5 if b > 50 else -1 if b < 30 else -.5 if b < 40 else 0)
    c.append(_comp("시장폭(50일선 위 비율)", s, 1.5, b, f"{b:.0f}%" if not np.isnan(b) else "-"))
    f = foreign_flow
    s = np.nan if np.isnan(f) else (1 if f > 1e12 else .5 if f > 0 else -1 if f < -1e12 else -.5)
    c.append(_comp("외국인 20일 순매수(유니버스 합)", s, 1.5, f, f"{f / 1e8:+,.0f}억원" if not np.isnan(f) else "-"))
    c.append(_comp("미국 레짐 연동", (us_score - 50) / 50, 1.5, us_score, f"{us_score:.0f}점"))
    v = _last(r.get("VIX"))
    s = np.nan if np.isnan(v) else (1 if v < 15 else .5 if v < 20 else 0 if v < 25 else -.5 if v < 30 else -1)
    c.append(_comp("VIX", s, 1, v, f"{v:.1f}" if not np.isnan(v) else "-"))
    return _pack(c)


def kr_fear_greed(r: dict, breadth_kr: float) -> dict | None:
    """韓 공포탐욕 (자체 계산): 125일선 이격·RSI·시장폭·환율·변동성 5개 하위지표 평균."""
    k = r.get("KOSPI")
    if k is None or len(k) < 250:
        return None
    gap = k / k.rolling(125).mean() - 1
    delta = k.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / 14).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1 / 14).mean()
    rsi = float((100 - 100 / (1 + up / dn)).iloc[-1])
    vol = k.pct_change().rolling(20).std()
    fx = r.get("USDKRW")
    parts = {
        "125일선 이격": _pctile(gap),
        "RSI(14)": rsi,
        "시장폭": breadth_kr if not np.isnan(breadth_kr) else np.nan,
        "환율 안정(역)": 100 - _pctile(fx.pct_change(20)) if fx is not None and len(fx) > 60 else np.nan,
        "변동성(역)": 100 - _pctile(vol),
    }
    vals = [v for v in parts.values() if not np.isnan(v)]
    sc = float(np.mean(vals)) if vals else np.nan
    return {"score": round(sc, 1), "rating": _fg_label(sc), "parts": {k: round(v, 1) for k, v in parts.items() if not np.isnan(v)}}


def _fg_label(x):
    if np.isnan(x):
        return "-"
    return "극단적 공포" if x < 20 else "공포" if x < 40 else "중립" if x < 60 else "탐욕" if x < 80 else "극단적 탐욕"


def pendulum(r: dict, cnn: dict | None, crypto: dict | None) -> dict:
    """하워드 막스 '시장 진자': 낮을수록 공포(공격적 매수 구간), 높을수록 탐욕(방어 구간)."""
    parts = {}
    if cnn:
        parts["CNN 공포탐욕"] = cnn["score"]
    if r.get("VIX") is not None:
        parts["VIX(역)"] = 100 - _pctile(r["VIX"])
    if r.get("HYOAS") is not None:
        parts["HY 스프레드(역)"] = 100 - _pctile(r["HYOAS"])
    if crypto:
        parts["코인 공포탐욕"] = crypto["score"]
    if r.get("SPX") is not None and len(r["SPX"]) > 250:
        s = r["SPX"]
        parts["S&P 200일선 이격"] = _pctile(s / s.rolling(200).mean() - 1)
    vals = [v for v in parts.values() if v is not None and not np.isnan(v)]
    sc = float(np.mean(vals)) if vals else np.nan
    if np.isnan(sc):
        stance = "-"
    elif sc < 25:
        stance = "남들이 두려워할 때: 우량자산 공격적 매수 고려 구간"
    elif sc < 45:
        stance = "비관 우위: 선별적 매수, 현금 일부 투입"
    elif sc < 65:
        stance = "중립: 원칙대로 분산 유지"
    elif sc < 80:
        stance = "낙관 우위: 신규 매수 신중, 리스크 점검"
    else:
        stance = "남들이 탐욕스러울 때: 이익실현·방어 강화 구간"
    return {"score": round(sc, 1) if not np.isnan(sc) else None, "rating": _fg_label(sc), "stance": stance,
            "parts": {k: round(v, 1) for k, v in parts.items() if v is not None and not np.isnan(v)}}


def liquidity(r: dict) -> dict:
    """드러켄밀러식 유동성 체크: '주가를 움직이는 건 이익이 아니라 유동성'."""
    c = []
    nl = _chg(r.get("NETLIQ"), 91)
    c.append(_comp("순유동성 3M", np.nan if np.isnan(nl) else float(np.clip(nl / 0.03, -1, 1)), 2, nl,
                   f"{nl * 100:+.1f}%" if not np.isnan(nl) else "-"))
    # 지급준비금: 수준(3조$ 안팎이 단기자금시장 경색 경계로 흔히 거론됨) + 3개월 방향
    rs = r.get("RESERVES")
    if rs is not None and len(rs.dropna()):
        lvl = float(rs.dropna().iloc[-1]) / 1000          # $bn → $tn
        rc = _chg(rs, 91)
        sig = 0.5 * float(np.clip((lvl - 3.0) / 0.3, -1, 1)) + (0.5 * float(np.clip(rc / 0.05, -1, 1)) if not np.isnan(rc) else 0)
        c.append(_comp("지급준비금 (3조$ 경계)", sig, 1.5, lvl, f"${lvl:.2f}T · 3M {rc * 100:+.1f}%" if not np.isnan(rc) else f"${lvl:.2f}T"))
    rr = _chg(r.get("REAL10Y"), 91, pct=False)
    c.append(_comp("실질금리 3M", np.nan if np.isnan(rr) else float(np.clip(-rr / 0.4, -1, 1)), 1.5, rr,
                   f"{rr * 100:+.0f}bp" if not np.isnan(rr) else "-"))
    dx = _chg(r.get("DXY"), 91)
    c.append(_comp("달러 3M", np.nan if np.isnan(dx) else float(np.clip(-dx / 0.04, -1, 1)), 1, dx,
                   f"{dx * 100:+.1f}%" if not np.isnan(dx) else "-"))
    ff = _chg(r.get("FEDFUNDS"), 182, pct=False)
    c.append(_comp("기준금리 6M (인하=+)", np.nan if np.isnan(ff) else float(np.clip(-ff / 0.5, -1, 1)), 1, ff,
                   f"{ff * 100:+.0f}bp" if not np.isnan(ff) else "-"))
    nf = _chg(r.get("NFCI"), 91, pct=False)
    c.append(_comp("금융여건 NFCI 3M", np.nan if np.isnan(nf) else float(np.clip(-nf / 0.15, -1, 1)), 1, nf,
                   f"{nf:+.2f}" if not np.isnan(nf) else "-"))
    p = _pack(c)
    p["label"] = "유동성 확장" if p["score"] >= 60 else "유동성 중립" if p["score"] >= 40 else "유동성 수축"
    return p


def dalio_quadrant(r: dict) -> dict:
    """달리오 4계절: 성장 × 물가.
    각 축을 '수준(기준선 대비)'과 '방향(최근 변화)' 두 가지로 보고 가중 평균한다.
    원자재 가격(구리/금·유가)은 보조 지표로 가중치를 낮춤 — 유가 한 달 급락이 CPI 가속을 덮어 '디플레이션'으로 오판하는 것을 방지.
    축마다 핵심 지표가 2개 미만이면 '판단 보류'로 표시한다."""
    g, i = [], []

    def add(lst, name, sig, w, val, core=True):
        if sig is None or (isinstance(sig, float) and np.isnan(sig)):
            return
        lst.append({"name": name, "sign": float(np.clip(sig, -1, 1)), "w": w, "value": val, "core": core})

    # ---- 성장 ----
    nfp = r.get("NFP_CHG")
    if nfp is not None and len(nfp.dropna()) > 12:
        n = nfp.dropna()
        a3, a12 = n.tail(3).mean(), n.tail(12).mean()
        add(g, "고용 3M 평균 수준", 1 if a3 > 100 else (-1 if a3 < 0 else (a3 - 50) / 50), 1.5, f"{a3:+.0f}천명")
        add(g, "고용 3M vs 12M", np.sign(a3 - a12) * min(abs(a3 - a12) / 50, 1), 1.0, f"{a3 - a12:+.0f}천명")
    ip = _chg(r.get("INDPRO"), 182)
    if not np.isnan(ip): add(g, "산업생산 6M", float(np.clip(ip / 0.01, -1, 1)), 1.0, f"{ip * 100:+.1f}%")
    ur = r.get("UNRATE")
    if ur is not None and len(ur.dropna()) > 12:
        u = ur.dropna()
        d = float(u.tail(3).mean() - u.tail(12).min())          # 샴 규칙 근사: 최근 3M 평균 − 12M 저점
        add(g, "실업률 상승폭(샴 근사)", 1 if d < 0.2 else (-1 if d >= 0.5 else -0.3), 1.0, f"{d:+.2f}%p")
    cg = _chg(r.get("CUGOLD"), 91)
    if not np.isnan(cg): add(g, "구리/금 3M (보조)", float(np.clip(cg / 0.05, -1, 1)), 0.5, f"{cg * 100:+.1f}%", core=False)
    # ---- 물가 ----
    cy = r.get("CPI_YOY")
    if cy is not None and len(cy.dropna()):
        lv = float(cy.dropna().iloc[-1])
        add(i, "CPI YoY 수준(2.5% 기준)", float(np.clip((lv - 2.5) / 0.75, -1, 1)), 1.5, f"{lv:.1f}%")
        ch = _chg(cy.dropna(), 120, pct=False)
        if not np.isnan(ch): add(i, "CPI YoY 4M 변화", float(np.clip(ch / 0.4, -1, 1)), 1.0, f"{ch:+.2f}%p")
    c3 = r.get("CORE_CPI_3M") if r.get("CORE_CPI_3M") is not None else r.get("CPI_3M")
    if c3 is not None and len(c3.dropna()):
        v = float(c3.dropna().iloc[-1])
        add(i, "근원 CPI 3개월 연율", float(np.clip((v - 2.5) / 1.0, -1, 1)), 1.0, f"{v:.1f}%")
    be = _chg(r.get("BEI5Y"), 91, pct=False)
    if not np.isnan(be): add(i, "5년 기대인플레 3M", float(np.clip(be / 0.25, -1, 1)), 1.0, f"{be * 100:+.0f}bp")
    oil = _chg(r.get("WTI"), 91)
    if not np.isnan(oil): add(i, "유가 3M (보조)", float(np.clip(oil / 0.2, -1, 1)), 0.5, f"{oil * 100:+.1f}%", core=False)

    wavg = lambda xs: float(sum(x["sign"] * x["w"] for x in xs) / sum(x["w"] for x in xs)) if xs else 0.0
    gs, is_ = wavg(g), wavg(i)
    ok_g, ok_i = sum(x["core"] for x in g) >= 2, sum(x["core"] for x in i) >= 2
    q = {(True, False): ("골디락스", "성장↑ 물가↓", ["주식(성장주)", "회사채", "장기채 일부"]),
         (True, True): ("리플레이션", "성장↑ 물가↑", ["주식(경기민감·가치)", "원자재", "물가채(TIPS)"]),
         (False, True): ("스태그플레이션", "성장↓ 물가↑", ["금", "원자재", "물가채", "현금"]),
         (False, False): ("디플레이션/침체", "성장↓ 물가↓", ["장기 국채", "우량채", "방어주"])}
    name, desc, assets = q[(gs >= 0, is_ > 0)]
    if not (ok_g and ok_i):
        name = "판단 보류"
        desc = f"핵심 지표 부족 (성장 {sum(x['core'] for x in g)}개·물가 {sum(x['core'] for x in i)}개, 각 2개 이상 필요) — 원자재만으로는 판단하지 않음. 잠정: {q[(gs >= 0, is_ > 0)][0]}"
        assets = []
    conf = min(abs(gs), abs(is_))
    return {"quadrant": name, "desc": desc, "favored": assets, "growth": gs, "inflation": is_,
            "confidence": round(conf, 2), "borderline": conf < 0.15,
            "growth_parts": [{"name": x["name"], "sign": x["sign"], "value": x["value"], "w": x["w"]} for x in g],
            "inflation_parts": [{"name": x["name"], "sign": x["sign"], "value": x["value"], "w": x["w"]} for x in i]}
