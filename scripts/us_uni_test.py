import io, sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import data_us as U
from util import session, read_json
import requests
U._NASDAQ_DOWN = True
for u in ["https://stockanalysis.com/list/nasdaq-100-stocks/", "https://www.slickcharts.com/nasdaq100"]:
    try:
        r = requests.get(u, timeout=(5, 25), headers={"User-Agent": U.UA})
        tk = [t for t in (x["code"] for x in read_json(U.UNI_PARTS, {})["ndx"]["rows"]) if t.replace("-", ".") in r.text]
        for tb in pd.read_html(io.StringIO(r.text)):
            print("NDXTB", tb.shape, list(tb.columns)[:7], tb.iloc[0].tolist()[:5])
            c = [x for x in tb.columns if str(x) in ("Symbol", "Ticker")]
            if c and len(tb) > 80:
                n = set(tb[c[0]].astype(str).str.replace(".", "-")); o = {x["code"] for x in read_json(U.UNI_PARTS, {})["ndx"]["rows"]}
                print("NDXDIFF", len(n), "새로", sorted(n - o), "빠짐", sorted(o - n))
        print("NDXSRC", r.status_code, len(r.text), len(tk), u[:80], "|", repr(r.text[:150]))
    except Exception as e:
        print("NDXSRC FAIL", u[:80], str(e)[:120])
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
