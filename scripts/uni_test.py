"""국내 유니버스 대체 경로 점검 (수동 실행 전용, 저장소·대시보드는 건드리지 않음).
KRX Open API(2027-01-29 종료) 대신 공공데이터포털(DATA_GO_KR_KEY)만으로 코스피 200·코스닥 150을 채울 수 있는지,
두 경로의 종목 구성이 얼마나 같은지, 기준일이 며칠 늦는지 비교. 덤으로 KRX 비로그인 조회 가능 여부도 확인.
결과는 실행 로그와 Actions 실행 화면의 요약(Summary)에 표로 남김."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
import data_kr as K  # noqa: E402
from util import safe  # noqa: E402


def pick(fn, mk, top):
    got = safe(lambda: fn(mk, top), [], f"{mk}") or []
    got = [g for g in got if K._is_common_stock(g["name"], g["code"]) and g["mcap"] == g["mcap"]]
    return sorted(got, key=lambda g: -g["mcap"])[:top]


lines = ["## 국내 유니버스 대체 경로 점검", "", "| 시장 | 목표 | Open API | 공공데이터포털 | 겹치는 종목 | 공공데이터에만 | Open API에만 |", "|---|---|---|---|---|---|---|"]
summary = {}
t0 = time.time()
gov_day = safe(K._gov_latest_date, None, "공공데이터 기준일") if K._gov_key() else None
api_day = safe(K._krxapi_day, None, "Open API 기준일") if os.environ.get("KRX_API_KEY") else None
for mk, top in (("KOSPI", C.KR_TOP_KOSPI), ("KOSDAQ", C.KR_TOP_KOSDAQ)):
    a = pick(K._krxapi_market_cap, mk, top) if api_day else []
    g = pick(K._gov_market_cap, mk, top) if gov_day else []
    sa, sg = {x["code"] for x in a}, {x["code"] for x in g}
    only_g = [x["name"] for x in g if x["code"] not in sa][:8]
    only_a = [x["name"] for x in a if x["code"] not in sg][:8]
    lines.append(f"| {mk} | {top} | {len(a)} | {len(g)} | {len(sa & sg)} | {', '.join(only_g) or '-'} | {', '.join(only_a) or '-'} |")
    summary[mk] = (len(g), top)
ok = all(n >= top * 0.9 for n, top in summary.values())
lines += ["", f"- 기준일: Open API **{api_day or '없음'}** · 공공데이터포털 **{gov_day or '없음'}**",
          f"- 판정: 공공데이터포털만으로 유니버스 **{'충분 ✅' if ok else '부족 ❌'}** (목표의 90% 이상이면 충분)",
          f"- KRX 비로그인 조회(12/25 이후 기대): **{'가능' if safe(K._krx_anon_probe, False, 'KRX 비로그인') else '불가'}**",
          f"- 소요 {time.time() - t0:.0f}초"]
text = "\n".join(lines)
print(text)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write(text + "\n")
