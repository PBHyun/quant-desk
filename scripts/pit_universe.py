"""시점별(point-in-time) 지수 구성종목 — 백테스트 생존자 편향 제거용.

문제: 지금 코스피200·코스닥150 구성종목 341개를 2021년까지 거꾸로 적용하면, 그 사이 지수에서 빠진(대개 부진한) 종목은 빠지고
     올라서 새로 들어온 종목만 남아 성과가 부풀려진다.
해결: 매월 첫 거래일의 실제 구성종목을 KRX에서 받아 state/pit_members.json 에 쌓고,
     신호검증은 '그날 지수에 있던 종목'의 신호만 센다. 빠졌던 종목의 일봉도 함께 받는다.

원천: KRX 정보데이터시스템(pykrx get_index_portfolio_deposit_file). 2026-12-25 회원제 개편 뒤 비로그인 조회가 되면 자동으로 채워진다.
      실패하면 아무것도 만들지 않는다(추정·대체 명단을 만들지 않음).
"""
from __future__ import annotations

import os
import time

import pandas as pd

import config as C
from util import log, read_json, write_json

PATH = os.path.join(C.STATE_DIR, "pit_members.json")
INDEX = {"KOSPI200": "1028", "KOSDAQ150": "2203"}
START = "2021-01-01"
MAX_NEW = 80          # 실행당 지수별 최대 개월 수 (2021~ 약 72개월 → 한 번에 채움, 0.3초 간격)


def _month_starts(start: str, end: pd.Timestamp) -> list[pd.Timestamp]:
    return list(pd.bdate_range(start, end, freq="BMS"))


def collect(today: pd.Timestamp | None = None) -> dict:
    """매월 첫 영업일 구성종목을 증분 수집. 반환: {"KOSPI200": {"YYYY-MM-DD": [codes]}, ...}"""
    st = read_json(PATH, {}) or {}
    try:
        from pykrx import stock
    except Exception as e:  # noqa: BLE001
        log.warning("시점별 구성종목: pykrx 불가 %s", e)
        return st
    today = today or pd.Timestamp.today().normalize()
    got = 0
    for name, tk in INDEX.items():
        have = st.setdefault(name, {})
        for d in _month_starts(START, today):
            key = d.strftime("%Y-%m-%d")
            if key in have or got >= MAX_NEW * len(INDEX):
                continue
            try:
                codes = stock.get_index_portfolio_deposit_file(tk, d.strftime("%Y%m%d"), alternative=True)
            except Exception as e:  # noqa: BLE001
                log.warning("시점별 구성종목 %s %s 실패: %s → 다음 실행에서 재시도", name, key, e)
                write_json(PATH, st)
                return st
            if not codes:      # 휴장·조회 불가 → 비워 두고 다음에 재시도
                continue
            have[key] = sorted(str(c).zfill(6) for c in codes)
            got += 1
            time.sleep(0.3)
    write_json(PATH, st)
    log.info("시점별 구성종목: 이번 실행 %d개월 추가, 보유 %s", got, {k: len(v) for k, v in st.items()})
    return st


def membership(st: dict) -> dict[str, list[tuple[pd.Timestamp, set]]]:
    """지수별 (월초 날짜, 구성종목 집합) 오름차순."""
    return {n: sorted((pd.Timestamp(k), set(v)) for k, v in (st.get(n) or {}).items()) for n in INDEX}


def member_on(mem: dict, code: str, d: pd.Timestamp) -> bool | None:
    """그 날짜에 어느 한 지수에라도 들어 있었나. 기록이 그 날짜를 덮지 못하면 None(판단 불가)."""
    known = False
    for rows in mem.values():
        prev = [s for (t, s) in rows if t <= d]
        if prev:
            known = True
            if code in prev[-1]:
                return True
    return False if known else None


def coverage(st: dict) -> dict:
    """수집 범위: 지수별 개월 수·첫 달·마지막 달, 그동안 한 번이라도 편입된 종목 수."""
    out = {}
    for n, v in (st or {}).items():
        ks = sorted(v)
        out[n] = {"months": len(ks), "first": ks[0] if ks else None, "last": ks[-1] if ks else None,
                  "ever": len(set().union(*map(set, v.values()))) if v else 0}
    return out


def all_codes(st: dict) -> set:
    return set().union(*[set(c) for v in (st or {}).values() for c in v.values()]) if st else set()


def complete(st: dict, start: str = START) -> bool:
    """백테스트 시작월부터 지난달까지 두 지수 모두 빠짐없이 있나."""
    need = {d.strftime("%Y-%m-%d") for d in _month_starts(start, pd.Timestamp.today() - pd.offsets.MonthBegin(1))}
    return all(need <= set((st or {}).get(n, {})) for n in INDEX)


def ohlcv_krx(code: str, start: str = "2020-06-01") -> pd.DataFrame | None:
    """편출·상장폐지 종목 일봉 (네이버에서 못 받을 때 KRX로 보충)."""
    try:
        from pykrx import stock
        df = stock.get_market_ohlcv_by_date(start.replace("-", ""), pd.Timestamp.today().strftime("%Y%m%d"), code)
    except Exception:  # noqa: BLE001
        return None
    if df is None or df.empty:
        return None
    df = df.rename(columns={"시가": "open", "고가": "high", "저가": "low", "종가": "close", "거래량": "volume"})
    df = df[["open", "high", "low", "close", "volume"]].astype(float)
    df = df[df["close"] > 0]
    df.index = pd.to_datetime(df.index)
    return df if len(df) > 60 else None
