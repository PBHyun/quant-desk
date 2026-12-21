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
        code = code.strip()
        if not code:
            continue
        if code.startswith("@"):                # '@소분류명' = 그 소분류 종목 전부 (소분류 파일이 바뀌면 같이 따라감)
            cur.setdefault("refs", []).append(code[1:].strip())
            continue
        us_sec = cur["name"].startswith("(US)")      # '(US)'로 시작하는 테마만 미국 티커, 나머지는 국내 종목명·코드 (LS·SKC 같은 영문 국내명 오인 방지)
        if (not us_sec and re.fullmatch(KR_CODE, code)) or (us_sec and re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", code)):
            cur["codes"].append(code)
            if memo.strip():
                cur["names"][code] = memo.strip()
        else:                                   # 국내 종목명 → build 에서 코드로 변환
            cur.setdefault("raw", []).append(code)
    return [t for t in out if t["codes"] or t.get("raw") or t.get("refs")]


KR_CODE = r"[0-9][0-9A-Z]{5}"     # 국내 종목코드 (2024~ 신규 상장은 영문 섞인 코드, 예: 0008Z0)
FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "kr_industry_fix.txt")


def read_fix() -> list[dict]:
    """config/kr_industry_fix.txt → [{ind, items:[종목명 또는 코드]}]"""
    out, cur = [], None
    if not os.path.exists(FIX):
        return out
    for line in open(FIX, encoding="utf-8"):
        s_ = line.strip()
        if s_.startswith("##"):
            cur = {"ind": s_[2:].strip(), "items": []}
            out.append(cur)
            continue
        if not s_ or s_.startswith("#") or cur is None:
            continue
        x = s_.split("#")[0].strip()
        if x:
            cur["items"].append(x)
    return [f for f in out if f["items"]]


def resolve_fix(fix: list[dict], ctxs: list[dict], mode: str | None) -> tuple[dict, dict, list]:
    """보정 파일의 이름·코드 → ({코드: 소분류}, {코드: 전 종목 목록 정보}, [못 찾은 이름])"""
    norm = lambda x: re.sub(r"[\s()㈜]", "", str(x)).upper()
    by_name = {norm(c["name"]): c["code"] for c in ctxs if c["market"] == "KR"}
    listing = {}
    if mode == "LIVE" and fix:     # 이름 → 코드 변환 + 유니버스 밖 종목의 시장·시총·PER
        import data_kr
        listing = safe(data_kr.kr_listing, {}, "국내 전 종목 목록") or {}
    for code, v in listing.items():
        by_name.setdefault(norm(v["name"]), code)
    mp, miss = {}, []
    for f in fix:
        if not f.get("ind"):
            continue
        for it in f["items"]:
            code = it if re.fullmatch(KR_CODE, it) else by_name.get(norm(it))
            if code:
                mp[code] = f["ind"]
            else:
                miss.append(f"{f['ind']}: {it}")
    if miss:
        log.warning("소분류 보정: 못 찾은 종목 %s", ", ".join(miss))
    return mp, listing, miss, by_name, norm


def _mk_of(code: str) -> str:
    return "KR" if re.fullmatch(KR_CODE, code) else "US"


def fetch_extras(themes: list[dict], have: set, mode: str, fix_codes: dict | None = None, listing: dict | None = None) -> list[dict]:
    """테마·소분류 보정에만 있고 유니버스에 없는 종목 → 일봉·수급·재무를 따로 받아 최소 컨텍스트로."""
    want, listing = {}, listing or {}
    for t in themes:
        for c in t["codes"]:
            k = (_mk_of(c), c)
            if k not in have:
                want[k] = t["names"].get(c, c)
    for c in (fix_codes or {}):
        if ("KR", c) not in have:
            want[("KR", c)] = (listing.get(c) or {}).get("name") or c
    if not want or mode != "LIVE":
        return []
    out = []
    kr = [c for (mk, c) in want if mk == "KR"]
    us = [c for (mk, c) in want if mk == "US"]
    if kr:
        import data_fin
        import data_kr
        fin = safe(lambda: data_fin.collect("KR", kr), {}, "테마 추가종목 재무") or {}
        from concurrent.futures import ThreadPoolExecutor

        def get(c):
            li_ = listing.get(c) or {}
            df_ = safe(lambda: data_kr.ohlcv_one(c, li_.get("market") or "KOSDAQ"), None, f"추가종목 {c}")
            if df_ is None or len(df_) < 30:
                return c, None, None
            return c, df_, safe(lambda: data_kr.flows_one(c), None, f"추가종목 수급 {c}")
        with ThreadPoolExecutor(4) as ex:
            got = list(ex.map(get, kr))
        for c, df, fl in got:
            if df is None:
                continue
            li = listing.get(c) or {}
            p = (fin.get(c) or [{}])
            per, roe = li.get("per"), li.get("roe")
            out.append({"code": c, "name": li.get("name") or want[("KR", c)], "market": "KR", "exchange": li.get("market", ""),
                        "df": df, "flows": fl, "extra": True, "_periods": p,
                        "fund": {"mcap": li.get("mcap"), "per": per if per and per > 0 else None,
                                 "pbr": per * roe / 100 if per and roe and per > 0 else None}})
    if us:
        import data_us
        px = safe(lambda: data_us.prices(us), {}, "테마 추가종목(미국) 일봉") or {}
        fu = safe(lambda: data_us.fundamentals(list(px)), {}, "테마 추가종목(미국) 펀더멘털") or {}
        for c, df in px.items():
            info = fu.get(c) or {}
            out.append({"code": c, "name": info.get("shortName") or c, "market": "US", "df": df, "flows": None, "extra": True,
                        "fund": {"mcap": info.get("marketCap"), "per": info.get("trailingPE"), "pbr": info.get("priceToBook")},
                        "_info": info})
    log.info("섹터 추가종목(테마·소분류 보정) %d / 요청 %d", len(out), len(want))
    return out


ALL_KR = os.environ.get("QD_SECTOR_ALL_KR", "1") == "1"     # 섹터 탭에 코스피·코스닥 전 종목 (전략 탭은 유니버스 그대로)
MARKET_MIN_MCAP = float(os.environ.get("QD_SECTOR_MIN_MCAP", 0))   # 필요하면 시총 하한(원)으로 줄일 수 있게


def fetch_market(listing: dict, have: set, mode: str | None) -> list[dict]:
    """코스피·코스닥 보통주 전부 (유니버스·추가종목 제외분) → 섹터 탭 전용 최소 컨텍스트.
    일봉은 매번 새로 받고(저장 안 함), 수급은 KRX 일괄 자료가 있으면 그것, 없으면 네이버 모바일 최근 60일(저장 안 함 —
    업종별 월 합계만 sector_monthly.json 에 쌓임). 재무는 DART 캐시를 실행마다 일부씩 채움(fin_kr.json)."""
    if not ALL_KR or mode != "LIVE" or not listing:
        return []
    import data_fin
    import data_kr
    from concurrent.futures import ThreadPoolExecutor
    codes = [c for c, v in listing.items() if ("KR", c) not in have and data_kr._is_common_stock(v.get("name") or "", c)
             and (v.get("mcap") or 0) >= MARKET_MIN_MCAP]

    def px(c):
        df = safe(lambda: data_kr._naver_ohlcv(c), None, f"전 종목 일봉 {c}")
        return c, (df if df is not None and len(df) >= 30 else None)
    with ThreadPoolExecutor(8) as ex:
        got = dict(ex.map(px, codes))
    codes = [c for c in codes if got.get(c) is not None]

    def fl(c):
        rows = safe(lambda: data_kr._krx_rows(c), [], "") or []
        if not rows:
            rows = safe(lambda: data_kr._flows_mobile(c, 60), [], "") or []
        if not rows:
            return c, None
        df = pd.DataFrame(rows).drop_duplicates("date").set_index("date").sort_index()
        return c, df
    with ThreadPoolExecutor(4) as ex:
        flows = dict(ex.map(fl, codes))
    fin = safe(lambda: data_fin.collect("KR", codes), {}, "전 종목 재무") or {}
    out = []
    for c in codes:
        li = listing[c]
        per, roe = li.get("per"), li.get("roe")
        out.append({"code": c, "name": li.get("name") or c, "market": "KR", "exchange": li.get("market", ""), "df": got[c],
                    "flows": flows.get(c), "extra": "market", "_periods": fin.get(c) or [],
                    "fund": {"mcap": li.get("mcap"), "per": per if per and per > 0 else None,
                             "pbr": per * roe / 100 if per and roe and per > 0 else None}})
    log.info("섹터 탭 전 종목: 일봉 %d / 대상 %d · 수급 %d · 재무 %d", len(out), len(listing), sum(1 for v in flows.values() if v is not None), len(fin))
    return out


def _stock_row(c: dict, d: dict) -> dict:
    df = c["df"]
    cl = df["close"].astype(float)
    px = float(cl.iloc[-1])
    import us_names_ko
    nm = us_names_ko.KO.get(c["code"]) if c["market"] == "US" else None
    r = {"code": c["code"], "name": nm or c["name"], "name_en": c["name"] if nm else None, "mk": c["market"], "ex": c.get("exchange", ""), "price": _f(px, 4),
         "chg1d": _f(cl.iloc[-1] / cl.iloc[-2] - 1) if len(cl) > 1 else None, "extra": bool(c.get("extra"))}
    for n in HORIZONS:
        r[f"r{n}"] = _f(cl.iloc[-1] / cl.iloc[-n - 1] - 1) if len(cl) > n else None
    prev_year = cl[cl.index.year < cl.index[-1].year]
    r["ytd"] = _f(px / prev_year.iloc[-1] - 1) if len(prev_year) else None
    mas = [float(cl.tail(n).mean()) if len(cl) >= n else None for n in HORIZONS]
    r["abv"] = [None if m is None else int(px > m) for m in mas]       # 5·10·20·60·120일선 위 여부 (시장 참여율 계산용)
    if all(m is not None for m in mas):
        r["ma_n"] = int(sum(px > m for m in mas))          # 현재가가 위에 있는 이평선 수 (0~5)
        r["ma"] = "정배열" if all(mas[i] > mas[i + 1] for i in range(4)) else "역배열" if all(mas[i] < mas[i + 1] for i in range(4)) else "혼조"
        r["gap20"] = _f(px / mas[2] - 1)
    # 골든크로스: 단기선이 장기선을 아래→위로 뚫은 지 며칠 됐는지 (지금도 위에 있을 때만, 최근 10거래일 안)
    def gc(a_, b_):
        if len(cl) < b_ + 12:
            return None
        sa, sb_ = cl.rolling(a_).mean().tail(12), cl.rolling(b_).mean().tail(12)
        up = (sa > sb_).tolist()
        if not up[-1]:
            return None
        for i in range(len(up) - 1, 0, -1):
            if up[i] and not up[i - 1]:
                return len(up) - 1 - i
        return None
    r["gc520"], r["gc2060"] = gc(5, 20), gc(20, 60)
    r["pre"] = bool(r.get("ma") != "정배열" and (r["gc520"] is not None or r["gc2060"] is not None)
                    and r.get("gap20") is not None and r["gap20"] > 0)        # 정배열 전환 직전 (최근 골든크로스 + 20일선 위)
    hi = float(cl.tail(250).max())
    r["off_hi"] = _f(px / hi - 1) if hi else None           # 52주 고점 대비
    if "volume" in df:
        tv = (cl * df["volume"].astype(float)).tail(20)
        if len(tv) >= 20 and tv.mean() > 0:
            r["tv20"] = _f(tv.mean(), 0)                       # 20일 평균 거래대금
            r["tv_chg"] = _f(tv.tail(5).mean() / tv.mean() - 1)  # 거래대금 증가율: 최근 5일 평균 ÷ 20일 평균 − 1
        vo = df["volume"].astype(float).tail(20)
        if len(vo) >= 20 and vo.mean() > 0:
            r["v20"] = _f(vo.mean(), 0)                        # 20일 평균 거래량 (주)
            r["vol_chg"] = _f(vo.tail(5).mean() / vo.mean() - 1)   # 거래량 증가율: 최근 5일 평균 ÷ 20일 평균 − 1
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
        def amt5(a, q):
            if a in fl and fl[a].notna().tail(5).sum() >= 3:
                return float(fl[a].fillna(0).tail(5).sum())
            if q in fl:
                return float((fl[q].fillna(0) * cl.reindex(fl.index).ffill()).fillna(0).tail(5).sum())
            return None
        r["f5"], r["i5"] = _f(amt5("foreign_amt", "foreign"), 0), _f(amt5("inst_amt", "inst"), 0)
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
        # 기관 세부(연기금·투신·사모): KRX 금액 자료가 있는 날만 합산, 한 달 내내 없으면 None
        subs = []
        for k in ("pension_amt", "trust_amt", "pe_amt"):
            if k in fl:
                v = pd.Series(pd.to_numeric(fl[k], errors="coerce").values, index=per)
                subs.append((v.groupby(level=0).sum(min_count=1), v.notna().groupby(level=0).sum()))
            else:
                subs.append((None, None))
        first = per[0]        # 첫 달은 중간부터 기록됐을 수 있어 제외
        res = {}
        for m in fm.index:
            if m == first and idx[0].day > 3:
                continue
            row = [float(fm[m]), float(im.get(m, 0))]
            for sv, cnt in subs:
                row.append(float(sv[m]) if sv is not None and m in sv and cnt[m] >= 10 and sv[m] == sv[m] else None)
            res[m] = row
        out[c["code"]] = res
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
    fx = read_fix()
    if ALL_KR or any(t.get("raw") for t in themes):       # 테마 파일의 종목명도 전 종목 목록으로 변환하도록 보정 목록에 빈 묶음으로 넘김
        fx = fx + [{"ind": None, "items": []}]
    fix_map, listing, fix_miss, by_name, norm = safe(lambda: resolve_fix(fx, base, d.get("mode")),
                                                     ({}, {}, [], {}, str), "소분류 보정") or ({}, {}, [], {}, str)
    fix_map = {k: v for k, v in fix_map.items() if v}
    for t in themes:                             # 테마의 종목명 → 코드
        for nm in t.pop("raw", []):
            code = by_name.get(norm(nm))
            if code:
                t["codes"].append(code)
                t["names"][code] = nm
            else:
                fix_miss.append(f"테마 {t['name']}: {nm}")
        t["codes"] = list(dict.fromkeys(t["codes"]))
    extras = safe(lambda: fetch_extras(themes, {(c["market"], c["code"]) for c in base}, d.get("mode"), fix_map, listing), [],
                  "섹터 추가종목") or []
    have = {(c["market"], c["code"]) for c in base + extras}
    market = safe(lambda: fetch_market(listing, have, d.get("mode")), [], "섹터 탭 전 종목") or []
    allc = base + extras + market
    # 유니버스 밖 국내 종목의 소분류(네이버)·대분류(DART 표준산업분류)
    kr_out = [c["code"] for c in extras + market if c["market"] == "KR"]
    if kr_out and d.get("mode") == "LIVE":
        import data_kr
        k2 = safe(lambda: data_kr.industry_map([c["code"] for c in base if c["market"] == "KR"] + kr_out), None, "전 종목 소분류")
        if k2 and k2.get("map"):
            kr_ind = k2
        if os.environ.get("DART_API_KEY"):
            import data_dart
            cmap = safe(data_dart.corp_map, {}, "DART 고유번호") or {}
            ind_ = safe(lambda: data_dart.induty_map(kr_out, cmap), {}, "전 종목 업종코드") or {}
            for c in extras + market:
                if c["market"] == "KR" and not c.get("sector") and ind_.get(c["code"]):
                    c["sector"] = data_dart.ksic_sector(ind_[c["code"]])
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
            r["ind"] = fix_map.get(c["code"]) or kr_map.get(c["code"]) or ""
            if c["code"] in fix_map:
                r["ind_fix"] = kr_map.get(c["code"]) or "추가"
        else:
            info = c.get("_info") or usf.get(c["code"]) or {}
            import sector_ko as K     # 미국 섹터·업종도 한글로 (영문 원문은 big_en·ind_en 에 보관)
            r["big_en"] = info.get("sector") or GICS2Y.get(c.get("sector") or "", c.get("sector") or "")
            r["ind_en"] = info.get("industry") or ""
            r["big"], r["ind"] = K.sector(r["big_en"]), K.industry(r["ind_en"])
    # '@소분류' 참조 테마 → 그 소분류 종목으로 채움 (소분류가 다 정해진 뒤)
    for t in themes:
        for ref in t.pop("refs", []):
            mem = [code for (mk_, code), r_ in rows.items() if mk_ == "KR" and r_.get("ind") == ref]
            if mem:
                t["codes"] += [m_ for m_ in mem if m_ not in t["codes"]]
            else:
                fix_miss.append(f"테마 {t['name']}: @{ref} (그런 소분류 없음)")
    for (mk_, code), r in rows.items():
        r["themes"] = [t["name"] for t in themes if code in t["codes"] and (mk_ == "KR") != t["name"].startswith("(US)")]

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
        if mk == "KR" and any(c.get("extra") == "market" for c in cs):     # 업종·시장 기준 = 국내 전 종목 (우선주·스팩 등 제외)
            import data_kr
            uni = [c["code"] for c in cs if data_kr._is_common_stock(c.get("name") or "", c["code"])]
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
                fixed_extra = [c["code"] for c in cs if c.get("extra") and c["code"] in fix_map and c["code"] not in uni] if key == "ind" else []
                for c in uni + fixed_extra:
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
            mem = sb.setdefault("_members", {}).setdefault(key, {})
            for g, codes in groups.items():
                mon = _group_monthly(me, codes, mcap, equal)
                old = sl.get(g, {})
                sig = ",".join(sorted(codes))
                changed = mem.get(g) is not None and mem.get(g) != sig
                if key == "theme":       # 테마는 구성이 바뀌면 이력도 현재 구성으로 다시 계산
                    old = {}
                if changed:              # 구성 종목이 바뀌면(보정·편입·편출) 일봉이 있는 달은 전부 새 구성으로 다시 계산
                    old.update(mon)
                else:
                    old.update({m: v for m, v in mon.items() if m >= keep_from or m not in old})
                mem[g] = sig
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
                vos = [(x.get("v20") or 0, x.get("vol_chg")) for x in rs if x.get("vol_chg") is not None]
                st["vol_chg"] = _f(sum(a * (1 + b) for a, b in vos) / sum(a for a, _ in vos) - 1) if vos and sum(a for a, _ in vos) else None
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
                        for m, v in (mflow.get(c) or {}).items():
                            x = fnew.setdefault(m, [0.0, 0.0, None, None, None])
                            x[0] += v[0]; x[1] += v[1]
                            for j in (2, 3, 4):       # 연기금·투신·사모: 자료 있는 종목만 합산
                                if len(v) > j and v[j] is not None:
                                    x[j] = (x[j] or 0.0) + v[j]
                    fs = sb.setdefault("_flow", {}).setdefault(key, {})
                    fo = {} if key == "theme" or changed else fs.get(g, {})
                    rnd = lambda v: [round(v[0]), round(v[1])] + [None if x is None else round(x) for x in v[2:]]
                    fo.update({m: rnd(v) for m, v in fnew.items() if m >= keep_from or m not in fo or
                               (any(x is not None for x in v[2:]) and all(x is None for x in fo[m][2:]))})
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
            pos = {g["name"]: {} for g in gl}           # 달마다 실제 순위 (1 = 1위)
            for m in months:
                xs = sorted([(g["monthly"][m], g["name"]) for g in gl if m in g["monthly"]], reverse=True)
                for i, (_, nm) in enumerate(xs):
                    pos[nm][m] = i + 1
            for g in gl:
                g["pos"] = pos[g["name"]]
                st5 = 0
                for m in reversed(months):           # 이번 달(진행 중) 포함, 최근부터 연속 5위 안
                    if g["pos"].get(m, 99) <= 5:
                        st5 += 1
                    else:
                        break
                g["top5"] = st5
            for g in gl:
                g["rank"] = ranks[g["name"]]
                g.update(_labels(g["monthly"], months, cur, ranks[g["name"]], bench))
            gl.sort(key=lambda g: -(g.get("r20") if g.get("r20") is not None else -9))
            levels.append({"key": key, "name": lname, "groups": gl, "src": _src(mk, key, kr_ind), "months": months})
        out["markets"][mk] = {"levels": levels, "bench": {"monthly": bench, **bench_now},
                              "n": len(uni), "n_extra": len(cs) - len(uni), "cands": _cands(mk, levels, rows)}
        if mk == "KR":
            out["markets"][mk]["fix_miss"] = fix_miss
    write_json(STATE, saved)
    out["_alerts"] = label_alerts(out, d.get("mode"))
    # 뉴스로 본 관심 섹터 (테마별 구글 뉴스 매칭)
    import news_themes
    names = {code: r["name"] for (mk_, code), r in rows.items() if mk_ == "KR"}
    nw = safe(lambda: news_themes.build([{"name": t["name"], "codes": t["codes"]} for t in themes], names, d.get("mode")), {}, "뉴스 관심 섹터") or {}
    out["_alerts"] += nw.pop("_alerts", [])
    if nw:
        out["news"] = nw
    out["stocks"] = {f"{mk}:{c}": r for (mk, c), r in rows.items()}
    out["_extras"] = extras + market          # build.py 가 차트 JSON 을 쓰고 뺌 (sectors.json 에는 안 들어감)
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
TOP5 = "3개월 연속 5위 안"


def vol_gate(g: dict, rule: dict | None = None) -> tuple[bool, str]:
    """거래대금·거래량 조건 묶음 (PanWatch 방식 AND/OR). → (통과 여부, 설명 글)"""
    rule = rule or C.SECTOR_ALERT
    tv, vo = g.get("tv_chg"), g.get("vol_chg")
    conds = []
    if rule.get("tv_chg_min") is not None:
        conds.append(("거래대금", tv, rule["tv_chg_min"]))
    if rule.get("vol_chg_min") is not None:
        conds.append(("거래량", vo, rule["vol_chg_min"]))
    if not conds:
        return True, ""
    oks = [v is not None and v >= th for _, v, th in conds]
    join = str(rule.get("join") or "OR").upper()
    ok = all(oks) if join == "AND" else any(oks)
    txt = " · ".join(f"{nm} {_pp(v, 0)}{'✓' if o else ''}" for (nm, v, _), o in zip(conds, oks))
    need = " · ".join(f"{nm} +{th * 100:.0f}%" for nm, _, th in conds)
    how = "" if len(conds) == 1 else (" 둘 다" if join == "AND" else " 중 하나 이상")
    return ok, f"{txt} (조건: {need}{how} {'충족' if ok else '미달'})"


def label_alerts(out: dict, mode: str | None, today: str | None = None) -> list[dict]:
    """소분류·테마의 상태가 '신규 부상' / '반짝 후 이탈'로 바뀌거나 '5위 안 3개월 연속'이 되면 알림 (평일 08시 알림·메일과 같은 경로).
    (12/21 PanWatch 방식) 상승 쪽 알림(SECTOR_ALERT['gate'])은 거래대금·거래량 조건 묶음을 통과해야 보냄.
    상태가 바뀐 날 조건이 안 맞으면 wait_days 동안 기다렸다가 조건이 맞는 날 보냄. 같은 업종·같은 상태는 cooldown_days 안에 다시 안 보냄."""
    R = C.SECTOR_ALERT
    prev = read_json(LABEL_STATE, {}) or {}
    pl = prev.get("labels") or {}
    today = today or now_kst().strftime("%Y-%m-%d")
    days = lambda a, b: (pd.Timestamp(a) - pd.Timestamp(b)).days
    cur, lines, keys = {}, {lb: [] for lb in ALERT_ON + (TOP5,)}, {lb: [] for lb in ALERT_ON + (TOP5,)}
    held = 0
    for mk, M in out["markets"].items():
        for lv in M["levels"]:
            if lv["key"] == "big":
                continue
            for g in lv["groups"]:
                k = f"{mk}|{lv['key']}|{g['name']}"
                old = pl.get(k, {})
                known = k in pl                      # 새로 생긴 업종·테마는 첫 회 기준만 저장
                lb = g.get("label", "")
                t5 = g.get("top5", 0)
                rec = {"label": lb, "top5": t5, "alerted": dict(old.get("alerted", {})), "since": {}, "from": {}}
                osince = old.get("since", {})
                tag = ("KR" if mk == "KR" else "US") + (" 테마" if lv["key"] == "theme" else "")
                gate_ok, gate_txt = vol_gate(g, R)
                events = []
                if lb in ALERT_ON:
                    since = today if (known and old.get("label") != lb) else osince.get(lb)
                    if since:
                        rec["since"][lb] = since
                        rec["from"][lb] = (old.get("label") or "없음") if since == today else (old.get("from") or {}).get(lb, "없음")
                        events.append((lb, since))
                if t5 >= 3:
                    since = today if (known and old.get("top5", 0) < 3) else osince.get("top5")
                    if since:
                        rec["since"]["top5"] = since
                        events.append((TOP5, since))
                for ev, since in events:
                    ak = "top5" if ev == TOP5 else ev
                    last = rec["alerted"].get(ak)
                    if last and last >= since:
                        continue                         # 이번 상태 변화는 이미 알림
                    if last and days(today, last) < R["cooldown_days"]:
                        continue
                    if days(today, since) > R["wait_days"]:
                        continue                         # 기다리는 기간이 지남 — 이번 변화는 알리지 않음
                    if ev in R["gate"] and not gate_ok:
                        held += 1
                        continue                         # 거래 조건 미달 → 다음 실행에 다시 확인
                    rec["alerted"][ak] = today
                    wait = f" · 상태 변화 {days(today, since)}일 뒤 조건 충족" if since != today else ""
                    if ev == TOP5:
                        ps = " → ".join(f"{int(m[5:])}월 {p}위" for m, p in sorted(g.get("pos", {}).items())[-t5:])
                        txt = f"[{tag}] {g['name']} · {ps} · 20일 {_pp(g.get('r20'))}"
                    else:
                        txt = (f"[{tag}] {g['name']} · 20일 {_pp(g.get('r20'))} · 연초 {_pp(g.get('ytd'))} · "
                               f"상위권 {g.get('topq12')}/{g.get('n12')}개월 (이전 상태: {rec['from'].get(ev, '없음')})")
                    if ev in R["gate"]:
                        txt += f" · {gate_txt}{wait}"
                    lines[ev].append(txt)
                    keys[ev].append(f"sector|{k}|{ev}")
                cur[k] = rec
    write_json(LABEL_STATE, {"date": today, "labels": cur})
    if held:
        log.info("섹터 알림: 거래대금·거래량 조건 미달로 보류 %d건 (최대 %d일 기다림)", held, R["wait_days"])
    if mode != "LIVE":
        return []
    al = []
    for lb, ls in lines.items():
        if ls:
            al.append({"ts": today, "kind": "sector", "level": "warn" if lb == "반짝 후 이탈" else "info",
                       "title": f"[섹터] {lb} {len(ls)}개 업종", "lines": ls, "keys": keys[lb]})
    return al


def _pp(v, nd=1):
    return "-" if v is None else f"{v * 100:+.{nd}f}%"


LEAD = ("주도 지속", "신규 부상")


def _cands(mk: str, levels: list[dict], rows: dict) -> list[dict]:
    """주도주 후보: '주도 지속'·'신규 부상' 소분류·테마 안에서
    ① 52주 고점 5% 이내 ② 거래대금 5일/20일 +50% 이상 ③ 정배열 또는 전환 직전(최근 10일 골든크로스 + 20일선 위)
    ④ (국내만) 외국인+기관 5일 순매수. 전부 = 후보, ③ 포함 하나 빠짐 = 근접."""
    seen, out = {}, []
    for lv in levels:
        if lv["key"] == "big":
            continue
        for g in lv["groups"]:
            if g.get("label") not in LEAD:
                continue
            for code in g["codes"]:
                r = rows.get((mk, code))
                if not r:
                    continue
                hi = r.get("off_hi") is not None and r["off_hi"] >= -0.05
                tv = r.get("tv_chg") is not None and r["tv_chg"] >= 0.5
                al = r.get("ma") == "정배열" or bool(r.get("pre"))
                fl = None
                if mk == "KR":                       # ④ 외국인+기관 5일 순매수 (국내만)
                    fl = r.get("f5") is not None and (r.get("f5") or 0) + (r.get("i5") or 0) > 0
                n = hi + tv + al + bool(fl)
                need = 4 if mk == "KR" else 3
                if not al or n < need - 1:
                    continue
                if code in seen:
                    seen[code]["groups"].append(g["name"])
                    continue
                x = {"code": code, "group": g["name"], "groups": [g["name"]], "level": lv["key"], "label": g["label"],
                     "hi": hi, "tv": tv, "al": al, "fl": fl, "n": n, "full": n == need, "align": "정배열" if r.get("ma") == "정배열" else "전환 직전",
                     "gc520": r.get("gc520"), "gc2060": r.get("gc2060")}
                seen[code] = x
                out.append(x)
    out.sort(key=lambda x: (-x["n"], x["label"] != "주도 지속", -(rows[(mk, x["code"])].get("tv_chg") or 0)))
    return out[:60]
