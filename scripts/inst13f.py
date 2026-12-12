"""13F 기관 포트폴리오 분석: 분기마다 같은 그룹(헤지펀드 / 장기·주식형) 펀드들이
함께 산 종목·함께 판 종목, 주목할 변화, 펀드별 상위 보유와 비중 이력을 만든다.
주식(SH)만 비중 계산, 옵션(풋·콜)은 따로 표시. 13F 는 분기말 후 최대 45일 지연 공시 · 롱 포지션만 공시."""
import re
from collections import defaultdict

import config as C

ADD, TRIM = 0.20, -0.20          # 주식 수 ±20% 이상 변화를 '증가/감소'로
NOTABLE_W = {"guru": 0.02, "hedge": 0.02}      # 헤지펀드: 신규·청산을 '주목'으로 볼 최소 비중
DELTA_W = {"guru": 0.03, "hedge": 0.03}        # 헤지펀드: 비중 급증·급감 기준(%p)
NOTABLE_USD = 5e8                # 장기·주식형(수천 종목 보유): 비중 대신 금액 — 신규·청산·증감 $5억 이상


def _prev_q(p: str, periods: list[str]) -> str | None:
    earlier = [x for x in periods if x < p]
    return earlier[-1] if earlier else None


def _fund_pair(now: dict, prev: dict):
    eq1, eq0 = now["eq"], prev["eq"]
    t1, t0 = sum(v[0] for v in eq1.values()) or 1, sum(v[0] for v in eq0.values()) or 1
    out = {}
    for cu in set(eq1) | set(eq0):
        v1, s1 = eq1.get(cu, [0, 0])
        v0, s0 = eq0.get(cu, [0, 0])
        px = v1 / s1 if s1 else (v0 / s0 if s0 else 0)
        if s0 <= 0 and s1 > 0:
            act = "신규"
        elif s1 <= 0 and s0 > 0:
            act = "청산"
        elif s0 > 0:
            r = s1 / s0 - 1
            act = "증가" if r >= ADD else "감소" if r <= TRIM else "유지"
        else:
            continue
        out[cu] = {"act": act, "w1": v1 / t1, "w0": v0 / t0, "dv": (s1 - s0) * px, "v1": v1, "v0": v0,
                   "sh_chg": (s1 / s0 - 1) if s0 else None}
    return out, t1, len(eq1)


def _opt_pair(now: dict, prev: dict) -> list[tuple]:
    """옵션(기초자산 명목가) 변화: (cusip, 종류, 동작, 지금, 전) — 신규·증가(+20%↑)·청산."""
    o1, o0 = now.get("opt") or {}, prev.get("opt") or {}
    out = []
    for cu in set(o1) | set(o0):
        for i, kind in ((0, "풋"), (1, "콜")):
            a, b = (o1.get(cu) or [0, 0])[i], (o0.get(cu) or [0, 0])[i]
            if a > 0 and b <= 0:
                out.append((cu, kind, "신규", a, b))
            elif a > 0 and b > 0 and a / b - 1 >= ADD:
                out.append((cu, kind, "증가", a, b))
            elif a <= 0 and b > 0:
                out.append((cu, kind, "청산", a, b))
    return out


_SUFFIX = re.compile(r"\b(INC|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|NEW|HLDGS|HOLDINGS|GROUP|SA|NV|AG|SPA|LLC|LP|THE|CL [A-Z]|CLASS [A-Z])\b")


def _norm(n: str) -> str:
    n = re.sub(r"[^A-Z0-9 ]", " ", (n or "").upper())
    return re.sub(r"\s+", "", _SUFFIX.sub(" ", n))      # 공백까지 지움: 'EXXON MOBIL' = 'EXXONMOBIL (HOLDINGS)'



def _merge_issuers(st: dict, names: dict, tick: dict) -> tuple[dict, dict]:
    """같은 회사가 CUSIP 만 바뀐 경우(지주사 전환 등, 예: 엑손모빌 → ExxonMobil Holdings)나 클래스주(GOOGL·GOOG)가
    '전량 매도 + 신규 편입'으로 따로 잡히지 않도록 정리한 회사명 기준으로 묶음. 대표 CUSIP 은 티커가 있는 것."""
    key_of, rep, allc = {}, {}, set()
    for f in st.values():
        for q in f.values():
            allc.update(q.get("eq", {}))
            allc.update(q.get("opt", {}))
    n2t = {}
    for cu in allc:                      # 이름 → 티커 (티커가 알려진 CUSIP 기준) — 옛 CUSIP 도 같은 티커로 모이게
        n = _norm(names.get(cu, ""))
        if tick.get(cu) and n:
            n2t.setdefault(n, tick[cu])
    for f in st.values():
        for q in f.values():
            for cu in list(q.get("eq", {})) + list(q.get("opt", {})):
                if cu not in key_of:
                    n = _norm(names.get(cu, ""))
                    raw = (names.get(cu) or "").upper()
                    fund_like = re.search(r"\b(ETF|TRUST|TR|FUND|FD|SPDR|ISHARES|INVESCO|PROSHARES|SERIES)\b", raw)
                    # 회사명 기준 (보통·클래스주·CUSIP 변경을 한 종목으로). ETF·신탁은 같은 운용사 이름을 공유하므로 CUSIP 그대로
                    k = (tick.get(cu) or cu) if fund_like else (n or tick.get(cu) or cu)
                    key_of[cu] = k
                    if k not in rep or (tick.get(cu) and not tick.get(rep[k])):
                        rep[k] = cu
    out = {}
    for fk, f in st.items():
        out[fk] = {}
        for p, q in f.items():
            eq, opt = {}, {}
            for cu, (v, sh) in (q.get("eq") or {}).items():
                c2 = rep[key_of[cu]]
                e = eq.setdefault(c2, [0, 0])
                e[0] += v
                e[1] += sh
            for cu, (pv, cv) in (q.get("opt") or {}).items():
                c2 = rep[key_of[cu]]
                o = opt.setdefault(c2, [0, 0])
                o[0] += pv
                o[1] += cv
            out[fk][p] = {**q, "eq": eq, "opt": opt}
    return out, rep


def analyze(data: dict, tick: dict | None = None) -> dict:
    st, names, meta = data.get("state") or {}, data.get("names") or {}, data.get("meta") or {}
    st, _ = _merge_issuers(st, names, tick or {})
    tick = tick or {}
    nm = lambda cu: names.get(cu, cu)
    tk = lambda cu: tick.get(cu) or ""
    res = {"groups": {}, "cusips": {}}        # 순서 있는 집합(dict): 화면 위쪽 목록의 CUSIP 부터 티커를 찾도록
    for grp in ("guru", "hedge", "longonly"):
        funds = [k for k, m in meta.items() if m.get("group") == grp and st.get(k)]
        periods = sorted({p for k in funds for p in st[k]})
        quarters, fund_cards = {}, []
        for q in periods[1:]:
            agg = defaultdict(lambda: {"buy": [], "sell": [], "h1": 0, "h0": 0, "dv_buy": 0.0, "dv_sell": 0.0})
            oagg = defaultdict(lambda: {"풋": [], "콜": [], "풋청산": [], "콜청산": [], "put": 0.0, "call": 0.0})
            big_new, big_exit, w_up, w_dn, n_f = [], [], [], [], 0
            for k in funds:
                p0 = _prev_q(q, sorted(st[k]))
                if q not in st[k] or not p0:
                    continue
                pair, tot, npos = _fund_pair(st[k][q], st[k][p0])
                n_f += 1
                lab = meta[k]["label"]
                eq_now = st[k][q]["eq"]
                for cu, kind, act, a, b in _opt_pair(st[k][q], st[k][p0]):
                    o = oagg[cu]
                    if act == "청산":
                        o[kind + "청산"].append([lab, act, b])
                    else:
                        # 풋인데 같은 펀드가 그 종목 주식도 들고 있으면 '헤지 추정', 아니면 '하락 베팅'
                        hedge = kind == "풋" and (eq_now.get(cu) or [0])[0] > 0
                        o[kind].append([lab, act, a, "헤지" if hedge else ("하락 베팅" if kind == "풋" else "")])
                        o["put" if kind == "풋" else "call"] += a
                for cu, x in pair.items():
                    a = agg[cu]
                    a["h1"] += x["v1"] > 0
                    a["h0"] += x["v0"] > 0
                    if x["act"] in ("신규", "증가"):
                        a["buy"].append([lab, x["act"], round(x["w1"], 4)])
                        a["dv_buy"] += max(x["dv"], 0)
                    elif x["act"] in ("청산", "감소"):
                        a["sell"].append([lab, x["act"], round(x["w0"], 4)])
                        a["dv_sell"] += min(x["dv"], 0)
                    row = {"fund": lab, "cusip": cu, "name": nm(cu), "ticker": tk(cu), "w1": x["w1"], "w0": x["w0"], "act": x["act"],
                           "v1": x["v1"], "v0": x["v0"], "dv": x["dv"]}
                    if grp != "longonly":
                        if x["act"] == "신규" and x["w1"] >= NOTABLE_W[grp]: big_new.append(row)
                        if x["act"] == "청산" and x["w0"] >= NOTABLE_W[grp]: big_exit.append(row)
                        if x["w1"] - x["w0"] >= DELTA_W[grp] and x["act"] != "신규": w_up.append(row)
                        if x["w0"] - x["w1"] >= DELTA_W[grp] and x["act"] != "청산": w_dn.append(row)
                    else:
                        if x["act"] == "신규" and x["v1"] >= NOTABLE_USD: big_new.append(row)
                        if x["act"] == "청산" and x["v0"] >= NOTABLE_USD: big_exit.append(row)
                        if x["dv"] >= NOTABLE_USD and x["act"] != "신규": w_up.append(row)
                        if x["dv"] <= -NOTABLE_USD and x["act"] != "청산": w_dn.append(row)
            rows = [{"cusip": cu, "name": nm(cu), "ticker": tk(cu), "n_buy": len(a["buy"]), "n_sell": len(a["sell"]),
                     "dv_buy": a["dv_buy"], "dv_sell": a["dv_sell"], "holders": a["h1"], "holders_prev": a["h0"],
                     "buy": a["buy"], "sell": a["sell"]} for cu, a in agg.items()]
            cbuy = sorted([r for r in rows if r["n_buy"] >= 2], key=lambda r: (-r["n_buy"] + r["n_sell"] * 0.5, -r["dv_buy"]))[:30]
            csell = sorted([r for r in rows if r["n_sell"] >= 2], key=lambda r: (-r["n_sell"] + r["n_buy"] * 0.5, r["dv_sell"]))[:30]
            contested = sorted([r for r in rows if r["n_buy"] >= 2 and r["n_sell"] >= 2], key=lambda r: -(r["n_buy"] + r["n_sell"]))[:15]
            hold_up = sorted([r for r in rows if r["holders"] - r["holders_prev"] >= 2], key=lambda r: -(r["holders"] - r["holders_prev"]))[:15]
            hold_dn = sorted([r for r in rows if r["holders_prev"] - r["holders"] >= 2], key=lambda r: r["holders"] - r["holders_prev"])[:15]
            orows = [{"cusip": cu, "name": nm(cu), "ticker": tk(cu), "puts": o["풋"], "calls": o["콜"], "put_exit": o["풋청산"],
                      "call_exit": o["콜청산"], "put_amt": o["put"], "call_amt": o["call"]} for cu, o in oagg.items()]
            opt_put = sorted([r for r in orows if r["puts"]], key=lambda r: (-len(r["puts"]), -r["put_amt"]))[:15]
            opt_call = sorted([r for r in orows if r["calls"]], key=lambda r: (-len(r["calls"]), -r["call_amt"]))[:15]
            opt_exit = sorted([r for r in orows if r["put_exit"] or r["call_exit"]],
                              key=lambda r: -(len(r["put_exit"]) + len(r["call_exit"])))[:15]
            for lst in (cbuy, csell, contested, hold_up, hold_dn, big_new, big_exit, w_up, w_dn, opt_put, opt_call, opt_exit):
                res["cusips"].update({r["cusip"]: 1 for r in lst})
            quarters[q] = {"n_funds": n_f, "cons_buy": cbuy, "cons_sell": csell, "contested": contested,
                           "holders_up": hold_up, "holders_down": hold_dn,
                           "big_new": sorted(big_new, key=lambda r: -(r["w1"] if grp != "longonly" else r["v1"]))[:25],
                           "big_exit": sorted(big_exit, key=lambda r: -(r["w0"] if grp != "longonly" else r["v0"]))[:25],
                           "w_up": sorted(w_up, key=lambda r: -((r["w1"] - r["w0"]) if grp != "longonly" else r["dv"]))[:25],
                           "w_dn": sorted(w_dn, key=lambda r: ((r["w1"] - r["w0"]) if grp != "longonly" else r["dv"]))[:25],
                           "opt_put": opt_put, "opt_call": opt_call, "opt_exit": opt_exit}
        for k in funds:
            ps = sorted(st[k])
            last, prev = ps[-1], (ps[-2] if len(ps) > 1 else None)
            eq = st[k][last]["eq"]
            tot = sum(v[0] for v in eq.values()) or 1
            pair = _fund_pair(st[k][last], st[k][prev])[0] if prev else {}
            top = sorted(eq.items(), key=lambda kv: -kv[1][0])[:10]
            hist = []
            for cu, _ in top:
                ws = []
                for p in ps:
                    e = st[k][p]["eq"]
                    t = sum(v[0] for v in e.values()) or 1
                    ws.append(round(e.get(cu, [0])[0] / t, 4))
                hist.append(ws)
            opt = st[k][last].get("opt") or {}
            opts = sorted(opt.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:5]
            turnover = sum(abs(x["w1"] - x["w0"]) for x in pair.values()) / 2 if pair else None
            res["cusips"].update({cu: 1 for cu, _ in top})
            res["cusips"].update({cu: 1 for cu, _ in opts})
            fund_cards.append({"key": k, "label": meta[k]["label"], "edgar_name": meta[k].get("edgar_name"), "period": last,
                               "profile": list(C.GURU_PROFILE.get(k) or []) or None,
                               "filed": st[k][last].get("filed"), "periods": ps, "total": tot, "n_pos": len(eq),
                               "top10_w": sum(v[0] for _, v in top) / tot, "turnover": turnover,
                               "top": [{"cusip": cu, "name": nm(cu), "ticker": tk(cu), "w": v[0] / tot, "value": v[0],
                                        "act": (pair.get(cu) or {}).get("act", "-"), "dw": ((pair.get(cu) or {}).get("w1", 0) - (pair.get(cu) or {}).get("w0", 0)) if pair else None,
                                        "hist": h} for (cu, v), h in zip(top, hist)],
                               "options": [{"cusip": cu, "name": nm(cu), "ticker": tk(cu), "put": o[0], "call": o[1]} for cu, o in opts]})
        latest = max((f["period"] for f in fund_cards), default=None)
        for f in fund_cards:
            f["stale"] = bool(latest and f["period"] < latest)    # 최신 분기 공시가 없는 펀드 (예: 등록 해지)
        fund_cards.sort(key=lambda f: (f["stale"], -f["total"]))
        res["groups"][grp] = {"periods": sorted(quarters), "quarters": quarters, "funds": fund_cards,
                              "missing": [m["label"] for k, m in meta.items() if m.get("group") == grp and not st.get(k)]}
    res["cusips"] = list(res["cusips"])
    return res


def ticker_tags(res: dict) -> dict:
    """최신 분기 '함께 산·판' 결과를 티커별 태그로: {티커: ['13F 헤지펀드 3곳 매수', ...]} (2곳 이상만)."""
    lab = {"guru": "거장 펀드", "hedge": "헤지펀드", "longonly": "운용사"}
    out = {}
    for grp, g in (res.get("groups") or {}).items():
        if not g.get("periods"):
            continue
        q = g["quarters"][g["periods"][-1]]
        qn = g["periods"][-1]
        qn = f"{qn[2:4]}Q{(int(qn[5:7]) + 2) // 3}"
        for r in q.get("cons_buy", []):
            if r.get("ticker"):
                out.setdefault(r["ticker"], []).append(f"13F {lab[grp]} {r['n_buy']}곳 매수({qn})")
        for r in q.get("cons_sell", []):
            if r.get("ticker"):
                out.setdefault(r["ticker"], []).append(f"13F {lab[grp]} {r['n_sell']}곳 매도({qn})")
    return out


def fill_tickers(res: dict, tick: dict) -> dict:
    """분석 후 티커 매핑을 채움(목록에 나온 CUSIP 만 OpenFIGI 조회)."""
    def walk(o):
        if isinstance(o, dict):
            if "cusip" in o and not o.get("ticker"):
                o["ticker"] = tick.get(o["cusip"]) or ""
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(res["groups"])
    res.pop("cusips", None)
    return res
