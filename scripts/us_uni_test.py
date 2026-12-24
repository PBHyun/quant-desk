import json
from util import session
import home as H, data_dart as DD
s=session().get("https://pbhyun.github.io/quant-desk/data/sectors.json",timeout=60).json()
e=H.big_earnings(s["stocks"])
print("RT",json.dumps([(x["name"],x["date"]) for x in e if x["mk"]=="KR"],ensure_ascii=False))
print("RT raw",DD.last_year_results(["005930","000660","005380","000270","105560"],DD.corp_map(),60))
