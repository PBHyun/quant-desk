import json, os
from util import session, safe, read_json
import home as H, config as C, data_macro as M
B="https://pbhyun.github.io/quant-desk/data/"
g=lambda n: session().get(B+n,timeout=60).json()
d,s,m=g("daily.json"),g("sectors.json"),g("macro.json")
for mk in ("KR","US"): print("RT facts",mk,H.facts(mk,d["markets"][mk],None))
r=H.build(d,m["cards"],"LIVE",s["stocks"])
print("RT inv",json.dumps(r["markets"]["KR"].get("inv"),ensure_ascii=False))
for mk,x in r["markets"].items(): print("RT read",mk,x.get("read"),[w["t"] for w in x["why"]])
print("RT earn",json.dumps(r["earn"],ensure_ascii=False))
print("RJSON"+json.dumps(r,ensure_ascii=False))
