import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data_kr as K, sectors as S, rising_themes as R, news_themes as N
from util import read_json
L = read_json("state/kr_listing.json")["items"]; ind = read_json("state/kr_industry.json")["map"]
d = K._krxapi_day(); c = []
for p in ("sto/stk_bydd_trd", "sto/ksq_bydd_trd"):
    for it in K._krxapi(p, d):
        code = str(it.get("ISU_CD") or "").strip()[-6:]; nm = it.get("ISU_NM", "")
        if K._is_common_stock(nm, code):
            c.append({"code": code, "name": (L.get(code) or {}).get("name") or nm, "ind": ind.get(code) or "", "mcap": K.num(it.get("MKTCAP")), "chg": K.num(it.get("FLUC_RT")) / 100, "tv": K.num(it.get("ACC_TRDVAL"))})
day = f"{d[:4]}-{d[4:6]}-{d[6:]}"
known = [t["name"] for t in S.read_themes() if not t["name"].startswith("(US)")]
t0 = time.time(); r = R.analyze(day, R.pick(c), known); print("RT sec", round(time.time() - t0))
for t in r["themes"]:
    print("RT", t["name"], "|", t["reason"], "| new", t["new"], t["known"], t["by"], [(s["name"], s["chg"]) for s in t["stocks"]]); [print("RT     -", h["title"]) for h in t["heads"]]
print("RT inds", r["inds"]); print("RT singles", [(s["name"], s["why"]) for s in r["singles"]]); print("RT unk", [(s["name"]) for s in r["unk"]]); print("RT al", r["_alerts"])
nm = {k: v["name"] for k, v in L.items()}; inv = {v: k for k, v in nm.items()}
th = [{"name": t["name"], "codes": [inv.get(x, x) for x in t["codes"] + (t.get("raw") or [])]} for t in S.read_themes()]
os.environ.pop("ANTHROPIC_API_KEY", None); t0 = time.time(); n = N.build(th, nm, "LIVE")
print("RT news", n["n_raw"], n["n_articles"], round(time.time() - t0), "s", [(t["name"], t["n"]) for t in sorted(n["themes"], key=lambda t: -t["n"])[:8]], [k["kw"] for k in n["newkw"]])
r.pop("_alerts"); print("RJSON" + json.dumps(r, ensure_ascii=False))
