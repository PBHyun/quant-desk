import io, sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import data_us as U
from util import session, read_json
import requests
old = read_json(U.UNI_PARTS, {})
for ex, mn, mx in (("nasdaq", 2e9, 200), ("nyse", 1e10, 120)):
    t = time.time()
    d = U._screener(ex, mn)
    sp = {r["code"] for k in ("sp500", "ndx") for r in old[k]["rows"]}
    top = d[~d.code.isin(sp)].head(mx)
    o = [r["code"] for r in old[ex]["rows"]]
    print("SCR", ex, len(d), "sec", round(time.time() - t, 1), "| 상위", len(top), "겹침", len(set(top.code) & set(o)))
    print("  새로", [(r.code, r["name"][:25], round(r.mcap / 1e9, 1)) for _, r in top[~top.code.isin(o)].iterrows()][:50])
    print("  빠짐", [c for c in o if c not in set(top.code)][:50])

import yfinance as yf
for c in ["IBIT","VFS","BZ","ARWR","FSV","VICR","CCZ","BNS","WDS","BBDO","USFD","THC","FTI","AMRZ"]:
    try:
        i = yf.Ticker(c).info
        print("SCRX", c, i.get("quoteType"), i.get("exchange"), i.get("marketCap"), i.get("longName"), "|", i.get("shortName"), c in sp)
    except Exception as e: print("SCRX", c, e)
t = time.time(); u = U.universe(); print("SCRU", len(u), int(u["ndx"].sum()), u["index"].value_counts().to_dict(), round(time.time() - t), "sec", "ANT" in set(u[u.ndx].code), "CRWV" in set(u[u.ndx].code), int((u.sector.fillna("")=="").sum()))
