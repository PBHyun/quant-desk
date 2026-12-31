"""AI 위원회 모의매매 (가짜 돈으로 실제 장에 돌리기).
운용 규칙 (2026-12 개정 — 매매 횟수 축소·근거 기록):
  - **2주 1회** 리밸런싱, 종목당 최대 25%, 총 노출 100%
  - 보유 버퍼: 상위 10위 안이면 편입, 보유 종목은 20위 안이면 유지 / 같은 회사(우선주·클래스주)는 한 종목만
  - 비중 허용 오차 ±2%p: 목표와 2%p 미만 차이면 수량 조정 안 함 (신규 편입·편출은 항상 체결)
  - NAV 가 고점 대비 −10% 이면 절반 규모, −20% 이면 전액 현금화 후 정지
    → 정지 4주 뒤 지수가 정지 당시보다 높으면 절반 규모로 재진입(고점 재설정)
  - 리밸런싱마다 종목별 근거(순위·직원 의견)와 신규/증액/감액/유지/편출을 장부에 기록
  - 주문은 결정 시점 이후 처음 생긴 봉의 '시가' ± 5bp 로 체결 (종가를 보고 그 종가에 사는 착시 방지)
  - 비중 0.5% 미만 추가매수는 보류 (축소·청산은 항상 체결)
국내: 매매수수료 0.015%, 매도 시 증권거래세 0.20%(설정값), 공매도 대신 롱 온리.
미국: 수수료 0, 롱숏/달러중립 전략은 실제 숏 포지션으로 계산.
모든 체결은 해시 체인 장부(state/paper_ledger.jsonl)에 남겨 사후 수정 여부를 검증할 수 있게 함."""
import hashlib
import json
import math
import os

import config as C
from datetime import date
from strategies.committee import MAX_POSITION, STRATEGIES
from strategies.portfolio import sector_cap
from strategies.selection import BASKET, BUFFER, rank_pick
from util import log, read_json, write_json

STATE = os.path.join(C.STATE_DIR, "paper.json")
LEDGER = os.path.join(C.STATE_DIR, "paper_ledger.jsonl")
CAPITAL = {"KR": 100_000_000, "US": 100_000}
REBAL_DAYS = 14          # 리밸런싱 간격(일) — 2주
BAND = 0.02              # 비중 허용 오차 (목표와 이보다 적게 다르면 조정 안 함)
RESUME_DAYS = 28         # 정지 후 재진입 검토까지 최소 기간
RULES_VER = 2            # 운용 규칙 버전 — 바뀌면 펀드를 원금으로 새로 시작(이전 기록은 archive 에 보관)
SPREAD = 0.0005
COMMISSION = {"KR": 0.00015, "US": 0.0}
SELL_TAX = {"KR": float(os.environ.get("QD_KR_SELL_TAX", 0.0020)), "US": 0.0}
HALVE_DD, STOP_DD, MIN_TRADE = 0.10, 0.20, 0.005


def blend(rows: list[dict], key: str) -> dict:
    """committee.convictions 의 score 로 목표 비중 (UI 의 blendWeights 와 동일)."""
    mode = STRATEGIES[key]["mode"]
    sc = {r["code"]: r["conv"][key]["score"] for r in rows}
    w = {}
    if mode == "dollar_neutral":
        L = sum(v for v in sc.values() if v > 0)
        S = -sum(v for v in sc.values() if v < 0)
        if L > 1e-9 and S > 1e-9:
            w = {t: s / (L if s > 0 else S) * 0.5 for t, s in sc.items()}
    else:
        G = sum(abs(v) for v in sc.values())
        if G > 1e-9:
            w = {t: s / G for t, s in sc.items()}
    return {t: max(-MAX_POSITION, min(MAX_POSITION, v)) for t, v in w.items() if abs(v) > 1e-9}


def _basket(rows: list[dict], key: str, held: set | None = None, short_ok: bool = True):
    """보유 버퍼·중복 제거 적용 후보 (selection.rank_pick). 반환: (행 리스트, 종목별 근거)"""
    return rank_pick(rows, key, held, BASKET, BUFFER, short_ok)


def _days(a: str | None, b: str) -> int:
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except Exception:  # noqa: BLE001
        return 10 ** 6


def _actions(targets: dict, cur_w: dict, info: dict) -> dict:
    """종목별 신규/증액/감액/유지/편출 + 근거."""
    out = {}
    for tk in set(targets) | {t for t, w in cur_w.items() if abs(w) > 1e-9}:
        w, w0 = targets.get(tk, 0.0), cur_w.get(tk, 0.0)
        if abs(w0) < 1e-9:
            act = "신규"
        elif abs(w) < 1e-9:
            act = "편출"
        elif abs(w - w0) < BAND:
            act = "유지"
        else:
            act = "증액" if abs(w) > abs(w0) else "감액"
        out[tk] = {"act": act, "w0": round(w0, 4), "w": round(w, 4), "why": (info.get(tk) or {}).get("why", "")}
    return out


def yearly_table(hist: list[dict], capital: float) -> list[dict]:
    """history(일별 NAV·벤치) → 연도별 수익률과 누적 수익률(시작 원금 대비, %)."""
    out, prev_n, prev_b = [], capital, capital
    by = {}
    for h in hist:
        by.setdefault(h["d"][:4], []).append(h)
    for y in sorted(by):
        last = by[y][-1]
        n, b = last["nav"], last.get("bench") or prev_b
        out.append({"year": int(y), "ret": n / prev_n - 1, "bench": b / prev_b - 1 if prev_b else None,
                    "cum": n / capital - 1, "bench_cum": b / capital - 1})
        prev_n, prev_b = n, b
    return out


def _hash(prev: str, rec: dict) -> str:
    return hashlib.sha256((prev + json.dumps(rec, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


def _ledger_tail() -> tuple[str, bool, int]:
    prev, ok, n = "GENESIS", True, 0
    if not os.path.exists(LEDGER):
        return prev, ok, n
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            h = rec.pop("hash")
            if rec.get("prev") != prev or _hash(prev, rec) != h:
                ok = False
            prev, n = h, n + 1
    return prev, ok, n


def _append(records: list[dict], prev: str) -> str:
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        for rec in records:
            rec = {**rec, "prev": prev}
            h = _hash(prev, rec)
            f.write(json.dumps({**rec, "hash": h}, ensure_ascii=False) + "\n")
            prev = h
    return prev


def replay() -> tuple[dict, dict]:
    """장부를 처음부터 다시 돌려 (보유 단가, 청산 기록)을 만든다.
    보유 {펀드: {종목: {qty, avg, since, cost, why}}} · 청산 {펀드: [{…}]}
    추가 진입은 가중평균, 일부 청산은 단가 유지, 방향이 바뀌면 청산 후 새 진입. 청산 손익은 수수료·세금을 뺀 값."""
    held: dict = {}
    closed: dict = {}
    why: dict = {}
    if not os.path.exists(LEDGER):
        return held, closed
    with open(LEDGER, encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            fid = r["fund"]
            if r["type"] == "reset":      # 규칙 개정 → 원금 재시작
                held[fid], closed[fid], why[fid] = {}, [], {}
            elif r["type"] == "rebalance":
                why[fid] = r.get("why") or {}
            if r["type"] != "trade":
                continue
            book, tk, q, p = held.setdefault(fid, {}), r["ticker"], r["qty"], r["price"]
            w, fee = why.get(fid, {}).get(tk, ""), r.get("cost") or 0.0
            h = book.get(tk)
            if h and h["qty"] * q < 0:    # 청산 (전량·일부·방향 전환)
                n = min(abs(q), abs(h["qty"]))
                sg = 1 if h["qty"] > 0 else -1
                c_in, c_out = h["cost"] * n / abs(h["qty"]), fee * n / abs(q)
                pnl = (p - h["avg"]) * n * sg - c_in - c_out
                closed.setdefault(fid, []).append({
                    "code": tk, "side": "long" if sg > 0 else "short", "qty": n, "full": n == abs(h["qty"]),
                    "in": round(h["avg"], 4), "out": p, "since": h["since"], "date": r["ts"], "days": _days(h["since"], r["ts"]),
                    "pnl": round(pnl, 2), "ret": round(pnl / (h["avg"] * n), 6), "why_in": h["why"], "why_out": w})
                h["cost"] -= c_in
                h["qty"] += n * -sg
                q, fee = q + n * sg, fee - c_out
                if h["qty"] == 0:
                    book.pop(tk)
                    h = None
            if q:                         # 신규·추가
                if h:
                    h["avg"] = (h["qty"] * h["avg"] + q * p) / (h["qty"] + q)
                    h["qty"] += q
                    h["cost"] += fee
                else:
                    book[tk] = {"qty": q, "avg": p, "since": r["ts"], "cost": fee, "why": w}
    return held, closed


def review(closed: list[dict]) -> dict:
    """청산 기록 요약: 건수·승률·평균 이익/손실·실현손익·평균 보유일."""
    win = [c["ret"] for c in closed if c["pnl"] > 0]
    los = [c["ret"] for c in closed if c["pnl"] <= 0]
    avg = lambda x: sum(x) / len(x) if x else None
    return {"n": len(closed), "win": len(win), "win_rate": len(win) / len(closed) if closed else None,
            "avg_win": avg(win), "avg_loss": avg(los), "pnl": round(sum(c["pnl"] for c in closed), 2),
            "days": avg([c["days"] for c in closed])}


def _nav(f: dict, px: dict) -> float:
    return f["cash"] + sum(sh * px.get(t, f["last_px"].get(t, 0)) for t, sh in f["pos"].items())


def run(com_rows: list[dict], prices: dict, bench: dict, today: str, iso_week: str, bars: dict | None = None,
        sector_of: dict | None = None, skip_markets: tuple = ()) -> dict:
    """prices: {(mk, code): 종가}, bars: {(mk, code): (최신 봉 날짜, 시가)}, bench: {mk: 지수}"""
    bars = bars or {}
    st = read_json(STATE, {}) or {}
    prev, ok, n_ledger = _ledger_tail()
    new_recs, alerts = [], []
    for mk in ("KR", "US"):
        if mk in skip_markets:   # 데이터가 부족한 시장은 이번 회차 건드리지 않음 (보유 유지)
            continue
        px = {c: p for (m, c), p in prices.items() if m == mk}
        mkt_date = max((b[0] for (m, _), b in bars.items() if m == mk), default=None)
        rows = [r for r in com_rows if r["market"] == mk and r["code"] in px]
        names = {r["code"]: r["name"] for r in rows}
        for key in STRATEGIES:
            fid = f"{key}_{mk}"
            old = st.get(fid)
            if old and old.get("rules_ver", 1) < RULES_VER:   # 규칙 개정 → 기존 펀드 보관 후 원금으로 재시작
                arc = st.setdefault("_archive", {})
                arc[f"{fid}_v{old.get('rules_ver', 1)}"] = {k: old.get(k) for k in ("start", "history", "status", "pos", "names", "cash")}
                nav_old = _nav(old, px)
                new_recs.append({"ts": today, "fund": fid, "type": "reset",
                                 "note": f"운용 규칙 v{RULES_VER} 적용 — 기존 펀드({old.get('start')}~, 평가 {nav_old:,.0f}, 수익률 {nav_old / CAPITAL[mk] - 1:+.1%}) 보관 후 원금으로 재시작"})
                alerts.append({"ts": today, "fund": fid, "kind": "status", "level": "info",
                               "title": f"[{STRATEGIES[key]['name']}·{mk}] 새 규칙으로 재시작", "lines": [new_recs[-1]["note"]]})
                st.pop(fid)
            f = st.get(fid) or {"id": fid, "rules_ver": RULES_VER, "strategy": key, "market": mk, "cash": float(CAPITAL[mk]), "pos": {}, "last_px": {},
                                "peak": float(CAPITAL[mk]), "start": today, "bench0": bench.get(mk), "status": "정상",
                                "last_rebal_week": None, "history": [], "names": {}}
            f["last_px"].update({t: px[t] for t in f["pos"] if t in px})
            status_before = f["status"]
            nav = _nav(f, px)
            f["peak"] = max(f["peak"], nav)
            dd = nav / f["peak"] - 1

            # (1) 지난번에 결정해 둔 주문을 '그 뒤 새로 생긴 봉의 시가'로 체결 (종가 보고 종가에 사는 착시 제거)
            pend = f.get("pending")
            if pend and mkt_date and mkt_date > pend["decided"]:
                f.pop("pending")
                targets, reason = pend["targets"], pend["reason"]
                tickers = set(targets) | set(f["pos"])
                fills = {}
                for tk in tickers:
                    b = bars.get((mk, tk))
                    fills[tk] = b[1] if b and b[0] > pend["decided"] and b[1] else px.get(tk, f["last_px"].get(tk))
                nav_open = f["cash"] + sum(sh * (fills.get(tk) or f["last_px"].get(tk, 0)) for tk, sh in f["pos"].items())
                orders = []
                for tk in tickers:
                    p = fills.get(tk)
                    if not p:
                        continue
                    w = targets.get(tk, 0)
                    want = math.floor(w * nav_open / p) if w >= 0 else -math.floor(-w * nav_open / p)
                    diff = want - f["pos"].get(tk, 0)
                    if diff == 0:
                        continue
                    cur = f["pos"].get(tk, 0)
                    if cur and want and (cur > 0) == (want > 0) and abs(diff * p) < BAND * nav_open:
                        continue   # 허용 오차 안: 수량 조정 생략 (매매 횟수 축소)
                    if abs(want) > abs(cur) and abs(diff * p) < MIN_TRADE * nav_open:
                        continue
                    orders.append((tk, diff, p))
                orders.sort(key=lambda o: o[1] > 0)  # 매도 먼저
                n_tr, lines = 0, []
                for tk, q, p in orders:
                    fill = p * (1 + SPREAD) if q > 0 else p * (1 - SPREAD)
                    gross = q * fill
                    cost = abs(gross) * COMMISSION[mk] + (abs(gross) * SELL_TAX[mk] if q < 0 else 0)
                    f["cash"] -= gross + cost
                    f["pos"][tk] = f["pos"].get(tk, 0) + q
                    if f["pos"][tk] == 0:
                        f["pos"].pop(tk)
                    f["last_px"][tk] = px.get(tk, p)
                    f["names"][tk] = names.get(tk, f["names"].get(tk, tk))
                    new_recs.append({"ts": today, "fund": fid, "type": "trade", "ticker": tk, "qty": q,
                                     "price": round(fill, 4), "cost": round(cost, 4), "basis": "시가"})
                    n_tr += 1
                    pxs = f"{fill:,.0f}원" if mk == "KR" else f"${fill:,.2f}"
                    lines.append(f"{'매수' if q > 0 else '매도'} {f['names'].get(tk, tk)} {abs(q):,}주 @ {pxs} (시가)")
                if n_tr:
                    alerts.append({"ts": today, "fund": fid, "kind": "rebalance", "level": "info",
                                   "title": f"[{STRATEGIES[key]['name']}·{mk}] {reason} — {n_tr}건 체결", "lines": lines})
                nav = _nav(f, px)

            # (2) 이번 실행에서 주문 결정 → 다음 새 봉 시가에 체결 예약
            targets, acts, resume = None, None, False
            if f["status"] == "정지" and "pending" not in f and _days(f.get("stop_date"), today) >= RESUME_DAYS \
                    and f.get("stop_bench") and bench.get(mk) and bench[mk] > f["stop_bench"]:
                resume = True   # 정지 4주 경과 + 지수가 정지 당시보다 높음 → 절반 규모로 재진입
                f["peak"] = nav
                dd = 0.0
            due = f.get("last_rebal_date") is None and f["last_rebal_week"] != iso_week or \
                f.get("last_rebal_date") is not None and _days(f["last_rebal_date"], today) >= REBAL_DAYS - 1
            if f["status"] != "정지" and dd <= -STOP_DD:
                f["status"] = "정지"
                f["stop_date"], f["stop_bench"] = today, bench.get(mk)
                targets, reason = {}, f"고점 대비 {dd:.1%} → 전액 현금화 (정지, {RESUME_DAYS}일 뒤 지수 회복 시 절반 재진입)"
                acts = _actions({}, {t: sh * px.get(t, f["last_px"].get(t, 0)) / nav for t, sh in f["pos"].items()} if nav else {},
                                {t: {"why": "손실 한도(−20%) 도달 → 전량 매도"} for t in f["pos"]})
            elif (resume or (f["status"] != "정지" and due)) and "pending" not in f:
                picked, info = _basket(rows, key, set(f["pos"]))   # 숏 후보도 넣어야 롱숏 전략 비중이 계산됨(국내는 아래에서 롱만 남김)
                targets = blend(picked, key)
                if mk == "KR":  # 국내는 공매도 대신 롱 온리
                    targets = {tk: w for tk, w in targets.items() if w > 0}
                targets, cut_log = sector_cap(targets, {c: s for (m, c), s in (sector_of or {}).items() if m == mk})
                for x in cut_log:
                    for tk in x.get("cut", []) if isinstance(x.get("cut"), list) else []:
                        info.setdefault(tk, {})["why"] = (info.get(tk, {}).get("why", "") + f" · 업종 상한({x['sector']})으로 축소").strip(" ·")
                scale = 0.5 if (dd <= -HALVE_DD or resume) else 1.0
                f["status"] = ("재개(절반)" if resume else "절반 운용") if scale < 1 else "정상"
                targets = {tk: w * scale for tk, w in targets.items()}
                cur_w = {t: sh * px.get(t, f["last_px"].get(t, 0)) / nav for t, sh in f["pos"].items()} if nav else {}
                acts = _actions(targets, cur_w, info)
                n_act = {a: sum(1 for v in acts.values() if v["act"] == a) for a in ("신규", "증액", "감액", "편출")}
                reason = f"{'재진입' if resume else '2주 리밸런싱'} ({len(targets)}종목{', 절반 규모' if scale < 1 else ''}" + \
                    (f", 업종 상한: {', '.join(x['sector'] for x in cut_log)}" if cut_log else "") + ") · " + \
                    " ".join(f"{a} {n}" for a, n in n_act.items() if n) if any(n_act.values()) else \
                    f"2주 리밸런싱 ({len(targets)}종목) · 변동 없음(허용 오차 안)"
            if targets is not None and mkt_date:
                f["last_rebal_week"] = iso_week
                f["last_rebal_date"] = today
                f["pending"] = {"targets": targets, "decided": mkt_date, "reason": reason}
                f["last_why"] = {"ts": today, "reason": reason, "acts": acts or {}}
                new_recs.append({"ts": today, "fund": fid, "type": "rebalance", "note": reason + " · 다음 시가 체결 예약",
                                 "targets": {tk: round(w, 4) for tk, w in targets.items()},
                                 "why": {tk: f"{v['act']} {v['w0']:.1%}→{v['w']:.1%} · {v['why']}" for tk, v in (acts or {}).items()}})
            if f["status"] != status_before:
                alerts.append({"ts": today, "fund": fid, "kind": "status", "level": "warn",
                               "title": f"[{STRATEGIES[key]['name']}·{mk}] 상태 변경: {status_before} → {f['status']}",
                               "lines": [f"NAV {nav:,.0f} · 고점 대비 {nav / f['peak'] - 1:.1%}"]})
            b0 = f.get("bench0") or bench.get(mk)
            f["bench0"] = b0
            point = {"d": today, "nav": round(nav, 2), "cash": round(f["cash"], 2),
                     "bench": round(CAPITAL[mk] * bench[mk] / b0, 2) if b0 and bench.get(mk) else None}
            f["history"] = [h for h in f["history"] if h["d"] != today] + [point]
            f["history"] = f["history"][-800:]
            st[fid] = f
    prev = _append(new_recs, prev)
    write_json(STATE, st)

    names_all = {(r["market"], r["code"]): r["name"] for r in com_rows}
    out, (basis, closed_all) = [], replay()
    for fid, f in st.items():
        if fid.startswith("_"):
            continue
        mk = f["market"]
        px = {c: p for (m, c), p in prices.items() if m == mk}
        nav = _nav(f, px)
        navs = [h["nav"] for h in f["history"]]
        peak, mdd = navs[0] if navs else nav, 0.0
        for v in navs:
            peak = max(peak, v)
            mdd = min(mdd, v / peak - 1)
        last_b = next((h["bench"] for h in reversed(f["history"]) if h.get("bench")), None)
        pos = [{"code": t, "name": f["names"].get(t, t), "shares": sh, "price": px.get(t, f["last_px"].get(t)),
                "value": sh * px.get(t, f["last_px"].get(t, 0)), "weight": sh * px.get(t, f["last_px"].get(t, 0)) / nav if nav else 0}
               for t, sh in f["pos"].items()]
        for p in pos:   # 매입가(공매도는 매도가)·수익률 — 장부 수량이 실제 보유와 다르면 표시하지 않음
            h = basis.get(fid, {}).get(p["code"]) or {}
            q, avg, since = h.get("qty"), h.get("avg"), h.get("since")
            p["why_in"] = h.get("why") or ""
            p["side"] = "short" if p["shares"] < 0 else "long"
            good = q == p["shares"] and avg and p["price"]
            p["avg"] = round(avg, 4) if good else None
            p["since"] = since if good else None
            p["pnl"] = round((p["price"] - avg) * p["shares"], 2) if good else None
            p["pnl_ret"] = round((p["price"] / avg - 1) * (1 if p["shares"] > 0 else -1), 6) if good else None
        pos.sort(key=lambda p: -abs(p["value"]))
        closed = [{**c, "name": f["names"].get(c["code"], c["code"]), "now": px.get(c["code"])} for c in reversed(closed_all.get(fid, []))]
        out.append({"closed": closed[:200], "review": review(closed), "desc": STRATEGIES[f["strategy"]]["desc"],
                    "pending": bool(f.get("pending")), "id": fid, "strategy": f["strategy"], "strategy_name": STRATEGIES[f["strategy"]]["name"], "market": mk,
                    "start": f["start"], "capital": CAPITAL[mk], "nav": nav, "ret": nav / CAPITAL[mk] - 1,
                    "bench_ret": (last_b / CAPITAL[mk] - 1) if last_b else None, "mdd": mdd, "status": f["status"],
                    "cash_w": f["cash"] / nav if nav else 1, "positions": pos,
                    "long_w": sum(p["weight"] for p in pos if p["weight"] > 0), "short_w": -sum(p["weight"] for p in pos if p["weight"] < 0), "history": f["history"],
                    "last_rebal_week": f["last_rebal_week"], "last_rebal_date": f.get("last_rebal_date"),
                    "yearly": yearly_table(f["history"], CAPITAL[mk]),
                    "last_why": {**(f.get("last_why") or {}), "names": {t: f["names"].get(t, names_all.get((mk, t), t)) for t in ((f.get("last_why") or {}).get("acts") or {})}}})
    recent = []
    if os.path.exists(LEDGER):
        with open(LEDGER, encoding="utf-8") as fh:
            lines = fh.readlines()[-200:]
        recent = [json.loads(x) for x in reversed(lines)]
    _, ok2, n2 = _ledger_tail()
    log.info("모의매매: 펀드 %d개, 장부 %d건 (무결성 %s)", len(out), n2, "OK" if ok2 else "깨짐")
    archive = []
    for k, a in (st.get("_archive") or {}).items():
        h = a.get("history") or []
        if h:
            cap = CAPITAL["KR" if "_KR" in k else "US"]
            archive.append({"id": k, "start": a.get("start"), "end": h[-1]["d"], "ret": h[-1]["nav"] / cap - 1,
                            "bench_ret": (h[-1]["bench"] / cap - 1) if h[-1].get("bench") else None})
    return {"funds": out, "archive": archive, "ledger_ok": ok2 and ok, "ledger_n": n2, "recent": recent, "alerts": alerts,
            "rules": {"sector_cap": C.SECTOR_CAP, "max_position": MAX_POSITION, "halve_dd": HALVE_DD, "stop_dd": STOP_DD, "spread_bps": SPREAD * 1e4,
                      "kr_commission": COMMISSION["KR"], "kr_sell_tax": SELL_TAX["KR"], "basket": BASKET, "min_trade": MIN_TRADE,
                      "buffer": BUFFER, "band": BAND, "rebal_days": REBAL_DAYS, "resume_days": RESUME_DAYS}}
