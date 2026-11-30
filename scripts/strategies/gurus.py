"""투자거장 모듈: 13F 보유현황 + 거장별 핵심 원칙을 규칙화한 스크리너."""
import numpy as np

from .levels import plan

GURU_INFO = {
    "buffett": {
        "name": "워렌 버핏", "style": "우량기업 장기보유 (해자 + 안전마진)",
        "concepts": ["경제적 해자: 경쟁자가 넘보기 어려운 지속적 우위", "꾸준히 높은 ROE와 낮은 부채",
                     "이해할 수 있는 사업, 정직하고 유능한 경영진", "내재가치보다 싸게 사는 안전마진", "좋은 기업을 적정가에, 오래 보유"],
        "rules": ["ROE ≥ 15%", "영업이익률 ≥ 15% (미국)", "부채비율(D/E) ≤ 0.5배 (미국)", "잉여현금흐름 > 0 (미국)",
                  "0 < PER ≤ 25", "적정가(정당 PBR) 대비 할인", "대형 우량주 (미 $10B+, 국내 1조+)"],
        "f13": True},
    "lynch": {
        "name": "피터 린치", "style": "성장 대비 싼 주식 (GARP)",
        "concepts": ["아는 것에 투자하라: 생활 속 아이디어", "PEG(PER÷이익성장률) 1 이하 선호",
                     "6분류: 저성장·대형우량·고성장·경기순환·회생·자산주", "기관이 덜 가진 소외주에서 텐배거", "부채가 적은 회사"],
        "rules": ["0 < PEG ≤ 1.0", "EPS 성장률 15~50%", "PER < 30", "D/E ≤ 0.6배", "기관보유 < 75% (소외도)"],
        "f13": False, "note": "1990년 마젤란펀드 은퇴로 13F 없음 → 원칙 기반 스크리닝만 제공 (미국 종목, 이익성장 데이터 필요)"},
    "munger": {
        "name": "찰리 멍거", "style": "뒤집어 생각하기 + 훌륭한 사업",
        "concepts": ["뒤집어라, 항상 뒤집어라: 무엇이 이 투자를 실패하게 만드는가", "한 해가 아니라 전 기간 높은 자본수익률",
                     "인센티브와 자본배분: 장부가치가 복리로 쌓이는가", "훌륭한 사업을 적정가에, 어리석은 가격은 거절",
                     "'너무 어려움' 더미: 그림이 분명하지 않으면 패스"],
        "rules": ["빨간불 점검: 영업이익률 −3%p↓, 레버리지 증가, ROE 급락, 현금흐름·이익 적자", "ROE 전 기간 ≥ 15%",
                  "BPS 연 8%+ 복리, 잉여현금흐름 성장 (미국)", "PER ≤ 25 (EPS 15%+ 성장 시 30)", "빨간불 2개 이상이면 팔자"],
        "f13": False, "note": "AI 위원회의 멍거 판단 중 '사자' 종목을 확신도 순으로 표시. 판단 근거는 'AI 위원회' 탭에서 확인"},
    "graham": {
        "name": "벤저민 그레이엄", "style": "방어적 가치투자 (안전마진)",
        "concepts": ["미스터 마켓의 기분이 아니라 가격과 입증된 가치의 관계", "안전마진: 이익·장부가 대비 낮은 가격",
                     "약한 재무구조는 전망과 무관하게 탈락", "전 기간 흑자, 이익의 안정성", "성장 기대에 프리미엄을 치르지 않는다"],
        "rules": ["그레이엄 넘버 = √(22.5 × EPS × BPS) ≥ 주가", "PER ≤ 15, PBR ≤ 1.5, PER×PBR ≤ 22.5",
                  "유동비율 ≥ 1.5 (국내 당좌비율 ≥ 1.0)", "부채 적정 (미 D/E ≤ 0.5, 국내 부채비율 ≤ 100%)", "PER 25 초과·적자는 팔자"],
        "f13": False, "note": "AI 위원회의 그레이엄 판단 중 '사자' 종목을 확신도 순으로 표시"},
    "oneil": {
        "name": "윌리엄 오닐", "style": "CAN SLIM 성장 모멘텀",
        "concepts": ["C: 최근 분기 EPS 급증", "A: 연간 이익 성장", "N: 신제품·신고가", "S: 수급(거래량)",
                     "L: 주도주(상대강도 상위)", "I: 기관 매수", "M: 시장 방향", "손절은 매수가 대비 -7~8% 기계적 실행"],
        "rules": ["C 분기 EPS 성장 ≥ 25%", "A 연간 EPS 성장 ≥ 25% 또는 매출 ≥ 20%", "N 52주 고점 -15% 이내",
                  "S 최근 5일 거래량 ≥ 50일 평균×1.3", "L 6개월 상대강도 상위 20%", "I 기관보유 30~90%",
                  "M 매크로 레짐 ≥ 50"],
        "f13": False, "note": "13F 없음. 국내는 C·A·I 데이터가 없어 N·S·L·M 4개 조건만 평가"},
    "marks": {
        "name": "하워드 막스", "style": "역발상·사이클 (2차적 사고)",
        "concepts": ["2차적 사고: 남들이 아는 것 너머를 생각", "시장은 공포↔탐욕 사이 진자처럼 움직인다",
                     "가장 중요한 것은 리스크 통제", "싸게 사는 것이 곧 리스크 관리", "남들이 두려워할 때 공격적으로"],
        "rules": ["52주 고점 대비 -30% 이상 하락", "ROE ≥ 10%", "D/E ≤ 1.5배 (미국)", "PER < 시장 중앙값",
                  "하락 진정 신호: 20일선 회복 또는 RSI 30 아래서 반등", "시장 진자 위치로 공격 강도 조절"],
        "f13": True},
    "druckenmiller": {
        "name": "스탠리 드러켄밀러", "style": "유동성 매크로 + 주도주 집중",
        "concepts": ["주가를 움직이는 건 이익이 아니라 유동성(연준)", "현재가 아니라 18~24개월 뒤를 본다",
                     "확신이 크면 크게 집중, 틀리면 즉시 손절", "자본 보존이 최우선", "주도 섹터의 주도주에 올라탄다"],
        "rules": ["유동성 점수로 전체 공격 강도 결정", "3개월 성과 상위 3개 섹터", "50일·200일선 위",
                  "6개월 상대강도 상위 20%", "이익 성장 > 0 (미국)"],
        "f13": True},
    "dalio": {
        "name": "레이 달리오", "style": "올웨더 리스크 패리티",
        "concepts": ["경제는 기계: 성장·물가의 4계절", "어떤 계절이 올지 모르므로 모든 계절에 대비",
                     "자산별 금액이 아니라 '위험'을 균등 배분", "상관관계 낮은 수익원 15개 분산이 성배"],
        "rules": ["성장·물가 모멘텀으로 현재 계절 판정", "고전 올웨더: 주식30·장기채40·중기채15·금7.5·원자재7.5",
                  "변동성 역가중 리스크 패리티 비중 계산", "현재 계절 유리 자산 소폭 오버웨이트"],
        "f13": True},
    "bogle": {
        "name": "존 보글", "style": "저비용 인덱스 장기보유",
        "concepts": ["건초더미에서 바늘을 찾지 말고 건초더미를 사라", "비용은 확정 손실: 보수·회전율 최소화",
                     "시장 타이밍을 하지 않는다", "단순한 주식·채권 배분과 정기 리밸런싱"],
        "rules": ["코어(지수) 70% 이상, 위성(전략 매매) 30% 이하", "주식/채권 비중은 나이·위험성향으로 고정",
                  "연 1회 또는 ±5%p 이탈 시 리밸런싱", "총보수 낮은 광범위 지수 ETF"],
        "f13": False, "note": "뱅가드 창업자, 13F 대신 원칙·지수 ETF 성과표 제공"},
}


def _chk(ok, label):
    return {"label": label, "ok": None if ok is None else bool(ok)}


def _result(ctx, checks, key_ok, extra=None, plan_=None):
    avail = [c for c in checks if c["ok"] is not None]
    if not avail or not key_ok:
        return None
    sc = 100 * sum(c["ok"] for c in avail) / len(avail)
    r = {"code": ctx["code"], "name": ctx["name"], "market": ctx["market"], "sector": ctx.get("sector", ""),
         "price": ctx["price"], "score": round(sc, 1), "passed": sum(c["ok"] for c in avail), "total": len(avail),
         "checks": checks}
    r.update(extra or {})
    r.update(plan_ or {})
    return r


def buffett(ctx, fair_up):
    f = ctx["fund"]; us = ctx["market"] == "US"
    roe, per = f.get("roe"), f.get("per")
    big = (f.get("mcap") or 0) >= (1e10 if us else 1e12)
    checks = [_chk(roe is not None and roe >= 15, "ROE≥15%"),
              _chk((f.get("op_margin") or 0) >= 0.15 if us and f.get("op_margin") is not None else None, "영업이익률≥15%"),
              _chk(f["de"] <= 0.5 if us and f.get("de") is not None else None, "D/E≤0.5"),
              _chk((f.get("fcf") or 0) > 0 if us and f.get("fcf") is not None else None, "FCF>0"),
              _chk(per is not None and 0 < per <= 25, "0<PER≤25"),
              _chk(fair_up > 0 if fair_up == fair_up else None, "적정가 할인"),
              _chk(big, "대형 우량")]
    return _result(ctx, checks, roe is not None and roe >= 15, {"roe": roe, "per": per, "upside": fair_up})


def lynch(ctx):
    f = ctx["fund"]
    if ctx["market"] != "US":
        return None
    per, g = f.get("per"), f.get("eps_growth")
    if not (per and per > 0 and g and g > 0):
        return None
    peg = per / (g * 100)
    cat = "고성장주" if g > 0.2 else "대형우량주" if (f.get("mcap") or 0) > 5e10 else "저성장주"
    checks = [_chk(0 < peg <= 1, "PEG≤1"), _chk(0.15 <= g <= 0.5, "EPS성장 15~50%"), _chk(per < 30, "PER<30"),
              _chk(f["de"] <= 0.6 if f.get("de") is not None else None, "D/E≤0.6"),
              _chk(f["inst"] < 0.75 if f.get("inst") is not None else None, "기관<75%")]
    return _result(ctx, checks, peg <= 1.2, {"peg": peg, "eps_growth": g, "per": per, "category": cat})


def oneil(ctx, regime_score):
    f, df = ctx["fund"], ctx["df"]
    last = df.iloc[-1]; us = ctx["market"] == "US"
    near_hi = last["close"] >= last["hi52"] * 0.85 if last["hi52"] == last["hi52"] else False
    vol_up = df["volume"].tail(5).mean() >= 1.3 * last["vol50"] if last["vol50"] else False
    rs = ctx.get("rs6_pct", 0)
    qg, ag, rg, inst = f.get("q_eps_growth"), f.get("eps_growth"), f.get("rev_growth"), f.get("inst")
    checks = [_chk(qg >= 0.25 if us and qg is not None else None, "C 분기EPS≥25%"),
              _chk((ag or 0) >= 0.25 or (rg or 0) >= 0.2 if us and (ag is not None or rg is not None) else None, "A 연간성장"),
              _chk(near_hi, "N 고점 -15% 이내"), _chk(vol_up, "S 거래량 증가"), _chk(rs >= 80, "L 상대강도 상위20%"),
              _chk(0.3 <= inst <= 0.9 if us and inst is not None else None, "I 기관보유"),
              _chk(regime_score >= 50, "M 시장 레짐")]
    pivot = df["high"].tail(35).max()  # 최근 7주 고점 = 피벗
    p = plan(ctx["market"], pivot * 1.001, pivot * 0.92, pivot * 1.22, "피벗 돌파 매수", "8~12주", max_risk=0.08, min_risk=0.07)
    return _result(ctx, checks, near_hi and rs >= 70, {"rs6_pct": rs, "pivot": pivot}, p)


def marks(ctx, med_per):
    f, df = ctx["fund"], ctx["df"]
    last = df.iloc[-1]
    dd = last["close"] / last["hi52"] - 1 if last["hi52"] == last["hi52"] else 0
    per, roe = f.get("per"), f.get("roe")
    calm = last["close"] > last["ma20"] or (df["rsi"].tail(10).min() < 30 and last["rsi"] > df["rsi"].iloc[-4])
    checks = [_chk(dd <= -0.3, "고점대비 -30%↓"), _chk(roe is not None and roe >= 10, "ROE≥10%"),
              _chk(f["de"] <= 1.5 if ctx["market"] == "US" and f.get("de") is not None else None, "D/E≤1.5"),
              _chk(per is not None and 0 < per < med_per, "PER<시장중앙값"), _chk(calm, "하락 진정")]
    atr = last["atr"]
    p = plan(ctx["market"], last["close"], last["close"] - 2.5 * atr, last["close"] * (1 + min(-dd, 0.6) * 0.6),
             "분할매수 1차", "6~18개월", max_risk=0.15, min_risk=0.07)
    return _result(ctx, checks, dd <= -0.25 and roe is not None and roe >= 8, {"drawdown": dd, "per": per, "roe": roe}, p)


def druckenmiller(ctx, top_sectors):
    f, df = ctx["fund"], ctx["df"]
    last = df.iloc[-1]
    in_sector = ctx.get("sector") in top_sectors if ctx["market"] == "US" else None
    checks = [_chk(in_sector, "주도 섹터"), _chk(last["close"] > last["ma50"], "50일선 위"),
              _chk(last["close"] > last["ma200"] if last["ma200"] == last["ma200"] else None, "200일선 위"),
              _chk(ctx.get("rs6_pct", 0) >= 80, "RS 상위20%"),
              _chk((f.get("eps_growth") or 0) > 0 if ctx["market"] == "US" and f.get("eps_growth") is not None else None, "이익성장>0")]
    atr = last["atr"]
    p = plan(ctx["market"], last["close"], max(last["ma50"], last["close"] - 3 * atr), last["close"] + 6 * atr,
             "현재가 (확신 시 집중)", "3~12개월", max_risk=0.12, min_risk=0.05)
    return _result(ctx, checks, ctx.get("rs6_pct", 0) >= 80 and last["close"] > last["ma50"],
                   {"rs6_pct": ctx.get("rs6_pct")}, p)


def all_weather(etf: dict[str, "pd.DataFrame"], quadrant: dict) -> dict:
    """미국·국내 ETF 세트로 고전 올웨더 / 변동성 역가중 리스크패리티 / 계절 틸트 비중."""
    sets = {
        "US": [("주식", "SPY", .30), ("장기채", "TLT", .40), ("중기채", "IEF", .15), ("금", "GLD", .075), ("원자재", "DBC", .075)],
        "KR": [("주식", "069500", .30), ("장기채", "304660", .40), ("중기채", "148070", .15), ("금", "132030", .075), ("원자재", "261220", .075)],
    }
    names = {"069500": "KODEX 200", "304660": "KODEX 미국채울트라30년선물(H)", "148070": "KIWOOM 국고채10년(구 KOSEF)",
             "132030": "KODEX 골드선물(H)", "261220": "KODEX WTI원유선물(H)"}
    tilt = {"골디락스": {"주식": 1.2}, "리플레이션": {"주식": 1.1, "원자재": 1.4, "금": 1.1},
            "스태그플레이션": {"금": 1.4, "원자재": 1.3, "주식": 0.8}, "디플레이션/침체": {"장기채": 1.25, "주식": 0.8}}
    t = tilt.get(quadrant.get("quadrant"), {})
    out = {}
    for mk, items in sets.items():
        rows, inv = [], {}
        for cls, tk, w in items:
            d = etf.get(tk)
            vol = float(d["close"].pct_change().tail(60).std() * np.sqrt(252)) if d is not None and len(d) > 60 else np.nan
            r1y = float(d["close"].iloc[-1] / d["close"].iloc[-min(252, len(d))] - 1) if d is not None else np.nan
            inv[cls] = 1 / vol if vol == vol and vol > 0 else np.nan
            rows.append({"class": cls, "ticker": tk, "name": names.get(tk, tk), "classic": w, "vol": vol, "ret1y": r1y})
        tot = np.nansum(list(inv.values()))
        tilted = {}
        for r in rows:
            r["risk_parity"] = inv[r["class"]] / tot if tot and inv[r["class"]] == inv[r["class"]] else None
            tilted[r["class"]] = r["classic"] * t.get(r["class"], 1.0)
        s = sum(tilted.values())
        for r in rows:
            r["season_tilt"] = tilted[r["class"]] / s
        out[mk] = rows
    return out


def bogle_table(etf: dict) -> list:
    items = [("VOO", "S&P500 (Vanguard)", "0.03%"), ("VTI", "미국 전체시장", "0.03%"), ("VXUS", "미국 외 전세계", "0.05%"),
             ("BND", "미국 종합채권", "0.03%"), ("069500", "KODEX 200", "0.15%"), ("360750", "TIGER 미국S&P500", "0.07%"),
             ("148070", "KIWOOM 국고채10년", "0.15%")]
    out = []
    for tk, nm, fee in items:
        d = etf.get(tk)
        if d is None or len(d) < 60:
            continue
        c = d["close"]
        r = c.pct_change()
        mdd = float((c / c.cummax() - 1).min())
        out.append({"ticker": tk, "name": nm, "fee": fee, "ret1y": float(c.iloc[-1] / c.iloc[-min(252, len(c))] - 1),
                    "vol": float(r.tail(252).std() * np.sqrt(252)), "mdd": mdd})
    return out
