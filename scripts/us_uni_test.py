import json
import home as H
from util import safe
h={}
print("RT inv",json.dumps(safe(lambda: H.investors(h),None,"inv"),ensure_ascii=False)); print("RT h",h)
days=["2026-12-18","2026-12-21","2026-12-22","2026-12-23"]
h2={d:{"p":1e11,"f":2e11,"i":-3e11} for d in days}
print("RT inv5",safe(lambda: H.investors(h2),None,"inv5"))
