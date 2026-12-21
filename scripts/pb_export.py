"""PB 투자 터미널(PB-Investment-Terminal_C)용 요약 내보내기 → state/pb_export.json.

Quant Desk 화면(docs/data)은 Pages에만 올라가 다른 도구가 읽기 어렵다. 그래서 종목별 신호·섹터 상태만
작게 추려 state/ 에 저장한다(Actions가 커밋 → raw.githubusercontent.com 으로 읽힘).
여기 담기는 값은 이미 공개 대시보드에 나오는 것뿐이다(개인 보유정보 없음).
"""
from __future__ import annotations

import math


def _n(x, d=2):
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, d)


def _strat(r: dict) -> dict:
    return {"buy": _n(r.get("buy"), 1), "sell": _n(r.get("sell"), 1), "sig": r.get("signal"),
            "entry": _n(r.get("entry")), "stop": _n(r.get("stop")), "target": _n(r.get("target")), "rr": _n(r.get("rr")),
            "tags": (r.get("tags") or [])[:4]}


def build(asof: str, out: dict, com_rows: list, sect: dict | None) -> dict:
    stocks: dict = {}

    def rec(mk, code, name):
        return stocks.setdefault(f"{mk}:{code}", {"name": name})

    for key in ("trend", "value"):
        for r in out.get(key, []):
            x = rec(r["market"], r["code"], r.get("name"))
            x[key] = _strat(r)
            if r.get("earnings"):
                x["earn"] = str(r["earnings"])[:10]   # 다음 실적 발표일(Quant Desk 실적 일정)
    for r in out.get("flow", []):
        rec("KR", r["code"], r.get("name"))["flow"] = {k: _n(r.get(k), 3) if isinstance(r.get(k), float) else r.get(k)
                                                       for k in ("int5", "int20", "f_int5", "i_int5", "both_run", "flow_asof")}
    for r in com_rows:
        v = r.get("verdict") or {}
        rec(r["market"], r["code"], r.get("name"))["committee"] = {
            "entry": v.get("entry"), "hold": v.get("hold"), "entry_score": v.get("entry_score"), "hold_score": v.get("hold_score"),
            "bull": r.get("n_bull"), "bear": r.get("n_bear"), "pricey": r.get("n_price")}
    sectors = {}
    if sect:
        for code_key, x in (sect.get("stocks") or {}).items():
            if code_key in stocks or x.get("mk") == "KR":
                s = stocks.setdefault(code_key, {"name": x.get("name")})
                s["sector"] = {"big": x.get("big"), "ind": x.get("ind"), "r20": _n(x.get("r20")), "off_hi": _n(x.get("off_hi")),
                               "tv_chg": _n(x.get("tv_chg"))}
        import os
        import config as C
        from util import read_json
        lst = ((read_json(os.path.join(C.STATE_DIR, "kr_listing.json"), {}) or {}).get("items")) or {}
        def _kq(codes):
            ms = [(lst.get(c) or {}).get("market") for c in codes or []]
            ms = [m for m in ms if m]
            return round(sum(m == "KOSDAQ" for m in ms) / len(ms), 2) if ms else None
        for mk, M in (sect.get("markets") or {}).items():
            levels = {}
            for L in M.get("levels", []):
                if L["key"] not in ("big", "ind"):
                    continue
                levels[L["key"]] = [{"name": g.get("name"), "label": g.get("label"), "n": g.get("n"), "r5": _n(g.get("r5")),
                                     "r20": _n(g.get("r20")), "r60": _n(g.get("r60")), "up20": _n(g.get("up20")),
                                     "f20": _n(g.get("f20"), 0), "i20": _n(g.get("i20"), 0),
                                     "top": [c for c in (g.get("codes") or [])[:5]],
                                     "kosdaq_share": _kq(g.get("codes")) if mk == "KR" else None} for g in L.get("groups", [])]
            sectors[mk] = levels
    return {"asof": asof, "src": "Quant Desk (https://pbhyun.github.io/quant-desk/)",
            "note": "규칙 기반 계산·투자 권유 아님. trend/value: 0~100 매수·매도 점수와 신호, committee: 신규 진입(매수/관망/회피)·보유(보유/매도)",
            "stocks": stocks, "sectors": sectors}
