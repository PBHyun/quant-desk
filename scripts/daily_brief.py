"""오늘의 브리프 (첫 화면): 이미 계산된 섹터·신호·레짐 결과를 한국·미국·일본 한 장으로 묶어 docs/data/daily.json 생성.
새 예측은 만들지 않는다. '판단'은 매크로 레짐 점수 하나만 쓰고, 나머지는 사실(등락·기여도·순매수)과 기존 신호의 모음이다."""
import numpy as np
import pandas as pd

from strategies.selection import US_CLASS

MIN_GROUP = {"KR": (5, 1e12), "US": (4, 2e10)}     # 주도·약세 소분류 후보: (최소 종목 수, 최소 시총 합)
QUAD_TOP = {"KR": 100, "US": 150}                  # 4분면 대상: 시총 상위 N
LEAD = ("주도 지속", "신규 부상", "꾸준한 강세")


def _n(x):
    return x if isinstance(x, (int, float)) and x == x else None


def _mode_day(xs):
    xs = [x for x in xs if x]
    return max(set(xs), key=xs.count) if xs else None


def _members(mk: str, sect: dict) -> list[dict]:
    """지수 기여·4분면 대상: 국내 = 전 종목(우선주·스팩 제외), 미국 = S&P500. 같은 회사의 다른 클래스는 한 번만."""
    out = []
    for x in sect["stocks"].values():
        if x["mk"] != mk or not _n(x.get("mcap")) or x["mcap"] <= 0:
            continue
        if mk == "KR":
            nm = x.get("name") or ""
            if not str(x["code"]).endswith("0") or "스팩" in nm:
                continue
        elif "S&P500" not in (x.get("ex") or "") or x["code"] in US_CLASS:
            continue
        out.append(x)
    return out


def _groups(mk: str, sect: dict) -> tuple[list, list]:
    """최근 5거래일 시장 대비 초과수익 상·하위 소분류 3개씩."""
    M = sect["markets"][mk]
    b = _n((M.get("bench") or {}).get("r5"))
    n0, m0 = MIN_GROUP[mk]
    L = next((lv for lv in M["levels"] if lv["key"] == "ind"), None)
    if not L or b is None:
        return [], []
    xs = [{"name": g["name"], "n": g["n"], "r1": g.get("r1"), "r5": g["r5"], "ex5": g["r5"] - b, "label": g.get("label") or ""}
          for g in L["groups"] if _n(g.get("r5")) is not None and g["n"] >= n0 and (g.get("mcap") or 0) >= m0]
    xs.sort(key=lambda g: -g["ex5"])
    return [g for g in xs if g["ex5"] > 0][:3], [g for g in reversed(xs) if g["ex5"] < 0][:3]


def _contrib(xs: list[dict]) -> dict:
    """하루 지수 기여도(%p) 추정 = 전일 시총 비중 × 등락률. 실제 코스피·S&P500 산출식(유동주식 등)과는 다르다."""
    xs = [x for x in xs if _n(x.get("chg1d")) is not None and abs(x["chg1d"]) < 0.6]
    prev = {x["code"]: x["mcap"] / (1 + x["chg1d"]) for x in xs}
    tot = sum(prev.values())
    if not tot:
        return {}
    c = [{"code": x["code"], "name": x["name"], "r1": x["chg1d"], "c": prev[x["code"]] * x["chg1d"] / tot * 100, "g": x.get("big") or "기타"} for x in xs]
    by = {}
    for r in c:
        by[r["g"]] = by.get(r["g"], 0) + r["c"]
    secs = sorted(({"name": k, "c": v} for k, v in by.items()), key=lambda r: -r["c"])
    c.sort(key=lambda r: -r["c"])
    slim = lambda rs: [{k: r[k] for k in ("code", "name", "r1", "c")} for r in rs]
    return {"total": sum(r["c"] for r in c), "n": len(c), "up": sum(x["chg1d"] > 0 for x in xs), "down": sum(x["chg1d"] < 0 for x in xs),
            "median": float(np.median([x["chg1d"] for x in xs])),
            "sec_up": [s for s in secs if s["c"] > 0][:4], "sec_down": [s for s in reversed(secs) if s["c"] < 0][:4],
            "top": slim([r for r in c if r["c"] > 0][:5]), "bottom": slim([r for r in reversed(c) if r["c"] < 0][:5])}


def _quad(mk: str, xs: list[dict], bench: dict) -> dict:
    """시총 상위 종목을 '한 달(20일)·이번 주(5일) 시장 대비'로 네 칸에 나눔."""
    b5, b20 = _n(bench.get("r5")), _n(bench.get("r20"))
    if b5 is None or b20 is None:
        return {}
    q = {"turn": [], "strong": [], "weak": [], "rest": []}
    for x in sorted(xs, key=lambda x: -x["mcap"])[:QUAD_TOP[mk]]:
        if _n(x.get("r5")) is None or _n(x.get("r20")) is None:
            continue
        w, m = x["r5"] - b5, x["r20"] - b20
        k = ("strong" if m >= 0 else "turn") if w >= 0 else ("rest" if m >= 0 else "weak")
        q[k].append({"code": x["code"], "name": x["name"], "r5": x["r5"], "r20": x["r20"], "w": w, "m": m})
    order = {"turn": lambda r: -r["w"], "strong": lambda r: -(r["w"] + r["m"]), "weak": lambda r: r["w"] + r["m"], "rest": lambda r: -r["m"]}
    return {"b5": b5, "b20": b20, **{k: {"n": len(v), "rows": [{a: r[a] for a in ("code", "name", "r5", "r20")} for r in sorted(v, key=order[k])[:6]]}
                                     for k, v in q.items()}}


CHECKS = {"KR": ["추세", "가치", "수급", "위원회", "업종"], "US": ["추세", "가치", "13F", "위원회", "업종"]}


def _agree(mk: str, sect: dict, strat: dict, com: list[dict]) -> dict:
    """여러 기능이 함께 좋게/나쁘게 보는 종목. 1 좋음 · -1 나쁨 · 0 중립 · None 자료 없음."""
    S = {}
    def put(code, name, k, v):
        S.setdefault(code, {"code": code, "name": name})[k] = v
    for k, lab in (("trend", "추세"), ("value", "가치")):
        for r in strat.get(k) or []:
            if r["market"] == mk:
                put(r["code"], r["name"], lab, {"매수": 1, "매도": -1}.get(r.get("signal"), 0))
                if mk == "US" and r.get("inst13"):
                    t = " ".join(r["inst13"])
                    put(r["code"], r["name"], "13F", 1 if "매수" in t and "매도" not in t else -1 if "매도" in t and "매수" not in t else 0)
    if mk == "KR":
        for r in strat.get("flow") or []:
            put(r["code"], r["name"], "수급", {"순매수 관심": 1, "순매도 관심": -1}.get(r.get("signal"), 0))
    for r in com or []:
        if r["market"] == mk:
            v = r.get("verdict") or {}
            put(r["code"], r["name"], "위원회", None if v.get("entry") in (None, "자료부족") else 1 if v["entry"] == "매수" else -1 if v.get("hold") == "매도" else 0)
    lab = {}
    for L in sect["markets"][mk]["levels"]:
        if L["key"] == "ind":
            for g in L["groups"]:
                for c in g.get("codes", []):
                    lab[c] = g.get("label") or ""
    rows = []
    for code, s in S.items():
        st = sect["stocks"].get(f"{mk}:{code}") or {}
        if mk == "US" and code in US_CLASS:
            continue
        s["업종"] = None if code not in lab else 1 if lab[code] in LEAD else -1 if lab[code] == "반짝 후 이탈" else 0
        v = [s.get(k) for k in CHECKS[mk]]
        rows.append({"code": code, "name": st.get("name") or s["name"], "v": v, "good": v.count(1), "bad": v.count(-1), "mcap": st.get("mcap") or 0, "r5": st.get("r5")})
    good = sorted([r for r in rows if r["good"] >= 3 and r["bad"] == 0], key=lambda r: (-r["good"], -r["mcap"]))
    bad = sorted([r for r in rows if r["bad"] >= 2 and r["good"] == 0], key=lambda r: (-r["bad"], -r["mcap"]))
    drop = lambda rs: [{k: r[k] for k in ("code", "name", "v", "good", "bad", "r5")} for r in rs[:7]]
    return {"cols": CHECKS[mk], "good": drop(good), "bad": drop(bad), "n_good": len(good), "n_bad": len(bad)}


def _themes(mk: str, sect: dict) -> list[dict]:
    L = next((lv for lv in sect["markets"][mk]["levels"] if lv["key"] == "theme"), None)
    xs = [{"name": g["name"].replace("(US)", "").strip(), "n": g["n"], "r1": g.get("r1"), "r5": g["r5"], "r20": g.get("r20"), "label": g.get("label") or ""}
          for g in (L or {}).get("groups", []) if _n(g.get("r5")) is not None and g["n"] >= 3]
    xs.sort(key=lambda g: -g["r5"])
    return xs[:5] + xs[-3:] if len(xs) > 8 else xs


def _flow(xs: list[dict]) -> dict:
    """국내 외국인·기관 순매수. 마지막 날짜가 기준일과 같은 종목만 하루 합계에 넣고, 몇 종목이 맞는지(수집률) 함께 표시."""
    fx = [x for x in xs if _n(x.get("f5")) is not None]
    if not fx:
        return {}
    by = {}
    for x in fx:
        b = by.setdefault(x.get("big") or "기타", [0.0, 0.0])
        b[0] += x["f5"]; b[1] += x.get("i5") or 0
    top = {}
    for x in fx:
        k, s_ = x.get("big") or "기타", x["f5"] + (x.get("i5") or 0)
        if k not in top or s_ > top[k][1]:
            top[k] = (x["name"], s_)
    secs = sorted(({"name": k, "f5": v[0], "i5": v[1], "s": v[0] + v[1], "top": top[k][0]} for k, v in by.items()), key=lambda r: -r["s"])
    stk = sorted(({"code": x["code"], "name": x["name"], "s": x["f5"] + (x.get("i5") or 0), "f5": x["f5"], "i5": x.get("i5")} for x in fx), key=lambda r: -r["s"])
    day = _mode_day([x.get("fday") for x in fx])
    d1 = [x for x in fx if day and x.get("fday") == day and _n(x.get("f1")) is not None]
    krx = sum(x.get("fsrc") == "krx" for x in fx)
    return {"day": day, "n": len(fx), "total": len(xs), "n_day": len(d1), "krx": krx,
            "f1": sum(x["f1"] for x in d1) if d1 else None, "i1": sum(x.get("i1") or 0 for x in d1) if d1 else None,
            "f5": sum(x["f5"] for x in fx), "i5": sum(x.get("i5") or 0 for x in fx),
            "sec_in": [s for s in secs if s["s"] > 0][:4], "sec_out": [s for s in reversed(secs) if s["s"] < 0][:4],
            "stk_in": [s for s in stk if s["s"] > 0][:5], "stk_out": [s for s in reversed(stk) if s["s"] < 0][:5]}


FAIL = [("KRX 수급 건너뜀", "KRX 수급 실패 → 네이버로 대체 (금액은 순매수량×종가 추정, 연기금·투신 구분 없음)"),
        ("금투협", "국내 증시자금(예탁금·신용잔고) 일부 수집 실패 → 이전 값"), ("NDX 목록", "나스닥100 목록 수집 실패 → 대체 목록"),
        ("국내 업종 분류를 받지 못함", "국내 업종 분류 실패 → DART 업종코드로 대체"), ("일본 요약", "일본 자료 수집 실패")]


IDX = ("KOSPI", "KOSDAQ", "SPX", "NDX", "SOX", "VIX")


def _index(cards: dict, keys, day: str | None = None, pday: str | None = None) -> list[dict]:
    """지수 카드. 종목 시세보다 기준일이 늦거나 직전 거래일 값이 빠진 지수는 하루 등락을 비워 잘못된 등락이 나오지 않게 함."""
    out = []
    for k in keys:
        c = cards.get(k) or {}
        if _n(c.get("last")) is not None:
            dt = c.get("date")
            out.append({"key": k, "name": c["name"], "last": c["last"], "r1": c.get("chg1d"), "r5": c.get("chg1w"), "mode": c.get("mode", "pct"),
                        "unit": c.get("unit"), "day": dt if isinstance(dt, str) else pd.Timestamp(dt).strftime("%Y-%m-%d")})
            x, sr = out[-1], c.get("series") or []
            if k in IDX and day and (x["day"] < day or (pday and x["day"] == day and len(sr) > 1 and sr[-2][0] != pday)):
                x.update(r1=None, bad=True)
    return out


def _live(mk: str, day: str | None, asof: str) -> bool:
    """기준일이 오늘이고 장이 아직 안 끝났으면 True → 화면에 '종가' 대신 '장중' 표시 (한국 15:40, 일본 15:40 KST 이후를 종가로 봄)."""
    return mk in ("KR", "JP") and bool(day) and day == asof[:10] and asof[11:16] < "15:40"


def headline(b: dict) -> list[str]:
    """아침 알림용 나라별 한 줄 (화면 맨 위 요약과 같은 내용)."""
    pc = lambda v: "-" if _n(v) is None else f"{v * 100:+.1f}%"
    nm = lambda gs: ", ".join(g["name"] for g in gs[:2]) or "없음"
    out = []
    for mk, ko in (("KR", "한국"), ("US", "미국")):
        m = (b.get("markets") or {}).get(mk)
        if not m:
            continue
        ix = " ".join(f"{x['name']} {pc(x['r1'])}" for x in m["index"][:2])
        s = f"{ko}({(m['day'] or '-')[5:]} {'장중' if m.get('live') else '종가'}): {ix} · 5일 주도 {nm(m['lead'])} / 약세 {nm(m['weak'])}"
        si = (m.get("flow") or {}).get("sec_in")
        out.append(s + (f" · 외국인+기관 5일 순매수 1위 {si[0]['name']}({si[0].get('top') or '-'} 등)" if si else ""))
    j = b.get("jp") or {}
    if j.get("index"):
        ss = [s for s in j.get("sectors") or [] if _n(s.get("ex5")) is not None]
        up, dn = [s for s in ss if s["ex5"] > 0], [s for s in reversed(ss) if s["ex5"] < 0]
        out.append(f"일본({j['day'][5:]} {'장중' if j.get('live') else '종가'}): " + " ".join(f"{x['name']} {pc(x['r1'])}" for x in j["index"]) +
                   f" · 5일 주도 {nm(up)} / 약세 {nm(dn)}")
    else:
        out.append("일본: 이번 실행에서 자료를 받지 못함")
    return out


def build(sect: dict, macro: dict, strat: dict, com: list[dict], jp: dict | None, warns: list[str], asof: str, mode: str | None = None) -> dict:
    cards = macro.get("cards") or {}
    out = {"asof": asof, "markets": {}}
    for mk, keys in (("KR", ("KOSPI", "KOSDAQ", "USDKRW", "KTB3Y")), ("US", ("SPX", "NDX", "SOX", "UST10Y", "VIX"))):
        if mk not in sect["markets"]:
            continue
        xs = _members(mk, sect)
        lead, weak = _groups(mk, sect)
        rg = (macro.get("regime") or {}).get(mk) or {}
        day, pday = _mode_day([x.get("day") for x in xs]), _mode_day([x.get("pday") for x in xs])
        out["markets"][mk] = {
            "day": _mode_day([x.get("day") for x in xs]) or _mode_day([r.get("asof") for r in strat.get("trend") or [] if r["market"] == mk]),
            "prev": pday, "index": _index(cards, keys, day, pday), "regime": {k: rg.get(k) for k in ("score", "label", "cls", "exposure")},
            "breadth": (macro.get("breadth") or {}).get(mk), "lead": lead, "weak": weak, "contrib": _contrib(xs),
            "quad": _quad(mk, xs, sect["markets"][mk].get("bench") or {}), "agree": _agree(mk, sect, strat, com), "themes": _themes(mk, sect)}
        if mk == "KR":
            out["markets"][mk]["flow"] = _flow(xs)
    for mk, m in out["markets"].items():
        m["live"] = _live(mk, m["day"], asof)
    if jp:
        out["jp"] = {**jp, "live": _live("JP", jp.get("day"), asof), "fx": _index(cards, ("JPYKRW",))}
    rt = sect.get("rising") or {}
    out["rising"] = {"day": rt.get("day"), "themes": [{k: t.get(k) for k in ("name", "reason", "new", "n", "avg", "type")} |
                                                      {"stocks": [{a: s.get(a) for a in ("code", "name", "chg")} for s in (t.get("stocks") or [])[:3]]}
                                                      for t in (rt.get("themes") or [])[:5]]}
    pend, liq = macro.get("pendulum") or {}, macro.get("liquidity") or {}
    out["mood"] = {"pendulum": {k: pend.get(k) for k in ("score", "rating")}, "liquidity": {k: liq.get(k) for k in ("score", "label")}}
    bad = ("실패", "건너뜀", "못함", "없음")
    out["fails"] = [msg for key, msg in FAIL if any(key in w and any(b in w for b in bad) for w in warns or [])]
    for mk, ko in (("KR", "한국"), ("US", "미국")):
        m = out["markets"].get(mk) or {}
        if m.get("day") and m.get("prev") and len(pd.bdate_range(m["prev"], m["day"])) > 2:
            out["fails"].append(f"{ko} 하루 등락은 {m['prev'][5:].replace('-', '/')} 종가 대비 (그 사이 평일은 휴장이거나 시세 누락)")
        nx = max((x["day"] for x in m.get("index") or [] if x["key"] in IDX), default=None)
        if mk == "US" and nx and m.get("day") and nx > m["day"]:
            out["fails"].append(f"{ko} 종목 시세가 {m['day'][5:].replace('-', '/')} 기준으로 지수({nx[5:].replace('-', '/')})보다 늦음 → 업종·종목 칸은 하루 전 값")
        old = [x["name"] for x in m.get("index") or [] if x.get("bad")]
        if old:
            out["fails"].append(f"{ko} 지수 {', '.join(old)}: 최신 자료가 아니어서 하루 등락을 비움")
    out["lines"] = headline(out)
    import home
    from util import safe
    out["home"] = safe(lambda: home.build(out, cards, mode, sect.get("stocks")), None, "홈 요약") or {}
    return out
