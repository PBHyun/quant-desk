"""일본 시장 요약 (오늘의 브리프용): 닛케이·TOPIX, 업종 17개, 시가총액 상위 10종목.
출처는 Yahoo Finance. 업종은 도쿄 상장 'NEXT FUNDS TOPIX-17' ETF(1617~1633) 종가를 씀 — 거래가 적은 ETF 는 마지막 체결일이
시장 기준일보다 오래됐을 수 있어 그런 업종은 순위에서 빼고 개수를 표시한다."""
import os

import pandas as pd

import config as C
from util import log, now_kst, num, read_json, safe, write_json

INDEX = [("^N225", "닛케이225"), ("1306.T", "TOPIX(ETF)")]
SECTORS = {"1617.T": "식품", "1618.T": "에너지자원", "1619.T": "건설·자재", "1620.T": "소재·화학", "1621.T": "의약품",
           "1622.T": "자동차·운송기기", "1623.T": "철강·비철", "1624.T": "기계", "1625.T": "전기·정밀", "1626.T": "정보통신·서비스",
           "1627.T": "전력·가스", "1628.T": "운수·물류", "1629.T": "상사·도매", "1630.T": "소매", "1631.T": "은행",
           "1632.T": "금융(은행 제외)", "1633.T": "부동산"}
# 시총 상위 10은 매번 아래 후보에서 '상장주식수 × 종가'로 다시 뽑음 (순위가 바뀌어도 따라감)
LARGE = {"7203.T": "도요타자동차", "8306.T": "미쓰비시UFJ금융", "6758.T": "소니그룹", "6501.T": "히타치제작소", "7974.T": "닌텐도",
         "9983.T": "패스트리테일링(유니클로)", "9984.T": "소프트뱅크그룹", "8035.T": "도쿄일렉트론", "8316.T": "미쓰이스미토모금융",
         "6861.T": "키엔스", "6098.T": "리크루트홀딩스", "9432.T": "NTT", "8058.T": "미쓰비시상사", "8001.T": "이토추상사",
         "8411.T": "미즈호금융", "4519.T": "주가이제약", "9433.T": "KDDI", "8766.T": "도쿄해상", "7011.T": "미쓰비시중공업",
         "6857.T": "어드반테스트", "8031.T": "미쓰이물산", "4568.T": "다이이치산쿄", "2914.T": "일본담배산업(JT)", "9434.T": "소프트뱅크",
         "6503.T": "미쓰비시전기", "4063.T": "신에쓰화학", "7741.T": "호야", "285A.T": "키옥시아", "6146.T": "디스코",
         "7267.T": "혼다", "4502.T": "다케다제약", "5803.T": "후지쿠라", "6981.T": "무라타제작소", "6701.T": "NEC", "6702.T": "후지쯔",
         "6954.T": "화낙", "6367.T": "다이킨", "8053.T": "스미토모상사", "8002.T": "마루베니", "6762.T": "TDK"}
SHARES = os.path.join(C.STATE_DIR, "jp_shares.json")
SHARES_DAYS = 14


def _closes(tickers: list[str]) -> dict[str, pd.Series]:
    import yfinance as yf
    df = yf.download(tickers, period="6mo", interval="1d", auto_adjust=False, group_by="ticker", threads=True, progress=False)
    out = {}
    for t in tickers:
        try:
            s = df[t]["Close"].dropna()
        except KeyError:
            continue
        if len(s) >= 25:
            s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
            out[t] = s.astype(float)
    return out


def _shares() -> dict:
    """상장주식수: 2주마다 갱신해 state/jp_shares.json 에 보관. 못 받은 종목은 이전 값을 그대로 씀."""
    st = read_json(SHARES, {}) or {}
    sh = dict(st.get("shares") or {})
    fresh = st.get("date") and (now_kst().date() - pd.Timestamp(st["date"]).date()).days < SHARES_DAYS
    need = [t for t in LARGE if not (fresh and sh.get(t))]
    if not need:
        return sh
    import yfinance as yf
    got = 0
    for t in need:
        v = num(safe(lambda t=t: yf.Ticker(t).fast_info["shares"], None, f"일본 상장주식수 {t}"))
        if v == v and v > 0:
            sh[t] = int(v)
            got += 1
    if got >= len(need) * 0.7:
        write_json(SHARES, {"date": now_kst().strftime("%Y-%m-%d"), "shares": sh})
    return sh


def _chg(s: pd.Series, n: int):
    return float(s.iloc[-1] / s.iloc[-1 - n] - 1) if len(s) > n else None


def collect() -> dict:
    px = _closes([t for t, _ in INDEX] + list(SECTORS) + list(LARGE))
    if "^N225" not in px and "1306.T" not in px:
        log.warning("일본 시세 수집 실패: 지수 없음")
        return {}
    import yf_gap
    px = safe(lambda: yf_gap.fill_series(px, "JP", "일본"), px, "일본 일봉 누락 보정") or px
    # 기준일 = 대형주 다수가 가진 마지막 거래일
    last = pd.Series([px[t].index[-1] for t in LARGE if t in px])
    day = last.mode().iloc[-1] if len(last) else px.get("^N225", px.get("1306.T")).index[-1]
    row = lambda t, nm: {"code": t.replace(".T", ""), "name": nm, "last": float(px[t].iloc[-1]), "r1": _chg(px[t], 1),
                         "r5": _chg(px[t], 5), "r20": _chg(px[t], 20), "day": px[t].index[-1].strftime("%Y-%m-%d")}
    idx = [row(t, nm) for t, nm in INDEX if t in px]
    bench = _chg(px["1306.T"], 5) if "1306.T" in px else _chg(px["^N225"], 5)
    secs, stale = [], 0
    for t, nm in SECTORS.items():
        if t not in px or px[t].index[-1] < day:
            stale += 1
            continue
        r = row(t, nm)
        r["ex5"] = r["r5"] - bench if bench is not None and r["r5"] is not None else None
        secs.append(r)
    secs.sort(key=lambda r: -(r["ex5"] if r["ex5"] is not None else -9))
    sh = _shares()
    big = []
    for t, nm in LARGE.items():
        if t in px and sh.get(t):
            r = row(t, nm)
            r["mcap"] = r["last"] * sh[t]
            big.append(r)
    big.sort(key=lambda r: -r["mcap"])
    log.info("일본 요약: 지수 %d · 업종 %d (제외 %d) · 대형주 %d · 기준 %s", len(idx), len(secs), stale, len(big), day.date())
    return {"day": day.strftime("%Y-%m-%d"), "index": idx, "bench5": bench, "sectors": secs, "stale": stale, "top": big[:10],
            "src": "Yahoo Finance"}
