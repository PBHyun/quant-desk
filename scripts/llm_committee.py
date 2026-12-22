"""(선택) LLM 모드: GitHub Secret 에 ANTHROPIC_API_KEY 가 있으면 상위 N 종목에 한해
5인 페르소나 판단을 Claude 로 생성해 규칙 판단을 덮어쓴다.
- 재무 스냅샷이 바뀔 때만 호출 (state/llm_cache.json, 키 = 직원+모델+스냅샷 해시) → 분기 실적 때만 비용 발생
- (12/22) 하루 한 번만 호출: 그날 첫 실행(아침)의 판단을 이후 실행에서 그대로 다시 씀
- 페르소나 체크리스트는 virattt/ai-hedge-fund(MIT) 의 구조를 참고해 한국어로 재작성"""
import hashlib
import json
import os
import re

import config as C
from strategies.committee import AGENTS, SIGN, LABEL
from util import log, now_kst, read_json, session, write_json

CACHE = os.path.join(C.STATE_DIR, "llm_cache.json")
MODEL = os.environ.get("QD_LLM_MODEL") or "claude-haiku-5-5"
MAX_STOCKS = int(os.environ.get("QD_LLM_MAX", 40))

PERSONA = {
    "buffett": "당신은 워렌 버핏의 공개된 투자 철학을 따르는 분석가다. 사업가처럼 본다. 점검: 이해 가능한 사업인가, 지속적으로 높은 ROE와 안정적 마진(해자), "
               "숫자에 드러난 자본배분(BPS 복리·적정 레버리지·꾸준한 현금흐름), 재무체력, 품질 대비 합리적 가격(좋은 회사를 적정가에), 10년 보유 가능성.",
    "munger": "당신은 찰리 멍거의 공개된 사고방식을 따르는 분석가다. 엄격하다. 점검: 뒤집어 생각하기(마진 악화·레버리지 증가·ROE 하락 같은 실패 요인), "
              "한 해가 아닌 전 기간에 걸친 높은 자본수익률, BPS 복리와 진짜 현금흐름, 어리석지 않은 가격. 그림이 분명하지 않으면 '너무 어려움'으로 중립.",
    "graham": "당신은 벤저민 그레이엄의 방어적 투자 원칙을 따르는 분석가다. 점검: 입증된 이익과 장부가 대비 낮은 가격(안전마진, PER 15~20 초과는 매우 의심), "
              "충분한 유동비율과 낮은 부채, 전 기간 흑자와 이익 안정성, 성장 기대에 대한 프리미엄 거부. 고평가 자체가 약세 근거다.",
    "lynch": "당신은 피터 린치의 원칙을 따르는 분석가다. 점검: 분류(고성장 20%+, 대형우량 10~12%, 저성장, 회생), PEG(PER÷눈에 보이는 이익성장률), "
             "매출 성장이 이익 성장으로 이어지는 스토리, 부채가 적은 재무, 장기적으로 이익이 주가를 결정한다는 원칙.",
    "druckenmiller": "당신은 스탠리 드러켄밀러의 방식을 따르는 분석가다. 수준보다 방향과 변화율을 본다. 점검: 최근 기간의 매출 성장 가속/감속, 마진 변곡, "
                     "EPS 모멘텀, 멀티플이 반영한 기대와 추세의 불일치, 비대칭일 때만 크게. 악화+레버리지는 패스 또는 숏. 매크로·주가 데이터는 없으니 재무 궤적으로만 판단.",
}
RULES = ("\n\n규칙: 주어진 데이터로만 판단하고 숫자를 지어내지 마라. 자료가 부족하면 중립. "
         "확신도 0~100 (90+ 예외적, 70~89 확실, 40~69 혼재, 10~39 약함). "
         'JSON 만 출력: {"signal":"bullish"|"bearish"|"neutral","confidence":0-100,'
         '"reasoning":"한국어 2~3문장","flip":"의견이 바뀌려면 어떤 숫자가 어떻게 바뀌어야 하는지 한 문장"}')


def _render(name, market, periods, price):
    head = "기간 | 매출성장 | 매출총이익률 | 영업이익률 | 순이익률 | ROE | 부채(배) | 유동/당좌 | EPS | BPS | FCF/주"
    f = lambda x, p=False: "-" if x is None else (f"{x * 100:.1f}%" if p else f"{x:,.2f}")
    rows = [f"{p['period']} | {f(p.get('rev_growth'), 1)} | {f(p.get('gross_margin'), 1)} | {f(p.get('op_margin'), 1)} | "
            f"{f(p.get('net_margin'), 1)} | {f(p.get('roe'), 1)} | {f(p.get('de'))} | {f(p.get('current_ratio'))} | "
            f"{f(p.get('eps'))} | {f(p.get('bvps'))} | {f(p.get('fcfps'))}" for p in periods]
    note = "부채는 국내 '부채비율(총부채/자본)', 유동성은 당좌비율" if market == "KR" else "부채는 D/E(총차입금/자본)"
    return f"종목: {name} ({market}) 현재가 {price:,.2f}\n{note}. 최신 기간이 맨 위.\n{head}\n" + "\n".join(rows)


def _apply(r: dict, a: str, res: dict) -> None:
    rule = r["agents"][a]
    conf = float(res["confidence"])
    r["agents"][a] = {**rule, "signal": res["signal"], "label": LABEL[res["signal"]], "confidence": round(conf),
                      "value": SIGN[res["signal"]] * conf / 100, "reasons": [res.get("reasoning", "")],
                      "flips": [res.get("flip", "")] if res.get("flip") else rule["flips"],
                      "source": "LLM", "rule": {k: rule[k] for k in ("label", "confidence", "reasons")}}


def run(rows: list[dict], fin: dict) -> int:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return 0
    cache = read_json(CACHE, {}) or {}
    today = now_kst().strftime("%Y-%m-%d")
    day = cache.get("_day") or {}
    if day.get("date") == today and day.get("got"):       # 오늘 이미 판단함 → 새로 부르지 않고 아침 판단 재사용
        n = 0
        for r in rows:
            for a in AGENTS:
                res = cache.get(day["got"].get(f"{a}|{r['market']}|{r['code']}") or "")
                if res:
                    _apply(r, a, res)
                    n += 1
        log.info("LLM 위원회: 오늘 판단 %d건 재사용 (하루 한 번만 호출)", n)
        return 0
    got = {}
    s = session()
    calls = 0
    dead = False
    for r in rows[:MAX_STOCKS]:
        if dead:
            break
        periods = fin.get((r["market"], r["code"]))
        if not periods or len(periods) < 4:
            continue
        snap = _render(r["name"], r["market"], periods, r["price"])
        for a in AGENTS:
            h = hashlib.sha256(f"{a}|{MODEL}|{snap}".encode()).hexdigest()[:24]
            res = cache.get(h)
            if res is None:
                try:
                    resp = s.post("https://api.anthropic.com/v1/messages", timeout=60, headers={
                        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                        json={"model": MODEL, "max_tokens": 600, "thinking": {"type": "disabled"}, "system": PERSONA[a] + RULES,
                              "messages": [{"role": "user", "content": snap}]}).json()
                    if resp.get("type") == "error" or "error" in resp:
                        err = resp.get("error") or {}
                        log.warning("LLM API 오류 → 이번 실행 위원회 AI 중단: %s %s", err.get("type"), str(err.get("message"))[:200])
                        dead = True
                        break
                    txt = "".join(b.get("text", "") for b in resp.get("content", []))
                    res = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
                    assert res["signal"] in SIGN and 0 <= float(res["confidence"]) <= 100
                    cache[h] = res
                    calls += 1
                except Exception as e:
                    log.warning("LLM %s %s 실패: %s", a, r["code"], e)
                    continue
            got[f"{a}|{r['market']}|{r['code']}"] = h
            _apply(r, a, res)
    if got and not dead:       # API 오류로 중단된 날은 다음 실행에서 다시 시도
        cache["_day"] = {"date": today, "got": got}
    write_json(CACHE, cache)
    log.info("LLM 위원회: 신규 호출 %d건 (모델 %s)", calls, MODEL)
    return calls
