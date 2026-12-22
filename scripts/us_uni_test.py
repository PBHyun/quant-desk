import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from concurrent.futures import ThreadPoolExecutor
import data_kr as K, sectors as S, rising_themes as R
from util import read_json, safe
L = read_json("state/kr_listing.json")["items"]; ind = read_json("state/kr_industry.json")["map"]
codes = [c for c, v in L.items() if K._is_common_stock(v["name"], c)]
t0 = time.time()
with ThreadPoolExecutor(8) as ex: got = dict(zip(codes, ex.map(lambda c: safe(lambda: K._naver_ohlcv(c), None, c), codes)))
cs = [{"code": c, "market": "KR", "df": d} for c, d in got.items() if d is not None and len(d) >= 30]
rows = {("KR", x["code"]): {"name": L[x["code"]]["name"], "ind": ind.get(x["code"]) or "", "mcap": L[x["code"]].get("mcap")} for x in cs}
print("RT data", len(cs), round(time.time() - t0), "s")
known = [t["name"] for t in S.read_themes() if not t["name"].startswith("(US)")]
t0 = time.time(); r = R.build(cs, rows, known, "LIVE"); print("RT sec", round(time.time() - t0))
for t in r["themes"]: print("RT", t["name"], "|", t["reason"], "| new", t["new"], t["known"], "|", t["type"], [(s["name"], s["chg"], round(s["tv"] / 1e8)) for s in t["stocks"]])
print("RT base", json.dumps(r["base"], ensure_ascii=False)); print("RT track", json.dumps(r["track"], ensure_ascii=False)[:600]); print("RT singles", [(s["name"], s["why"]) for s in r["singles"]]); print("RT al", r["_alerts"], r["reg"])
r.pop("_alerts"); print("RJSON" + json.dumps(r, ensure_ascii=False))
