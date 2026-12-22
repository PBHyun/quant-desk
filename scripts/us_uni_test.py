import io, sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import data_us as U
from util import session, read_json
html = session().get("https://en.wikipedia.org/wiki/Nasdaq-100", timeout=30).text
print("WIKI len", len(html))
for i, tb in enumerate(pd.read_html(io.StringIO(html))):
    print("WIKI", i, tb.shape, [str(c)[:30] for c in tb.columns][:6], tb.iloc[0].astype(str).str[:20].tolist()[:5] if len(tb) else "")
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
