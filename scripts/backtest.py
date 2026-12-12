"""국내 AI 위원회 백테스트 — DART 과거 공시를 '접수일 기준'으로만 사용 (Point-in-Time).
각 리밸런싱 날짜 t 에, 그날까지 접수된 사업보고서·분기보고서만으로 재무 스냅샷을 만들고
5인 판단 → 전략 블렌드 → 모의매매와 같은 규칙(주간·25%·−10% 절반·−20% 정지·비용)으로 운용.
주문은 t 종가로 결정하고 t+1 시가에 체결(같은 종가에 사는 착시 제거).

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
from paper import BAND, BASKET, COMMISSION, HALVE_DD, MIN_TRADE, REBAL_DAYS, RESUME_DAYS, SELL_TAX, SPREAD, blend, _basket
from strategies import committee
from strategies.portfolio import sector_cap
from util import log, now_kst, read_json, safe, write_json

HIST_DIR = os.path.join(C.STATE_DIR, "dart_hist")
YEARS_BACK = int(os.environ.get("QD_BT_YEARS", 5))
FETCH_PER_RUN = int(os.environ.get("QD_BT_FETCH", 40))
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
    # 전부 '없음'이면 접속 실패가 '없음'으로 잘못 기록된 것일 수 있음(12/11 저녁 124500) → 주 1회 전체 재시도
    all_none = bool(h["reports"]) and all(v == "none" for v in h["reports"].values())
    for yr, rc in want:
        k = f"{yr}_{rc}"
        cur = h["reports"].get(k)
        # 확정된 과거 보고서는 다시 받지 않음. '없음'은 최근 2년만 재시도
        if cur is not None and (cur != "none" or (yr < y - 1 and not all_none)):
            continue
        if DD.dart_down():
            break
        try:
            rows = DD._report(corp, yr, rc)
        except Exception as e:  # noqa: BLE001  접속 실패는 '없음'으로 기록하지 않음(다음 실행에 재시도)
            if not DD.dart_down():
                log.warning("DART 과거 %s %s: %s", code, k, str(e)[:120])
            if isinstance(e, RuntimeError):   # 호출 한도 초과·차단 → 이 종목 중단
                break
            continue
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
    # 처음 받는 종목 우선, 그다음 7일 넘게 확인 안 한 종목 (새 분기보고서 반영)
    age = lambda c: (now_kst().replace(tzinfo=None) - pd.Timestamp(have[c].get("ts", "2000-01-01")).tz_localize(None)).days if have.get(c) else 99999
    todo = sorted([c for c in codes if age(c) > 7], key=age, reverse=True)[:FETCH_PER_RUN]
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
    for p in periods:
        for k in ("_ni", "_eq", "_fcf"):
            p.pop(k, None)
        p["end"] = p["period"].replace("TTM ", "").replace(".", "-")[:7]
    for i in range(len(periods) - 1):
        a0, b0 = periods[i]["revenue"], periods[i + 1]["revenue"]
        m = DD._months_between(periods[i + 1]["end"], periods[i]["end"])
        periods[i]["rev_growth"] = ((a0 / b0) ** (12 / m) - 1) if a0 and b0 and a0 > 0 and b0 > 0 and m >= 3 else None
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


def run(names: dict, prices: dict[str, pd.DataFrame], hist: dict[str, dict], bench: pd.Series, sector_of: dict | None = None) -> dict:
    close = pd.DataFrame({c: df["close"] for c, df in prices.items() if c in hist}).sort_index()
    opn = pd.DataFrame({c: (df["open"] if "open" in df else df["close"]) for c, df in prices.items() if c in hist}).sort_index()
    end = close.index[-1]
    start = end - pd.Timedelta(days=int(365.25 * YEARS_BACK))
    close = close[close.index >= start - pd.Timedelta(days=10)]
    opn = opn.reindex(close.index).fillna(close)
    days = close.index[close.index >= start]
    iso = days.isocalendar()
    weeks = pd.Series(days, index=days).groupby([iso.year.values, iso.week.values]).first().tolist()
    rebal_new = set(weeks[::max(1, round(REBAL_DAYS / 7))])   # 2주 1회
    rebal_old = set(weeks)                                       # 기존: 매주
    pos_of = {d: i for i, d in enumerate(close.index)}
    bclose = bench.reindex(close.index).ffill()

    fin_of = {c: committee.is_financial(names.get(c, "")) for c in close.columns}
    # 1) 리밸런싱일별 5인 판단 (공시 접수일 기준)
    t0 = time.time()
    votes = {}
    for d in weeks:
        ds = d.strftime("%Y%m%d")
        rows = []
        for c in close.columns:
            p = close.at[d, c]
            if not p or p != p:
                continue
            agents, snap = committee.evaluate(pit_periods(hist[c], ds), float(p), "KR", fin_of[c])
            if not all(a["abstained"] for a in agents.values()):
                rows.append({"code": c, "name": names.get(c, c), "market": "KR", "agents": agents, "abstained": False,
                             "pe": (snap or {}).get("pe"), "pb": (snap or {}).get("pb")})
        votes[d] = rows
    log.info("백테스트 판단 계산: %d주 × 최대 %d종목 (%.1fs)", len(weeks), close.shape[1], time.time() - t0)

    # 2) 직원별 채점: 월 1회 표본, 보유기간 후 수익으로 날짜별 순위상관(IC) + 사자/팔자 초과수익
    ic_hist = {a: [] for a in committee.AGENTS}          # (채점 완료 인덱스, IC)
    bb = {a: {"bull": [], "bear": []} for a in committee.AGENTS}
    for d in weeks[::4]:
        i0 = pos_of[d]
        for a in committee.AGENTS:
            i1 = i0 + HORIZON[a]
            if i1 >= len(close.index):
                continue
            vals, fwd = [], []
            for r in votes.get(d, []):
                sig = r["agents"][a]
                if sig["abstained"]:
                    continue
                j = close.columns.get_loc(r["code"])
                p0, p1 = close.iat[i0, j], close.iat[i1, j]
                if not (p0 and p1) or p0 != p0 or p1 != p1:
                    continue
                ret = p1 / p0 - 1
                vals.append(sig["value"]); fwd.append(ret)
                ex = ret - (bclose.iat[i1] / bclose.iat[i0] - 1)
                if sig["signal"] == "bullish":
                    bb[a]["bull"].append(ex)
                elif sig["signal"] == "bearish":
                    bb[a]["bear"].append(ex)
            ic = committee.spearman(vals, fwd)
            if ic is not None:
                ic_hist[a].append((i1, ic))

    def mult_at(i):
        """시점 i 에 이미 채점이 끝난 판단만으로 계산한 가중치 배수 (미래 정보 차단)."""
        out = {}
        for a in committee.AGENTS:
            _, tstat, n = committee.ic_stats([ic for e, ic in ic_hist[a] if e <= i])
            out[a] = committee.multiplier(tstat, n)
        return out

    mult_by_week = {d: mult_at(pos_of[d]) for d in weeks}

    # 3) 전략 시뮬레이션: 기본 가중치 vs 점수표 가중치
    def simulate(key, adjusted, legacy=False):
        """legacy=True: 개정 전 규칙(매주·버퍼 없음·허용오차 없음·정지 후 영구 현금) — 비교용"""
        rebal = rebal_old if legacy else rebal_new
        cash, pos, peak, status = float(CAPITAL), {}, float(CAPITAL), "정상"
        nav_hist, turnover, stop_day, trades = [], 0.0, None, 0
        pending, stop_i, stop_b, n_resume = None, None, None, 0
        for d in days:
            px, po = close.loc[d], opn.loc[d]
            # 전날 종가로 결정한 주문을 오늘 시가로 체결
            if pending is not None:
                targets, pending = pending, None
                nav_o = cash + sum(sh * (po[c] if po[c] == po[c] else px[c]) for c, sh in pos.items())
                orders = []
                for t in set(targets) | set(pos):
                    p = po.get(t)
                    if not p or p != p:
                        continue
                    want = math.floor(targets.get(t, 0) * nav_o / p)
                    cur = pos.get(t, 0)
                    diff = want - cur
                    if diff == 0 or (want > cur and diff * p < MIN_TRADE * nav_o):
                        continue
                    if not legacy and cur and want and abs(diff * p) < BAND * nav_o:
                        continue   # 허용 오차 ±2%p 안이면 조정 생략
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
                    turnover += abs(gross) / nav_o if nav_o else 0
                    trades += 1
            nav = cash + sum(sh * (px[c] if px[c] == px[c] else 0) for c, sh in pos.items())
            peak = max(peak, nav)
            dd = nav / peak - 1
            resume = False
            if not legacy and status == "정지" and stop_i is not None and pos_of[d] - stop_i >= RESUME_DAYS * 5 // 7 \
                    and d in rebal and bclose.get(d, 0) > (stop_b or 1e18):
                resume, peak, dd, n_resume = True, nav, 0.0, n_resume + 1
            if status != "정지" and dd <= -STOP_DD:
                status, pending = "정지", {}
                stop_day = stop_day or d.strftime("%Y-%m-%d")
                stop_i, stop_b = pos_of[d], bclose.get(d)
            elif (resume or status != "정지") and d in rebal:
                m = mult_by_week[d] if adjusted else None
                rows = [{**r, "conv": committee.convictions(r["agents"], m)} for r in votes.get(d, [])]
                if legacy:   # 개정 전: 롱 상위 N + 숏 하위 N (버퍼·중복 제거 없음)
                    rr = [r for r in rows if not r.get("abstained")]
                    picked = sorted([r for r in rr if r["conv"][key]["score"] > 0], key=lambda r: -r["conv"][key]["score"])[:BASKET] + \
                        sorted([r for r in rr if r["conv"][key]["score"] < 0], key=lambda r: r["conv"][key]["score"])[:BASKET]
                else:
                    picked, _ = _basket(rows, key, set(pos))
                targets = {t: w for t, w in blend(picked, key).items() if w > 0}
                targets, _ = sector_cap(targets, sector_of or {})
                scale = 0.5 if (dd <= -HALVE_DD or resume) else 1.0
                status = "절반 운용" if scale < 1 else "정상"
                pending = {t: w * scale for t, w in targets.items()}
            nav_hist.append((d, nav))
        nav_s = pd.Series(dict(nav_hist))
        b = bench.reindex(nav_s.index).ffill().bfill()
        b = b / b.iloc[0] * CAPITAL
        st = _stats(nav_s, b)
        st.update(turnover=float(turnover / max(YEARS_BACK, 1)), trades=trades, stopped_on=stop_day, n_rebal=len(rebal),
                  n_resume=n_resume, final_status=status)
        return nav_s, b, st, pos

    out = {}
    for key in committee.STRATEGIES:
        nav_s, b, st, pos = simulate(key, True)
        nav_b, _, st_b, _ = simulate(key, False)
        nav_l, _, st_l, _ = simulate(key, True, legacy=True)
        yearly = []
        for yv, g in nav_s.groupby(nav_s.index.year):
            gb = nav_b.reindex(g.index)
            bg = b.reindex(g.index)
            gl = nav_l.reindex(g.index)
            pick = lambda s, first: s[s.index < g.index[0]].iloc[-1] if (s.index < g.index[0]).any() else first
            yearly.append({"year": int(yv), "ret": float(g.iloc[-1] / pick(nav_s, g.iloc[0]) - 1),
                           "ret_base": float(gb.iloc[-1] / pick(nav_b, gb.iloc[0]) - 1),
                           "ret_legacy": float(gl.iloc[-1] / pick(nav_l, gl.iloc[0]) - 1),
                           "bench": float(bg.iloc[-1] / pick(b, bg.iloc[0]) - 1),
                           # 누적 수익률: 시작 원금(1억) 대비 그해 말까지
                           "cum": float(g.iloc[-1] / CAPITAL - 1), "cum_base": float(gb.iloc[-1] / CAPITAL - 1),
                           "cum_legacy": float(gl.iloc[-1] / CAPITAL - 1), "bench_cum": float(bg.iloc[-1] / CAPITAL - 1)})
        wk = lambda s: [[i.strftime("%Y-%m-%d"), round(v)] for i, v in s.resample("W-FRI").last().dropna().items()]
        last_px = close.iloc[-1]
        hold = sorted([{"code": c, "name": names.get(c, c), "weight": sh * last_px[c] / nav_s.iloc[-1]} for c, sh in pos.items()],
                      key=lambda x: -x["weight"])
        out[key] = {"name": committee.STRATEGIES[key]["name"], "stats": st, "stats_base": st_b, "stats_legacy": st_l, "yearly": yearly,
                    "holdings": hold, "nav": wk(nav_s), "nav_base": wk(nav_b), "bench": wk(b)}

    card = {}
    final_mult = mult_at(len(close.index) - 1)
    for a in committee.AGENTS:
        ic_mean, tstat, n = committee.ic_stats([ic for _, ic in ic_hist[a]])
        bu, be = bb[a]["bull"], bb[a]["bear"]
        card[a] = {"name": committee.AGENTS[a]["name"], "horizon": HORIZON[a], "n_dates": n, "ic": ic_mean, "ic_t": tstat,
                   "mult": final_mult[a],
                   "bull_n": len(bu), "bull_avg": float(np.mean(bu)) if bu else None, "bull_hit": float(np.mean(np.array(bu) > 0)) if bu else None,
                   "bear_n": len(be), "bear_avg": float(np.mean(be)) if be else None, "bear_hit": float(np.mean(np.array(be) < 0)) if be else None}
    mult_path = [{"date": d.strftime("%Y-%m-%d"), **mult_by_week[d]} for d in weeks[::13]]
    return {"start": days[0].strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d"), "years": YEARS_BACK,
            "universe_n": int(close.shape[1]), "strategies": out, "scorecard": card, "multipliers": final_mult,
            "mult_path": mult_path, "alloc": committee.ALLOC,
            "rules": {"sector_cap": C.SECTOR_CAP, "basket": BASKET, "buffer": 20, "band": BAND, "rebal_days": REBAL_DAYS, "resume_days": RESUME_DAYS, "max_position": committee.MAX_POSITION, "halve_dd": HALVE_DD, "stop_dd": STOP_DD,
                      "spread_bps": SPREAD * 1e4, "commission": COMMISSION["KR"], "sell_tax": SELL_TAX["KR"]},
            "generated": now_kst().strftime("%Y-%m-%d %H:%M")}
