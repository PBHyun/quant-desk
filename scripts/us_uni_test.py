import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import news_themes as N, data_kr as K, sectors as S
from util import read_json, session
L = read_json("state/kr_listing.json")["items"]; names = {c: v["name"] for c, v in L.items()}
cap = {v["name"]: v.get("mcap") or 0 for v in L.values()}
# --- 1) 지금 방식 진단
themes = [t for t in S.read_themes() if not t["name"].startswith("(US)")]
inv = {n: c for c, n in names.items()}
for t in themes: t["codes"] = [inv.get(c, c) for c in t["codes"] + (t.get("raw") or [])]
kw = N.read_keywords(); qs = [("G", q) for q in N.GENERAL]
for t in themes:
    w, s = N._terms(t, kw, names); p = (w[:4] + s[:3])[:6]
    if p: qs.append(("T", " OR ".join(f'"{x}"' if " " in x else x for x in p)))
def job(x):
    try: return x[0], N._rss(x[1])[:60]
    except Exception as e: return x[0], []
arts = {}
with ThreadPoolExecutor(4) as ex:
    for tag, r in ex.map(job, qs):
        for a in r: arts.setdefault(N._norm(a["title"])[:60], {**a, "tag": tag})
al = list(arts.values()); n = len(al)
big = sorted((x for x in cap if len(x) >= 3), key=lambda x: -cap[x])[:20]
b = [a for a in al if any(x in a["title"] for x in big) or re.search("삼전|하이닉스|삼성전자", a["title"])]
three = [a for a in al if re.search("삼전|하이닉스|삼성전자|삼성전기", a["title"])]
neg = [a for a in al if re.search("하락|급락|약세|폭락|내림|떨어|↓|하한가|추락|부진", a["title"])]
print("M1 기사", n, "일반검색", sum(a["tag"] == "G" for a in al), "테마검색", sum(a["tag"] == "T" for a in al))
print("M1 시총20 언급", len(b), "삼전·하닉·전기", len(three), "하락성", len(neg))
tok = [set(re.findall(r"[가-힣A-Za-z0-9]{2,}", a["title"])) for a in al]
seen, dup = [], 0
for t in tok:
    if any(len(t & s) / max(1, len(t | s)) >= 0.45 for s in seen): dup += 1
    else: seen.append(t)
print("M1 거의 같은 제목", dup)
cn = Counter(x for a in al for x in cap if len(x) >= 3 and x in a["title"]); tot = sum(cn.values())
print("M1 종목언급", tot, "종목수", len(cn), "상위10 비중", round(sum(v for _, v in cn.most_common(10)) / tot, 3), cn.most_common(10))
# --- 2) 가격 먼저 방식 시제품
d = K._krxapi_day(); rows = []
for path in ("sto/stk_bydd_trd", "sto/ksq_bydd_trd"):
    for it in K._krxapi(path, d):
        c = str(it.get("ISU_CD") or "").strip()[-6:]; nm = it.get("ISU_NM", "")
        if K._is_common_stock(nm, c): rows.append((c, names.get(c, nm), K.num(it.get("FLUC_RT")), K.num(it.get("ACC_TRDVAL")) / 1e8, K.num(it.get("MKTCAP")) / 1e8))
mv = sorted((r for r in rows if r[2] >= 8 and r[3] >= 50), key=lambda r: -r[2])
print("M2 기준일", d, "전종목", len(rows), "+8%·50억", len(mv), "중 지금 기사에 언급된 종목", sum(1 for r in mv if cn.get(r[1])))
ind = read_json("state/kr_industry.json")["map"]
g = Counter(ind.get(r[0], "?") for r in mv); alln = Counter(ind.get(r[0], "?") for r in rows)
print("M2 업종", [(k, v, alln[k]) for k, v in g.most_common(12)])
def sj(r):
    try: res = N._rss(f'"{r[1]}" (특징주 OR 급등 OR 강세 OR 상한가)')
    except Exception: return r, []
    return r, [a["title"] for a in res if r[1] in a["title"]][:6]
with ThreadPoolExecutor(4) as ex: got = list(ex.map(sj, mv[:70]))
print("M2 이유 기사 있음", sum(1 for _, h in got if h), "/", len(got))
wd = defaultdict(set)
for r, h in got:
    print("M3", r[1], f"{r[2]:.1f}%", f"{r[3]:.0f}억", ind.get(r[0]), "|", " / ".join(x[:60] for x in h[:2]))
    for w in {w for x in h for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", x)}: wd[w].add(r[1])
print("M4", [(w, len(v), sorted(v)[:6]) for w, v in sorted(wd.items(), key=lambda x: -len(x[1])) if len(v) >= 3][:70])
