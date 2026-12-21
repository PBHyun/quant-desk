"""섹터 탭: 종목 기준 업종 트래커 + 월별 업종 수익률 (2026-12-21).

ETF 가 아니라 유니버스 종목을 업종으로 묶어 계산한다.
  국내  대분류(KRX/KSIC) → 소분류(네이버 업종) → 테마(config/themes.txt)
  미국  Sector(Yahoo) → Industry(Yahoo) → 테마
업종 수익률 = 시총 가중 (월별은 직전 월말 시총으로 가중), 테마 수익률 = 동일 비중.
월별 수익률은 일봉(약 2년)에서 바로 계산하고 state/sector_monthly.json 에 쌓는다.
지난 달까지(확정 월)는 저장값을 유지하고 최근 2개월만 다시 계산 — 일봉 보관 기간이 지나도 이력이 남게.
"""
import os
import re

import numpy as np
import pandas as pd

import config as C
from util import log, now_kst, read_json, safe, write_json

STATE = os.path.join(C.STATE_DIR, "sector_monthly.json")
THEMES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "themes.txt")
HORIZONS = (5, 10, 20, 60, 120)
# 유니버스 표(S&P GICS 이름)와 Yahoo sector 이름을 하나로 — 같은 섹터가 두 줄로 나뉘지 않게
GICS2Y = {"Information Technology": "Technology", "Health Care": "Healthcare", "Financials": "Financial Services",
          "Consumer Discretionary": "Consumer Cyclical", "Consumer Staples": "Consumer Defensive", "Materials": "Basic Materials"}
LEVELS = {"KR": [("big", "대분류"), ("ind", "소분류"), ("theme", "테마")],
          "US": [("big", "대분류"), ("ind", "소분류"), ("theme", "테마")]}


def _f(x, nd=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, nd) if x == x and np.isfinite(x) else None


def read_themes() -> list[dict]:
    """config/themes.txt → [{name, codes:[...], names:{code: 메모}}]"""
    out, cur = [], None
    if not os.path.exists(THEMES):
        return out
    for line in open(THEMES, encoding="utf-8"):
        s = line.strip()
        if s.startswith("##"):
            cur = {"name": s[2:].strip(), "codes": [], "names": {}}
            out.append(cur)
            continue
        if not s or s.startswith("#") or cur is None:
            continue
        code, _, memo = s.partition("#")
        code = code.strip().upper()
        if not re.fullmatch(r"\d{6}|[A-Z][A-Z0-9.\-]{0,9}", code):
            continue
        cur["codes"].append(code)
        if memo.strip():
            cur["names"][code] = memo.strip()
    return [t for t in out if t["codes"]]


def _mk_of(code: str) -> str:
    return "KR" if re.fullmatch(r"\d{6}", code) else "US"


def fetch_extras(themes: list[dict], have: set, mode: str) -> list[dict]:
    """테마에만 있고 유니버스에 없는 종목 → 일봉·재무를 따로 받아 최소 컨텍스트로."""
    want = {}
    for t in themes:
        for c in t["codes"]:
            k = (_mk_of(c), c)
            if k not in have:
                want[k] = t["names"].get(c, c)
    if not want or mode != "LIVE":
        return []
    out = []
    kr = [c for (mk, c) in want if mk == "KR"]
    us = [c for (mk, c) in want if mk == "US"]
    if kr:
        import data_fin
        import data_kr
        fin = safe(lambda: data_fin.collect("KR", kr), {}, "테마 추가종목 재무") or {}
        for c in kr:
            df = safe(lambda c=c: data_kr.ohlcv_one(c, "KOSDAQ"), None, f"테마 추가종목 {c}")
            if df is None or len(df) < 30:
                continue
            p = (fin.get(c) or [{}])
            out.append({"code": c, "name": want[("KR", c)], "market": "KR", "df": df, "flows": None, "extra": True,
                        "fund": {}, "_periods": p})
    if us:
        import data_us
        px = safe(lambda: data_us.prices(us), {}, "테마 추가종목(미국) 일봉") or {}
        fu = safe(lambda: data_us.fundamentals(list(px)), {}, "테마 추가종목(미국) 펀더멘털") or {}
        for c, df in px.items():
            info = fu.get(c) or {}
            out.append({"code": c, "name": info.get("shortName") or c, "market": "US", "df": df, "flows": None, "extra": True,
                        "fund": {"mcap": info.get("marketCap"), "per": info.get("trailingPE"), "pbr": info.get("priceToBook")},
                        "_info": info})
    log.info("테마 추가종목 %d / 요청 %d", len(out), len(want))
    return out


def _stock_row(c: dict, d: dict) -> dict:
    df = c["df"]
    cl = df["close"].astype(float)
    px = float(cl.iloc[-1])
    r = {"code": c["code"], "name": c["name"], "mk": c["market"], "ex": c.get("exchange", ""), "price": _f(px, 4),
         "chg1d": _f(cl.iloc[-1] / cl.iloc[-2] - 1) if len(cl) > 1 else None, "extra": bool(c.get("extra"))}
    for n in HORIZONS:
        r[f"r{n}"] = _f(cl.iloc[-1] / cl.iloc[-n - 1] - 1) if len(cl) > n else None
    prev_year = cl[cl.index.year < cl.index[-1].year]
    r["ytd"] = _f(px / prev_year.iloc[-1] - 1) if len(prev_year) else None
    mas = [float(cl.tail(n).mean()) if len(cl) >= n else None for n in HORIZONS]
    if all(m is not None for m in mas):
        r["ma_n"] = int(sum(px > m for m in mas))          # 현재가가 위에 있는 이평선 수 (0~5)
        r["ma"] = "정배열" if all(mas[i] > mas[i + 1] for i in range(4)) else "역배열" if all(mas[i] < mas[i + 1] for i in range(4)) else "혼조"
        r["gap20"] = _f(px / mas[2] - 1)
    hi = float(cl.tail(250).max())
    r["off_hi"] = _f(px / hi - 1) if hi else None           # 52주 고점 대비
    if "volume" in df:
        tv = (cl * df["volume"].astype(float)).tail(20)
        if len(tv) >= 20 and tv.mean() > 0:
            r["tv20"] = _f(tv.mean(), 0)                       # 20일 평균 거래대금
            r["tv_chg"] = _f(tv.tail(5).mean() / tv.mean() - 1)  # 거래대금 증가율: 최근 5일 평균 ÷ 20일 평균 − 1
    f = c.get("fund") or {}
    r["mcap"] = _f(f.get("mcap"), 0)
    r["per"], r["pbr"] = _f(f.get("per"), 2), _f(f.get("pbr"), 2)
    # 수익성·성장: 국내는 DART/네이버 재무 이력, 미국은 Yahoo 펀더멘털(없으면 재무 이력)
    per_hist = c.get("_periods") or (d.get("fin") or {}).get((c["market"], c["code"])) or []
    pick = lambda k: next((p.get(k) for p in per_hist if p.get(k) is not None), None)
    info = c.get("_info") or ((d.get("us_fund") or {}).get(c["code"]) if c["market"] == "US" else None) or {}
    r["opm"] = _f(info.get("operatingMargins")) if info.get("operatingMargins") is not None else _f(pick("op_margin"))
    r["revg"] = _f(info.get("revenueGrowth")) if info.get("revenueGrowth") is not None else _f(pick("rev_growth"))
    roe = info.get("returnOnEquity") if info.get("returnOnEquity") is not None else pick("roe")
    r["roe"] = _f(roe)
    rev = info.get("totalRevenue") if info.get("totalRevenue") is not None else pick("revenue")
    r["rev"] = _f(rev, 0)
    if r["per"] is None and info.get("trailingPE"):
        r["per"] = _f(info["trailingPE"], 2)
    if r["pbr"] is None and info.get("priceToBook"):
        r["pbr"] = _f(info["priceToBook"], 2)
    # 국내 외국인·기관 20일 순매수 금액
    fl = c.get("flows")
    if fl is not None and len(fl):
        def amt(a, q):
            if a in fl and fl[a].notna().tail(20).sum() >= 10:
                return float(fl[a].fillna(0).tail(20).sum())
            if q in fl:
                return float((fl[q].fillna(0) * cl.reindex(fl.index).ffill()).fillna(0).tail(20).sum())
            return None
        r["f20"], r["i20"] = _f(amt("foreign_amt", "foreign"), 0), _f(amt("inst_amt", "inst"), 0)
    return r


def _wavg(vals, ws, equal=False):
    pairs = [(v, w) for v, w in zip(vals, ws) if v is not None]
    if not pairs:
        return None
    if equal or any(w is None or w <= 0 for _, w in pairs):
        return float(np.mean([v for v, _ in pairs]))
    s = sum(w for _, w in pairs)
    return float(sum(v * w for v, w in pairs) / s) if s else None


def _med(xs, lo=None, hi=None):
    xs = [x for x in xs if x is not None and (lo is None or x > lo) and (hi is None or x < hi)]
    return _f(np.median(xs)) if len(xs) >= 2 else (_f(xs[0]) if xs else None)


def _month_ends(ctxs: list[dict]) -> pd.DataFrame:
    """종목별 월말 종가 (행=YYYY-MM, 열=코드). 마지막 행은 이번 달 현재까지(MTD)."""
    s = {}
    for c in ctxs:
        cl = c["df"]["close"].astype(float)
        cl.index = pd.to_datetime(cl.index)
        s[c["code"]] = cl.groupby(cl.index.to_period("M")).last()
    me = pd.DataFrame(s).sort_index()
    me.index = me.index.astype(str)
    return me


def _group_monthly(me: pd.DataFrame, codes: list[str], mcap: dict, equal: bool) -> dict:
    """그룹 월별 수익률. 시총 가중이면 직전 월말 시총(= 현재 시총 × 직전 월말 종가 ÷ 현재가)으로 가중."""
    codes = [c for c in codes if c in me.columns]
    if not codes:
        return {}
    sub = me[codes]
    last = sub.ffill().iloc[-1]
    ret = sub / sub.shift(1) - 1
    out = {}
    for i in range(1, len(sub)):
        m = sub.index[i]
        rr = ret.iloc[i]
        ok = [c for c in codes if rr.get(c) == rr.get(c) and sub.iloc[i - 1].get(c) == sub.iloc[i - 1].get(c)]
        if not ok or len(ok) < max(1, int(len(codes) * 0.5)):
            continue
        ws = [None if equal or not mcap.get(c) else mcap[c] * sub.iloc[i - 1][c] / last[c] for c in ok]
        v = _wavg([float(rr[c]) for c in ok], ws, equal)
        if v is not None:
            out[m] = round(v, 4)
    return out


def _month_flows(ctxs: list[dict]) -> dict:
    """국내 종목별 월별 외국인·기관 순매수 금액 {코드: {YYYY-MM: [외국인, 기관]}} (금액 없으면 수량 × 종가)."""
    out = {}
    for c in ctxs:
        fl = c.get("flows")
        if fl is None or not len(fl):
            continue
        cl = c["df"]["close"].astype(float)
        def amt(a, q):
            if a in fl and fl[a].notna().sum() >= 10:
                return fl[a].fillna(0)
            if q in fl:
                return (fl[q].fillna(0) * cl.reindex(fl.index).ffill()).fillna(0)
            return None
        fa, ia = amt("foreign_amt", "foreign"), amt("inst_amt", "inst")
        if fa is None:
            continue
        idx = pd.to_datetime(fa.index)
        per = idx.to_period("M").astype(str)
        fm = pd.Series(fa.values, index=per).groupby(level=0).sum()
        im = pd.Series(ia.values, index=per).groupby(level=0).sum() if ia is not None else fm * 0
        first = per[0]        # 첫 달은 중간부터 기록됐을 수 있어 제외
        out[c["code"]] = {m: [float(fm[m]), float(im.get(m, 0))] for m in fm.index if m != first or idx[0].day <= 3}
    return out


def _labels(series: dict, months: list[str], cur: str, ranks: dict, bench: dict) -> dict:
    """주도 지속 / 신규 부상 / 반짝 후 이탈 / 꾸준한 강세 — 월별 순위(그룹 내 백분위, 1=1등) 기준 규칙."""
    comp = [m for m in months if m < cur]
    pc = lambda m: ranks.get(m)
    top = lambda m: pc(m) is not None and pc(m) >= 0.75
    last4 = comp[-3:] + ([cur] if cur in months else [])
    n4 = sum(top(m) for m in last4)
    prior6 = comp[-7:-1]
    recent = [m for m in (comp[-1:] + [cur]) if pc(m) is not None]
    c12 = comp[-12:]
    beat = sum(1 for m in c12 if series.get(m) is not None and bench.get(m) is not None and series[m] > bench[m])
    topq12 = sum(top(m) for m in c12)
    label = ""
    if n4 >= 3:
        label = "주도 지속"
    elif any(top(m) for m in recent) and sum(top(m) for m in prior6) <= 1:
        label = "신규 부상"
    elif any(pc(m) is not None and pc(m) >= 0.9 for m in comp[-6:-1]) and recent and all(pc(m) < 0.5 for m in recent) \
            and sum(top(m) for m in comp[-6:]) <= 2:
        label = "반짝 후 이탈"
    elif len(c12) >= 9 and beat >= max(8, int(len(c12) * 0.67)):
        label = "꾸준한 강세"
    streak = 0
    for m in reversed(comp):
        if top(m):
            streak += 1
        else:
            break
    return {"label": label, "topq12": topq12, "beat12": beat, "n12": len(c12), "streak": streak, "top4": n4}


def build(ctxs: list[dict], d: dict, kr_ind: dict | None) -> dict:
    themes = read_themes()
    base = [c for c in ctxs]
    extras = safe(lambda: fetch_extras(themes, {(c["market"], c["code"]) for c in base}, d.get("mode")), [], "테마 추가종목") or []
    allc = base + extras
    rows = {}
    for c in allc:
        r = safe(lambda c=c: _stock_row(c, d), None, f"섹터 종목 {c['code']}")
        if r:
            rows[(c["market"], c["code"])] = r
    kr_map = (kr_ind or {}).get("map") or {}
    usf = d.get("us_fund") or {}
    for c in allc:
        r = rows.get((c["market"], c["code"]))
        if not r:
            continue
        if c["market"] == "KR":
            r["big"] = c.get("sector") or ""
            r["ind"] = kr_map.get(c["code"]) or ""
        else:
            info = c.get("_info") or usf.get(c["code"]) or {}
            import sector_ko as K     # 미국 섹터·업종도 한글로 (영문 원문은 big_en·ind_en 에 보관)
            r["big_en"] = info.get("sector") or GICS2Y.get(c.get("sector") or "", c.get("sector") or "")
            r["ind_en"] = info.get("industry") or ""
            r["big"], r["ind"] = K.sector(r["big_en"]), K.industry(r["ind_en"])
        r["themes"] = [t["name"] for t in themes if c["code"] in t["codes"]]

    saved = read_json(STATE, {}) or {}
    cur = now_kst().strftime("%Y-%m")
    out = {"asof": now_kst().strftime("%Y-%m-%d %H:%M"), "cur": cur, "markets": {}}
    for mk in ("KR", "US"):
        cs = [c for c in allc if c["market"] == mk and (mk, c["code"]) in rows]
        if not cs:
            continue
        me = _month_ends(cs)
        mcap = {c["code"]: rows[(mk, c["code"])]["mcap"] for c in cs}
        uni = [c["code"] for c in cs if not c.get("extra")]
        bench = _group_monthly(me, uni, mcap, False)
        mflow = _month_flows(cs) if mk == "KR" else {}
        sb = saved.setdefault(mk, {})
        keep_from = sorted(me.index)[-2] if len(me) >= 2 else cur      # 최근 2개월만 다시 계산
        b_old = sb.setdefault("_bench", {})
        b_old.update({m: v for m, v in bench.items() if m >= keep_from or m not in b_old})
        bench = dict(sorted(b_old.items()))
        rk = {r_: rows[(mk, r_)] for r_ in uni}
        bench_now = {f"r{n}": _f(_wavg([rk[x].get(f"r{n}") for x in uni], [rk[x].get("mcap") for x in uni])) for n in (1,) + HORIZONS}
        bench_now["r1"] = _f(_wavg([rk[x].get("chg1d") for x in uni], [rk[x].get("mcap") for x in uni]))
        bench_now["ytd"] = _f(_wavg([rk[x].get("ytd") for x in uni], [rk[x].get("mcap") for x in uni]))
        levels = []
        for key, lname in LEVELS[mk]:
            if key == "theme":
                groups = {t["name"]: [c for c in t["codes"] if (mk, c) in rows] for t in themes}
            else:
                groups = {}
                for c in uni:
                    g = rows[(mk, c)].get(key)
                    if g:
                        groups.setdefault(g, []).append(c)
            groups = {g: cs_ for g, cs_ in groups.items() if len(cs_) >= (1 if key == "theme" else 2)}
            if not groups:
                levels.append({"key": key, "name": lname, "groups": [], "src": _src(mk, key, kr_ind)})
                continue
            equal = key == "theme"
            sl = sb.setdefault(key, {})
            gl = []
            for g, codes in groups.items():
                mon = _group_monthly(me, codes, mcap, equal)
                old = sl.get(g, {})
                if key == "theme":       # 테마는 구성이 바뀌면 이력도 현재 구성으로 다시 계산
                    old = {}
                old.update({m: v for m, v in mon.items() if m >= keep_from or m not in old})
                sl[g] = dict(sorted(old.items()))
                rs = [rows[(mk, c)] for c in codes]
                ws = [x.get("mcap") for x in rs]
                st = {"name": g, "n": len(codes), "mcap": _f(sum(w for w in ws if w), 0),
                      "codes": [x["code"] for x in sorted(rs, key=lambda x: -(x.get("mcap") or 0))], "monthly": sl[g]}
                st["r1"] = _f(_wavg([x.get("chg1d") for x in rs], ws, equal))
                for n in HORIZONS:
                    st[f"r{n}"] = _f(_wavg([x.get(f"r{n}") for x in rs], ws, equal))
                st["ytd"] = _f(_wavg([x.get("ytd") for x in rs], ws, equal))
                st["up20"] = _f(np.mean([(x.get("r20") or 0) > 0 for x in rs]), 3)          # 20일 상승 종목 비율
                st["above20"] = _f(np.mean([(x.get("gap20") or -1) > 0 for x in rs]), 3)     # 20일선 위 종목 비율
                st["near_hi"] = _f(np.mean([(x.get("off_hi") if x.get("off_hi") is not None else -1) >= -0.05 for x in rs]), 3)  # 52주 고점 5% 이내
                tvs = [(x.get("tv20") or 0, x.get("tv_chg")) for x in rs if x.get("tv_chg") is not None]
                st["tv_chg"] = _f(sum(a * (1 + b) for a, b in tvs) / sum(a for a, _ in tvs) - 1) if tvs and sum(a for a, _ in tvs) else None
                st["opm"] = _med([x.get("opm") for x in rs])
                st["revg"] = _med([x.get("revg") for x in rs])
                st["roe"] = _med([x.get("roe") for x in rs])
                st["per"] = _med([x.get("per") for x in rs], 0, 200)
                st["pbr"] = _med([x.get("pbr") for x in rs], 0)
                if mk == "KR":
                    st["f20"] = _f(sum(x.get("f20") or 0 for x in rs), 0)
                    st["i20"] = _f(sum(x.get("i20") or 0 for x in rs), 0)
                    # 월별 외국인·기관 순매수 합계 (확정 월 고정, 최근 2개월만 재계산 — 수익률과 같은 규칙)
                    fnew = {}
                    for c in codes:
                        for m, (fv, iv) in (mflow.get(c) or {}).items():
                            x = fnew.setdefault(m, [0.0, 0.0])
                            x[0] += fv; x[1] += iv
                    fs = sb.setdefault("_flow", {}).setdefault(key, {})
                    fo = {} if key == "theme" else fs.get(g, {})
                    fo.update({m: [round(v[0]), round(v[1])] for m, v in fnew.items() if m >= keep_from or m not in fo})
                    fs[g] = dict(sorted(fo.items()))
                    st["mflow"] = fs[g]
                gl.append(st)
            # 월별 순위 백분위 (1 = 그 달 1등) → 주도/반짝 판정
            months = sorted({m for g in gl for m in g["monthly"]})
            ranks = {g["name"]: {} for g in gl}
            for m in months:
                xs = [(g["name"], g["monthly"][m]) for g in gl if m in g["monthly"]]
                if len(xs) < 4:
                    continue
                order = sorted(xs, key=lambda x: x[1])
                for i, (nm, _) in enumerate(order):
                    ranks[nm][m] = round(i / (len(order) - 1), 3)
            for g in gl:
                g["rank"] = ranks[g["name"]]
                g.update(_labels(g["monthly"], months, cur, ranks[g["name"]], bench))
            gl.sort(key=lambda g: -(g.get("r20") if g.get("r20") is not None else -9))
            levels.append({"key": key, "name": lname, "groups": gl, "src": _src(mk, key, kr_ind), "months": months})
        out["markets"][mk] = {"levels": levels, "bench": {"monthly": bench, **bench_now},
                              "n": len(uni), "n_extra": len(cs) - len(uni)}
    write_json(STATE, saved)
    out["_alerts"] = label_alerts(out, d.get("mode"))
    out["stocks"] = {f"{mk}:{c}": r for (mk, c), r in rows.items()}
    out["_extras"] = extras          # build.py 가 차트 JSON 을 쓰고 뺌 (sectors.json 에는 안 들어감)
    log.info("섹터 탭: %s", {mk: [(lv["key"], len(lv["groups"])) for lv in v["levels"]] for mk, v in out["markets"].items()})
    return out


def _src(mk, key, kr_ind):
    if key == "theme":
        return "config/themes.txt (동일 비중)"
    if mk == "US":
        return "야후 파이낸스 섹터 (한글 표기)" if key == "big" else "야후 파이낸스 업종 (한글 표기)"
    if key == "big":
        return "KRX 업종 (없으면 DART 표준산업분류)"
    return (kr_ind or {}).get("src") or "수집 실패 — 다음 실행에 재시도"


LABEL_STATE = os.path.join(C.STATE_DIR, "sector_labels.json")
ALERT_ON = ("신규 부상", "반짝 후 이탈")
ALERT_QUIET_DAYS = 14        # 같은 업종·같은 상태는 14일 안에 다시 알리지 않음 (월중 순위가 오락가락할 때 반복 방지)


def label_alerts(out: dict, mode: str | None) -> list[dict]:
    """소분류·테마의 상태가 '신규 부상' / '반짝 후 이탈'로 바뀌면 알림 (평일 08시 알림·메일과 같은 경로)."""
    prev = read_json(LABEL_STATE, {}) or {}
    today = now_kst().strftime("%Y-%m-%d")
    cur, lines = {}, {lb: [] for lb in ALERT_ON}
    for mk, M in out["markets"].items():
        for lv in M["levels"]:
            if lv["key"] == "big":
                continue
            for g in lv["groups"]:
                k = f"{mk}|{lv['key']}|{g['name']}"
                old = (prev.get("labels") or {}).get(k, {})
                rec = {"label": g.get("label", ""), "alerted": old.get("alerted", {})}
                lb = rec["label"]
                if lb in ALERT_ON and old.get("label") != lb and k in (prev.get("labels") or {}):   # 새로 생긴 업종·테마는 첫 회 기준만 저장
                    last = rec["alerted"].get(lb)
                    if not last or (pd.Timestamp(today) - pd.Timestamp(last)).days >= ALERT_QUIET_DAYS:
                        rec["alerted"][lb] = today
                        tag = ("KR" if mk == "KR" else "US") + (" 테마" if lv["key"] == "theme" else "")
                        lines[lb].append(f"[{tag}] {g['name']} · 20일 {_pp(g.get('r20'))} · 연초 {_pp(g.get('ytd'))} · "
                                         f"상위권 {g.get('topq12')}/{g.get('n12')}개월 (이전 상태: {old.get('label') or '없음'})")
                cur[k] = rec
    write_json(LABEL_STATE, {"date": today, "labels": cur})
    if mode != "LIVE":
        return []
    al = []
    for lb, ls in lines.items():
        if ls:
            al.append({"ts": today, "kind": "sector", "level": "warn" if lb == "반짝 후 이탈" else "info",
                       "title": f"[섹터] {lb} {len(ls)}개 업종", "lines": ls})
    return al


def _pp(v):
    return "-" if v is None else f"{v * 100:+.1f}%"
