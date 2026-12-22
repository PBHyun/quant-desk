"""새로 뜬 테마의 뒷성적 자동 기록 (12/22).

- 유형: 뜨기 전날 기준 추세. '추세 상승 중'(20일선≥60일선, 주가 60일선 위) / '하락 중 반등'(20일선<60일선이고 급등 뒤에도 60일선 아래) / '전환 시도'(그 외)
- 성적: 테마를 알 수 있는 시점이 다음 날 아침이므로 '다음 거래일 시가 → 1·5·20거래일째 종가', 국내 전 종목 단순평균을 뺀 초과수익도 함께
- 비교 기준(base): 같은 조건으로 급등한 모든 종목의 최근 약 1년 성적 (현재 상장 종목만이라 상장폐지 종목은 빠짐)
기록은 state/rising_track.json (약 1년)."""
import os

import numpy as np
import pandas as pd

import config as C
from util import read_json, write_json

TRACK = os.path.join(C.STATE_DIR, "rising_track.json")
KS = (1, 5, 20)
TYPES = ("추세 상승 중", "전환 시도", "하락 중 반등")
KEEP_DAYS = 260
_f = lambda x, n=4: None if x is None or not np.isfinite(x) else round(float(x), n)


def frames(ctxs: list[dict], cut=None) -> dict | None:
    """국내 종목 일봉 → 시가·종가·거래량 표 + 유형·이후 수익률. cut(장중이면 오늘) 이후 봉은 버림."""
    o, c, v = {}, {}, {}
    for x in ctxs:
        df = x.get("df")
        if x.get("market") != "KR" or df is None or "volume" not in df or "open" not in df:
            continue
        df = df[~df.index.duplicated(keep="last")].tail(330)
        if cut is not None:
            df = df[df.index < cut]
        o[x["code"]], c[x["code"]], v[x["code"]] = df["open"].astype(float), df["close"].astype(float), df["volume"].astype(float)
    if not c:
        return None
    c = pd.DataFrame(c).sort_index()
    # 일부 종목에만 있는 날(잘못된 봉) 제거
    c = c[c.notna().sum(axis=1) >= max(1, c.shape[1] * 0.3)]
    o, v = pd.DataFrame(o).reindex(c.index), pd.DataFrame(v).reindex(c.index)
    ma20, ma60 = c.rolling(20).mean(), c.rolling(60).mean()
    p, p20, p60 = c.shift(1), ma20.shift(1), ma60.shift(1)
    up = (p20 >= p60) & (p >= p60)
    dn = (p20 < p60) & (p < p60) & (c < ma60)
    typ = pd.DataFrame(np.where(up, 0, np.where(dn, 2, 1)), index=c.index, columns=c.columns).where(p60.notna())
    ent = o.shift(-1).where(lambda z: z > 0)
    fwd = {k: c.shift(-k) / ent - 1 for k in KS}
    mkt = {k: fwd[k].clip(-0.5, 1).mean(axis=1) for k in KS}
    return {"c": c, "v": v, "typ": typ, "fwd": fwd, "mkt": mkt}


def type_of(F: dict, day: str, codes: list[str]) -> str | None:
    """테마 유형 = 종목 유형의 다수결 (동률이면 '전환 시도')."""
    d = pd.Timestamp(day)
    if d not in F["typ"].index:
        return None
    t = F["typ"].loc[d].reindex(codes).dropna().astype(int).tolist()
    if not t:
        return None
    n = [t.count(i) for i in range(3)]
    return TYPES[n.index(max(n))] if n.count(max(n)) == 1 else TYPES[1]


def baseline(F: dict, excl: set, rule) -> dict:
    """rule(상승률 표, 거래대금 표) → 급등 여부 표. 유형별 급등 종목의 이후 성적."""
    c = F["c"]
    hit = rule(c.pct_change(fill_method=None), c * F["v"]) & F["typ"].notna()
    hit.loc[:, [x for x in c.columns if x in excl]] = False
    out, days = [], c.index[hit.any(axis=1)]
    for i, nm in enumerate(TYPES):
        r = {"type": nm, "n": int((hit & (F["typ"] == i)).values.sum())}
        for k in KS:
            m = hit & (F["typ"] == i)
            x = F["fwd"][k].where(m).stack().dropna()
            e = F["fwd"][k].sub(F["mkt"][k], axis=0).where(m).stack().dropna()
            r[f"r{k}"], r[f"med{k}"], r[f"x{k}"] = _f(x.mean()), _f(x.median()), _f(e.mean())
            r[f"win{k}"], r[f"n{k}"] = _f((x > 0).mean() if len(x) else None, 3), len(x)
        out.append(r)
    return {"from": str(days[0].date()) if len(days) else None, "to": str(c.index[-1].date()), "rows": out}


def update(F: dict, day: str, themes: list[dict]) -> dict:
    """오늘 뜬 테마를 기록하고(같은 날은 새 결과로 교체), 지난 기록의 성적을 채움."""
    tr = read_json(TRACK, {}) or {}
    tr[day] = [{"name": t["name"], "new": t["new"], "known": t["known"], "first": t["days"] == 1, "type": t.get("type"), "avg": t["avg"],
                "codes": [s["code"] for s in t["stocks"]], "names": [s["name"] for s in t["stocks"]][:4]} for t in themes]
    tr = dict(sorted(tr.items())[-KEEP_DAYS:])
    for d, ls in tr.items():
        ts = pd.Timestamp(d)
        if ts not in F["c"].index:
            continue
        for e in ls:
            for k in KS:
                if e.get(f"r{k}") is not None:           # 한번 채운 성적은 고정
                    continue
                x = _f(F["fwd"][k].loc[ts].reindex(e["codes"]).mean())
                if x is not None:
                    e[f"r{k}"], e[f"x{k}"] = x, _f(x - F["mkt"][k].loc[ts])
            if e.get("r5") is not None:
                e["res"] = "이어짐" if e["r5"] > 0 and e["x5"] > 0 else "반짝"
    write_json(TRACK, tr)
    st = []
    ev = [e for ls in tr.values() for e in ls if e.get("first")]       # 같은 테마를 여러 번 세지 않게 처음 뜬 날만
    for nm in TYPES:
        g = [e for e in ev if e.get("type") == nm]
        r = {"type": nm, "n": len(g)}
        for k in KS:
            x = [e[f"r{k}"] for e in g if e.get(f"r{k}") is not None]
            r[f"r{k}"], r[f"n{k}"] = _f(np.mean(x)) if x else None, len(x)
            r[f"x{k}"] = _f(np.mean([e[f"x{k}"] for e in g if e.get(f"x{k}") is not None])) if x else None
        g5 = [e for e in g if e.get("res")]
        r["cont"] = _f(np.mean([e["res"] == "이어짐" for e in g5]), 3) if g5 else None
        st.append(r)
    recent = [{**{k: e.get(k) for k in ("name", "type", "avg", "r1", "r5", "r20", "x5", "x20", "res", "new", "names")}, "day": d, "n": len(e["codes"])}
              for d, ls in sorted(tr.items(), reverse=True) for e in ls if e.get("first")][:40]
    return {"stats": st, "recent": recent, "days": len(tr)}


def candidates(day: str, today: list[dict], min_days: int = 3, window: int = 10) -> list[dict]:
    """최근 window 거래일 기록 중 min_days 일 이상 뜬 미등록 테마 → themes.txt 등록 후보."""
    tr = read_json(TRACK, {}) or {}
    ds = [d for d in sorted(tr) if d <= day][-window:]
    reg = {t["name"] for t in today if t["known"]}
    acc = {}
    for d in ds:
        for e in tr[d]:
            if e.get("known") or e["name"] in reg:
                continue
            a = acc.setdefault(e["name"], {"name": e["name"], "days": [], "codes": {}})
            a["days"].append(d)
            for c in e["codes"]:
                a["codes"][c] = a["codes"].get(c, 0) + 1
    out = [a for a in acc.values() if len(a["days"]) >= min_days]
    for a in out:
        a["codes"] = [c for c, _ in sorted(a["codes"].items(), key=lambda x: -x[1])][:15]
    return sorted(out, key=lambda a: -len(a["days"]))
