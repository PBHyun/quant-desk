"""모의매매·백테스트 공통 종목 선택 규칙 (2026-12 개정).
- 같은 회사 중복 제거: 미국 클래스주(GOOG/GOOGL, BRK-A/B …), 국내 우선주(삼성전자우 등)는 한 종목만
- 보유 버퍼: 상위 BASKET 안이면 편입, 이미 보유 중이면 BUFFER 위 안에 있는 한 유지 → 경계 종목 들락날락 방지
- 종목별 근거: 어떤 직원이 왜 사자/팔자를 냈는지 한 줄"""
import re

BASKET = 10      # 전략별 롱 상위 N (숏도 N)
# 딥 밸류 전용 가치 조건(그레이엄 기준, 미국은 시장 멀티플이 높아 완화): PER 상한, PER×PBR 상한
VALUE_GATE = {"KR": (15.0, 22.5), "US": (20.0, 40.0)}


def value_gate(r: dict) -> str | None:
    """딥 밸류 롱 후보 조건. 통과하면 None, 아니면 탈락 사유."""
    pe, pb = r.get("pe"), r.get("pb")
    mx_pe, mx_pp = VALUE_GATE.get(r.get("market"), (20.0, 40.0))
    if not pe or pe <= 0:
        return "적자 또는 PER 없음"
    if not pb or pb <= 0:
        return "자본잠식 또는 PBR 없음"
    if pe > mx_pe:
        return f"PER {pe:.1f}배 > {mx_pe:g}배"
    if pe * pb > mx_pp:
        return f"PER×PBR {pe * pb:.1f} > {mx_pp:g}"
    return None
BUFFER = 20      # 보유 종목은 이 순위 안이면 계속 보유
AG_KO = {"buffett": "버핏", "munger": "멍거", "graham": "그레이엄", "lynch": "린치", "druckenmiller": "드러켄밀러"}
# 같은 회사의 여러 상장 클래스 — 앞쪽(보통 의결권·거래량이 많은 쪽)을 남김
US_CLASS = {"GOOG": "GOOGL", "BRK-A": "BRK-B", "FOX": "FOXA", "NWS": "NWSA", "UA": "UAA", "LEN-B": "LEN",
            "HEI-A": "HEI", "BF-A": "BF-B", "Z": "ZG", "LBRDA": "LBRDK", "DISCB": "DISCK"}


def company_key(market: str, code: str, name: str = "") -> str:
    """같은 회사면 같은 키. 국내 우선주는 보통주 코드(끝자리 0), 미국은 클래스 표·이름(Class A/C 제거)로 묶음."""
    code = str(code)
    if market == "KR":
        if len(code) == 6 and not code.endswith("0"):
            return "KR:" + code[:5] + "0"
        return "KR:" + code
    if code in US_CLASS or code in US_CLASS.values():
        return "US:" + US_CLASS.get(code, code)
    nm = re.sub(r"\b(class|cl\.?)\s*[a-c]\b|[,.]|\b(inc|corp|corporation|co|ltd|plc|holdings?|group|the)\b", " ", (name or "").lower())
    nm = re.sub(r"\s+", " ", nm).strip()
    return "US:" + (nm or code)


def _keep_first(a: dict, b: dict) -> bool:
    """중복 두 종목 중 a 를 남길지: 점수 높은 쪽, 같으면 보통주·대표 클래스."""
    if abs(a["_s"] - b["_s"]) > 1e-9:
        return a["_s"] > b["_s"]
    ra, rb = a["code"], b["code"]
    if a["market"] == "KR":
        return ra.endswith("0")
    return ra in US_CLASS.values() or rb in US_CLASS


def dedupe(rows: list[dict], key: str) -> tuple[list[dict], list[dict]]:
    """같은 회사 중복 제거. 반환: (남은 행, 제외 기록 [{code,name,kept,kept_name,why}])"""
    best, dropped = {}, []
    for r in rows:
        r = {**r, "_s": r["conv"][key]["score"]}
        k = company_key(r["market"], r["code"], r.get("name", ""))
        if k not in best:
            best[k] = r
            continue
        a, b = (best[k], r) if _keep_first(best[k], r) else (r, best[k])
        best[k] = a
        same = abs(a["_s"] - b["_s"]) < 1e-9
        dropped.append({"code": b["code"], "name": b.get("name", b["code"]), "kept": a["code"], "kept_name": a.get("name", a["code"]),
                        "why": ("같은 회사의 다른 상장 주식(" + ("우선주" if a["market"] == "KR" else "클래스주") + ")이라 재무가 같아 "
                                + ("점수도 같음 → 보통주·대표 클래스만 남김" if same else "점수가 더 높은 쪽만 남김"))})
    return list(best.values()), dropped


def rank_pick(rows: list[dict], key: str, held: set | None = None, n: int = BASKET, buffer: int = BUFFER, short_ok: bool = True):
    """보유 버퍼 적용 선택. 반환: (선택 행 리스트, info {code: {"rank", "side", "why"}})"""
    held = held or set()
    rows = [r for r in rows if not r.get("abstained")]
    rows, dropped = dedupe(rows, key)
    info = {d["code"]: {"rank": None, "side": None, "why": f"제외: {d['kept_name']}({d['kept']})와 같은 회사 — {d['why']}"} for d in dropped}
    out = []
    for side, sgn in (("long", 1), ("short", -1)):
        if side == "short" and not short_ok:
            continue
        cand = sorted([r for r in rows if sgn * r["conv"][key]["score"] > 0], key=lambda r: -sgn * r["conv"][key]["score"])
        gate_fail = {}
        if key == "deep_value" and side == "long":   # 이름값: 가치 조건 통과 종목을 먼저, 모자라면 다음 순위로 채움
            ok, soft = [], []
            for r in cand:
                why = value_gate(r)
                if why is None:
                    ok.append(r)
                elif "적자" in why or "자본잠식" in why:
                    if r["code"] in held:
                        info[r["code"]] = {"rank": None, "side": None, "why": f"딥 밸류 제외({why}) → 편출"}
                else:
                    soft.append(r)
                    gate_fail[r["code"]] = why
            fill = soft[:max(0, n - len(ok))]          # 통과 종목이 N개 미만일 때만 다음 순위(배수 초과)로 채움
            for r in soft:
                if r["code"] in held and r not in fill:
                    info[r["code"]] = {"rank": None, "side": None, "why": f"딥 밸류 가치 조건 미달({gate_fail[r['code']]}) → 편출"}
            cand = ok + fill
        rank = {r["code"]: i + 1 for i, r in enumerate(cand)}
        keep = [r for r in cand if r["code"] in held and rank[r["code"]] <= buffer][:n]
        for r in cand:
            if len(keep) >= n:
                break
            if r not in keep and rank[r["code"]] <= n:
                keep.append(r)
        for r in cand:   # 버퍼로 남긴 종목 때문에 자리가 남으면 다음 순위로 채움
            if len(keep) >= n:
                break
            if r not in keep:
                keep.append(r)
        for r in keep:
            rk = rank[r["code"]]
            info[r["code"]] = {"rank": rk, "side": side,
                               "why": (f"{rk}위" + (f" (보유 유지: {buffer}위 안)" if rk > n else "")
                                       + (f" · 가치 조건 미달({gate_fail[r['code']]})이지만 통과 종목 부족으로 다음 순위 편입" if r["code"] in gate_fail else ""))
                               + " · " + reason_line(r)}
        for r in cand:
            if r["code"] in held and r not in keep:
                info[r["code"]] = {"rank": rank[r["code"]], "side": None, "why": f"{rank[r['code']]}위로 하락 ({buffer}위 밖) → 편출"}
        out += keep
    for c in held:
        if c not in info:
            info[c] = {"rank": None, "side": None, "why": "점수 방향 바뀜·기권 또는 대상 제외 → 편출"}
    return out, info


def reason_line(r: dict, top: int = 3) -> str:
    """'그레이엄 사자 65: 안전마진 +8% · 버핏 사자 98: ROE 평균 ≥15% …' (확신 큰 순)"""
    ag = r.get("agents") or {}
    items = []
    for a, s in ag.items():
        if s.get("abstained") or s.get("ab"):
            continue
        lab = s.get("label") or s.get("l") or ""
        conf = s.get("confidence", s.get("c"))
        rs = s.get("reasons") or ([s["r"]] if s.get("r") else [])
        val = abs(s.get("value", s.get("v", 0)) or 0)
        items.append((val, f"{AG_KO.get(a, a)} {lab}{f' {conf}' if conf is not None else ''}" + (f": {rs[0][:60]}" if rs else "")))
    items.sort(key=lambda x: -x[0])
    return " · ".join(t for _, t in items[:top]) or "근거 없음"
