import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import home as H, data_flows as F, data_macro as M
from strategies import regime as R
from util import safe
def p(*a): print("RT", *a)
import io, pandas as pd
from util import session
for sosok in ("01", "02"):
    r = session().get("https://finance.naver.com/sise/investorDealTrendDay.naver", timeout=20, params={"bizdate": "20261224", "sosok": sosok, "page": 1}, headers={"Referer": "https://finance.naver.com/sise/sise_trans_style.naver"})
    r.encoding = "euc-kr"; p("raw", sosok, r.status_code, len(r.text), repr(r.text[:200]))
    for t in pd.read_html(io.StringIO(r.text))[:2]: p("tb", t.shape, list(t.columns)); p(t.head(5).values.tolist())
p("inv", safe(H.investors, None, "inv"))
t=time.time(); w = H.why({"KR":{"day":"2026-12-24","moves":"코스피 +0.5%, 코스닥 -0.6%"},"US":{"day":"2026-12-23","moves":"S&P 500 +0.8%, 나스닥100 +1.2%, 필라델피아 반도체 +1.7%"},"JP":{"day":"2026-12-24","moves":"닛케이225 +0.5%"}})
p("why sec", round(time.time()-t))
for mk, xs in w.items():
    for x in xs: p(mk, x["t"], "<=", [s["title"][:60]+"|"+s["time"] for s in x["src"]])
e = F.etf_flows()
p("etf ok", e["n_ok"], "pend", e["n_pending"], "stale", e["n_stale"], [(b["key"], b["ok"], b.get("f1w"), b.get("f4w"), b.get("part")) for b in e["buckets"]])
p("sig", [s["title"] for s in F.signals(e, {}, {}, {})])
c, raw = M.collect(); c = c["cards"]
p("reserves", c.get("RESERVES",{}).get("last"), c.get("RESERVES",{}).get("unit")); p("notable", [(x["name"], x["chg1d"]) for x in c.values() if x.get("notable")])
l = R.liquidity(raw); p("liq", l["score"], l["label"], [(k["name"], round(k["signal"],2) if k["signal"] is not None else None, k["note"]) for k in l["components"]])
for mk in ("KR","US","JP"): p("v", mk, json.dumps(H.verdict(mk, c), ensure_ascii=False))
