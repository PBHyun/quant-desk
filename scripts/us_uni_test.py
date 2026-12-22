import io, sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import data_us as U
from util import session, read_json
import requests
U._NASDAQ_DOWN = True
for u in ["https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund?idType=ticker&interval=monthly&productType=ETF",
          "https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQM/holdings/fund?idType=ticker&productType=ETF",
          "https://www.invesco.com/us/financial-products/etfs/holdings/main/holdings/0?audienceType=Investor&action=download&ticker=QQQ",
          "https://www.ishares.com/uk/individual/en/products/253741/ishares-nasdaq-100-ucits-etf/1506575576011.ajax?fileType=csv&fileName=CNDX_holdings&dataType=fund",
          "https://de.wikipedia.org/wiki/Nasdaq-100"]:
    try:
        r = requests.get(u, timeout=(5, 25), headers={"User-Agent": U.UA})
        tk = [t for t in (x["code"] for x in read_json(U.UNI_PARTS, {})["ndx"]["rows"]) if t.replace("-", ".") in r.text]
        print("NDXSRC", r.status_code, len(r.text), len(tk), u[:80], "|", repr(r.text[:700]))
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
