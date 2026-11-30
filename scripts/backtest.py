"""국내 AI 위원회 백테스트 — DART 과거 공시를 '접수일 기준'으로만 사용 (Point-in-Time).
각 리밸런싱 날짜 t 에, 그날까지 접수된 사업보고서·분기보고서만으로 재무 스냅샷을 만들고
5인 판단 → 전략 블렌드 → 모의매매와 같은 규칙(주간·25%·−10% 절반·−20% 정지·비용)으로 운용.

한계(화면에도 표시):
- 유니버스는 '현재' 시총 상위 종목 → 생존자 편향(상장폐지·탈락 종목 누락)으로 성과가 좋게 나올 수 있음
- 공시 정정(재작성) 전 원본 수치는 반영 못 함, 체결은 종가 기준"""
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

import config as C
import data_dart as DD
from paper import BASKET, COMMISSION, HALVE_DD, MIN_TRADE, SELL_TAX, SPREAD, blend, _basket
from strategies import committee
from util import log, now_kst, read_json, safe, write_json

HIST_DIR = os.path.join(C.STATE_DIR, "dart_hist")
YEARS_BACK = int(os.environ.get("QD_BT_YEARS", 3))
FETCH_PER_RUN = int(os.environ.get("QD_BT_FETCH", 80))
CAPITAL = 100_000_000
STOP_DD = 0.20
HORIZON = {"buffett": 252, "munger": 252, "graham": 252, "lynch": 252, "druckenmiller": 126}
Q_CODES = (("11013", "03"), ("11012", "06"), ("11014", "09"))


# ------------------------------------------------------------ 과거 공시 수집 (영구 캐시)
def _extract(rows: list, cols: list[str]) -> dict:
    d = DD._cols(rows, cols)
    rcept = (rows[0].get("rcept_no") or "")[:8]
    return {"rcept": rcept, "cols": dict(zip(cols, d))}


def fetch_hist(code: str, cmap: dict) -> dict | None:
    corp = cmap.get(code)
    if not corp:
        return None
    path = os.path.join(HIST_DIR, f"{code}.json")
    h = read_json(path, {"reports": {}}) or {"reports": {}}
    y = now_kst().year
    want = [(yr, "11011") for yr in range(y - YEARS_BACK - 3, y)] + \
           [(yr, qc) for yr in range(y - YEARS_BACK - 1, y + 1) for qc, _ in Q_CODES]
    changed = False
    for yr, rc in want:
        k = f"{yr}_{rc}"
        cur = h["reports"].get(k)
        # 확정된 과거 보고서는 다시 받지 않음. '없음'은 최근 2년만 재시도
        if cur is not None and (cur != "none" or yr < y - 1):
            continue
        rows = safe(lambda: DD._report(corp, yr, rc), None, f"DART 과거 {code} {k}")
        if rows:
            cols = ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"] if rc == "11011" else \
                   ["thstrm_amount", "thstrm_add_amount", "frmtrm_amount", "frmtrm_add_amount"]
            h["reports"][k] = _extract(rows, cols)
        else:
            h["reports"][k] = "none"
        changed = True
    if changed:
        h["ts"] = now_kst().isoformat()
        write_json(path, h)
    return h


def collect_hist(codes: list[str]) -> dict[str, dict]:
    os.makedirs(HIST_DIR, exist_ok=True)
    have = {c: read_json(os.path.join(HIST_DIR, f"{c}.json")) for c in codes}
    todo = [c for c in codes if not have.get(c) or (now_kst() - pd.Timestamp(have[c].get("ts", "2000-01-01"))).days > 30][:FETCH_PER_RUN]
    if todo and os.environ.get("DART_API_KEY"):
        cmap = DD.corp_map()
        with ThreadPoolExecutor(3) as ex:
            for c, h in zip(todo, ex.map(lambda c: fetch_hist(c, cmap), todo)):
                if h:
                    have[c] = h
    log.info("DART 과거공시: 보유 %d / 이번 수집 %d", sum(1 for v in have.values() if v), len(todo))
    return {c: h for c, h in have.items() if h}


# ------------------------------------------------------------ 시점 기준 스냅샷
def pit_periods(h: dict, date: str) -> list[dict] | None:
    """date(YYYYMMDD) 까지 접수된 보고서만으로 최신순 기간 목록."""
    rep = {k: v for k, v in h["reports"].items() if v != "none" and v.get("rcept") and v["rcept"] <= date}
    annual = sorted([(int(k[:4]), v) for k, v in rep.items() if k.endswith("11011")], key=lambda x: -x[0])
    if not annual:
        return None
    fy, a = annual[0]
    cols = a["cols"]
    periods = [DD._derive(cols[c], f"{fy - i}.12") for i, c in enumerate(["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"])
               if cols.get(c, {}).get("revenue") is not None]
    qs = [(code, mm) for code, mm in reversed(Q_CODES) if f"{fy + 1}_{code}" in rep]
    if qs:
        code, mm = qs[0]
        q = rep[f"{fy + 1}_{code}"]["cols"]
        ttm = {}
        for k, *_ in DD.ACCOUNTS:
            if k in DD.FLOW:
                ytd = q["thstrm_add_amount"].get(k) if q["thstrm_add_amount"].get(k) is not None else q["thstrm_amount"].get(k)
                pytd = q["frmtrm_add_amount"].get(k) if q["frmtrm_add_amount"].get(k) is not None else q["frmtrm_amount"].get(k)
                base = cols["thstrm_amount"].get(k)
                ttm[k] = base + ytd - pytd if None not in (base, ytd, pytd) else None
            else:
                ttm[k] = q["thstrm_amount"].get(k)
        if ttm.get("revenue") is not None:
            periods.insert(0, DD._derive(ttm, f"TTM {fy + 1}.{mm}"))
    if len(periods) < 4 and len(annual) > 1:
        for yr, v in annual[1:]:
            if yr == fy - 3:
                d = v["cols"]["thstrm_amount"]
                if d.get("revenue") is not None:
                    periods.append(DD._derive(d, f"{yr}.12"))
    for i in range(len(periods) - 1):
        a0, b0 = periods[i]["revenue"], periods[i + 1]["revenue"]
        periods[i]["rev_growth"] = (a0 / b0 - 1) if a0 and b0 else None
    return periods


# ------------------------------------------------------------ 시뮬레이션
def _stats(nav: pd.Series, bench: pd.Series) -> dict:
    r = nav.pct_change().dropna()
    yrs = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)
    mdd = float((nav / nav.cummax() - 1).min())
    b = bench.reindex(nav.index).ffill()
    return {"total": float(nav.iloc[-1] / nav.iloc[0] - 1), "cagr": float((nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1),
            "vol": float(r.std() * math.sqrt(252)), "sharpe": float(r.mean() / r.std() * math.sqrt(252)) if r.std() else None,
            "mdd": mdd, "bench_total": float(b.iloc[-1] / b.iloc[0] - 1) if b.notna().all() else None,
            "bench_mdd": float((b / b.cummax() - 1).min()) if b.notna().all() else None}


def run(names: dict, prices: dict[str, pd.DataFrame], hist: dict[str, dict], bench: pd.Series) -> dict:
    close = pd.DataFrame({c: df["close"] for c, df in prices.items() if c in hist}).sort_index()
    end = close.index[-1]
    start = end - pd.Timedelta(days=int(365.25 * YEARS_BACK))
    close = close[close.index >= start - pd.Timedelta(days=10)]
    days = close.index[close.index >= start]
    iso = days.isocalendar()
    weeks = pd.Series(days, index=days).groupby([iso.year.values, iso.week.values]).first().tolist()
    rebal = set(weeks)

    # 리밸런싱일별 위원회 판단 (모든 전략이 공유)
    t0 = time.time()
    votes = {}
    for d in weeks:
        ds = d.strftime("%Y%m%d")
        rows = []
        for c in close.columns:
            p = close.at[d, c]
            if not p or p != p:
                continue
            per = pit_periods(hist[c], ds)
            agents, _ = committee.evaluate(per, float(p), "KR")
            if all(a["abstained"] for a in agents.values()):
                continue
            rows.append({"code": c, "name": names.get(c, c), "market": "KR", "agents": agents, "conv": committee.convictions(agents),
                         "abstained": False})
        votes[d] = rows
    log.info("백테스트 판단 계산: %d주 × 최대 %d종목 (%.1fs)", len(weeks), close.shape[1], time.time() - t0)

    out = {}
    for key in committee.STRATEGIES:
        cash, pos, peak, status = float(CAPITAL), {}, float(CAPITAL), "정상"
        nav_hist, turnover, stop_day, trades = [], 0.0, None, 0
        for d in days:
            px = close.loc[d]
            nav = cash + sum(sh * (px[c] if px[c] == px[c] else 0) for c, sh in pos.items())
            peak = max(peak, nav)
            dd = nav / peak - 1
            targets = None
            if status != "정지" and dd <= -STOP_DD:
                status, stop_day, targets = "정지", d.strftime("%Y-%m-%d"), {}
            elif status != "정지" and d in rebal:
                rows = votes.get(d, [])
                targets = {t: w for t, w in blend(_basket(rows, key), key).items() if w > 0}
                scale = 0.5 if dd <= -HALVE_DD else 1.0
                status = "절반 운용" if scale < 1 else "정상"
                targets = {t: w * scale for t, w in targets.items()}
            if targets is not None:
                orders = []
                for t in set(targets) | set(pos):
                    p = px.get(t)
                    if not p or p != p:
                        continue
                    want = math.floor(targets.get(t, 0) * nav / p)
                    diff = want - pos.get(t, 0)
                    if diff == 0 or (want > pos.get(t, 0) and diff * p < MIN_TRADE * nav):
                        continue
                    orders.append((t, diff, p))
                orders.sort(key=lambda o: o[1] > 0)
                for t, q, p in orders:
                    fill = p * (1 + SPREAD) if q > 0 else p * (1 - SPREAD)
                    gross = q * fill
                    cost = abs(gross) * COMMISSION["KR"] + (abs(gross) * SELL_TAX["KR"] if q < 0 else 0)
                    cash -= gross + cost
                    pos[t] = pos.get(t, 0) + q
                    if pos[t] == 0:
                        pos.pop(t)
                    turnover += abs(gross) / nav if nav else 0
                    trades += 1
                nav = cash + sum(sh * (px[c] if px[c] == px[c] else 0) for c, sh in pos.items())
            nav_hist.append((d, nav))
        nav_s = pd.Series(dict(nav_hist))
        b = bench.reindex(nav_s.index).ffill().bfill()
        b = b / b.iloc[0] * CAPITAL
        st = _stats(nav_s, b)
        st.update(turnover=turnover / max(YEARS_BACK, 1), trades=trades, stopped_on=stop_day, n_rebal=len(weeks))
        yearly = []
        for yv, g in nav_s.groupby(nav_s.index.year):
            bg = b.reindex(g.index)
            prev_n = nav_s[nav_s.index < g.index[0]]
            prev_b = b[b.index < g.index[0]]
            n0 = prev_n.iloc[-1] if len(prev_n) else g.iloc[0]
            b0 = prev_b.iloc[-1] if len(prev_b) else bg.iloc[0]
            yearly.append({"year": int(yv), "ret": float(g.iloc[-1] / n0 - 1), "bench": float(bg.iloc[-1] / b0 - 1)})
        wk = nav_s.resample("W-FRI").last().dropna()
        last_px = close.iloc[-1]
        hold = sorted([{"code": c, "name": names.get(c, c), "weight": sh * last_px[c] / nav_s.iloc[-1]} for c, sh in pos.items()],
                      key=lambda x: -x["weight"])
        out[key] = {"name": committee.STRATEGIES[key]["name"], "stats": st, "yearly": yearly, "holdings": hold,
                    "nav": [[i.strftime("%Y-%m-%d"), round(v)] for i, v in wk.items()],
                    "bench": [[i.strftime("%Y-%m-%d"), round(v)] for i, v in b.resample("W-FRI").last().dropna().items()]}

    # 직원별 성적표: 판단 시점 대비 보유기간(1년, 드러켄밀러 6개월) 초과수익
    pos_of = {d: i for i, d in enumerate(close.index)}
    bclose = bench.reindex(close.index).ffill()
    score = {a: {"bull": [], "bear": [], "pairs": []} for a in committee.AGENTS}
    for d in weeks[::4]:  # 월 1회 표본 (중복 구간 축소)
        i0 = pos_of[d]
        for r in votes.get(d, []):
            for a, sig in r["agents"].items():
                if sig["abstained"]:
                    continue
                i1 = i0 + HORIZON[a]
                if i1 >= len(close.index):
                    continue
                p0, p1 = close.iat[i0, close.columns.get_loc(r["code"])], close.iat[i1, close.columns.get_loc(r["code"])]
                if not (p0 and p1) or p0 != p0 or p1 != p1:
                    continue
                ex = (p1 / p0 - 1) - (bclose.iat[i1] / bclose.iat[i0] - 1)
                score[a]["pairs"].append((sig["value"], ex))
                if sig["signal"] == "bullish":
                    score[a]["bull"].append(ex)
                elif sig["signal"] == "bearish":
                    score[a]["bear"].append(ex)
    card = {}
    for a, s in score.items():
        pr = np.array(s["pairs"]) if s["pairs"] else np.zeros((0, 2))
        ic = float(np.corrcoef(pr[:, 0], pr[:, 1])[0, 1]) if len(pr) > 30 and pr[:, 0].std() > 0 else None
        card[a] = {"name": committee.AGENTS[a]["name"], "horizon": HORIZON[a], "n": len(pr), "ic": ic,
                   "bull_n": len(s["bull"]), "bull_avg": float(np.mean(s["bull"])) if s["bull"] else None,
                   "bull_hit": float(np.mean(np.array(s["bull"]) > 0)) if s["bull"] else None,
                   "bear_n": len(s["bear"]), "bear_avg": float(np.mean(s["bear"])) if s["bear"] else None,
                   "bear_hit": float(np.mean(np.array(s["bear"]) < 0)) if s["bear"] else None}
    return {"start": days[0].strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d"), "years": YEARS_BACK,
            "universe_n": int(close.shape[1]), "strategies": out, "scorecard": card,
            "rules": {"basket": BASKET, "max_position": committee.MAX_POSITION, "halve_dd": HALVE_DD, "stop_dd": STOP_DD,
                      "spread_bps": SPREAD * 1e4, "commission": COMMISSION["KR"], "sell_tax": SELL_TAX["KR"]},
            "generated": now_kst().strftime("%Y-%m-%d %H:%M")}
