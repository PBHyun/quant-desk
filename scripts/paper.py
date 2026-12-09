"""AI 위원회 모의매매 (가짜 돈으로 실제 장에 돌리기).
원 저장소(virattt/ai-hedge-fund) 기본 운용 규칙을 따름:
  - 주 1회 리밸런싱 (그 주 첫 실행에서), 종목당 최대 25%, 총 노출 100%
  - NAV 가 고점 대비 −10% 이면 절반 규모로 운용, −20% 이면 전액 현금화 후 정지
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
from strategies.committee import MAX_POSITION, STRATEGIES
from strategies.portfolio import sector_cap
from util import log, read_json, write_json

STATE = os.path.join(C.STATE_DIR, "paper.json")
LEDGER = os.path.join(C.STATE_DIR, "paper_ledger.jsonl")
CAPITAL = {"KR": 100_000_000, "US": 100_000}
BASKET = 10              # 전략별 롱 후보 상위 N (숏 후보도 N)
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


def _basket(rows: list[dict], key: str) -> list[dict]:
    rows = [r for r in rows if not r.get("abstained")]
    longs = sorted([r for r in rows if r["conv"][key]["score"] > 0], key=lambda r: -r["conv"][key]["score"])[:BASKET]
    shorts = sorted([r for r in rows if r["conv"][key]["score"] < 0], key=lambda r: r["conv"][key]["score"])[:BASKET]
    return longs + shorts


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
            f = st.get(fid) or {"id": fid, "strategy": key, "market": mk, "cash": float(CAPITAL[mk]), "pos": {}, "last_px": {},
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
                    if abs(want) > abs(f["pos"].get(tk, 0)) and abs(diff * p) < MIN_TRADE * nav_open:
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
            targets = None
            if f["status"] != "정지" and dd <= -STOP_DD:
                f["status"] = "정지"
                targets, reason = {}, f"고점 대비 {dd:.1%} → 전액 현금화 (정지)"
            elif f["status"] != "정지" and f["last_rebal_week"] != iso_week and "pending" not in f:
                targets = blend(_basket(rows, key), key)
                if mk == "KR":  # 국내는 공매도 대신 롱 온리
                    targets = {tk: w for tk, w in targets.items() if w > 0}
                targets, cut_log = sector_cap(targets, {c: s for (m, c), s in (sector_of or {}).items() if m == mk})
                scale = 0.5 if dd <= -HALVE_DD else 1.0
                f["status"] = "절반 운용" if scale < 1 else "정상"
                targets = {tk: w * scale for tk, w in targets.items()}
                reason = f"주간 리밸런싱 ({len(targets)}종목{', 절반 규모' if scale < 1 else ''}" + \
                    (f", 업종 상한: {', '.join(x['sector'] for x in cut_log)}" if cut_log else "") + ")"
            if targets is not None and mkt_date:
                f["last_rebal_week"] = iso_week
                f["pending"] = {"targets": targets, "decided": mkt_date, "reason": reason}
                new_recs.append({"ts": today, "fund": fid, "type": "rebalance", "note": reason + " · 다음 시가 체결 예약",
                                 "targets": {tk: round(w, 4) for tk, w in targets.items()}})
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

    out = []
    for fid, f in st.items():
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
        pos.sort(key=lambda p: -abs(p["value"]))
        out.append({"pending": bool(f.get("pending")), "id": fid, "strategy": f["strategy"], "strategy_name": STRATEGIES[f["strategy"]]["name"], "market": mk,
                    "start": f["start"], "capital": CAPITAL[mk], "nav": nav, "ret": nav / CAPITAL[mk] - 1,
                    "bench_ret": (last_b / CAPITAL[mk] - 1) if last_b else None, "mdd": mdd, "status": f["status"],
                    "cash_w": f["cash"] / nav if nav else 1, "positions": pos,
                    "long_w": sum(p["weight"] for p in pos if p["weight"] > 0), "short_w": -sum(p["weight"] for p in pos if p["weight"] < 0), "history": f["history"],
                    "last_rebal_week": f["last_rebal_week"]})
    recent = []
    if os.path.exists(LEDGER):
        with open(LEDGER, encoding="utf-8") as fh:
            lines = fh.readlines()[-200:]
        recent = [json.loads(x) for x in reversed(lines)]
    _, ok2, n2 = _ledger_tail()
    log.info("모의매매: 펀드 %d개, 장부 %d건 (무결성 %s)", len(out), n2, "OK" if ok2 else "깨짐")
    return {"funds": out, "ledger_ok": ok2 and ok, "ledger_n": n2, "recent": recent, "alerts": alerts,
            "rules": {"sector_cap": C.SECTOR_CAP, "max_position": MAX_POSITION, "halve_dd": HALVE_DD, "stop_dd": STOP_DD, "spread_bps": SPREAD * 1e4,
                      "kr_commission": COMMISSION["KR"], "kr_sell_tax": SELL_TAX["KR"], "basket": BASKET, "min_trade": MIN_TRADE}}
