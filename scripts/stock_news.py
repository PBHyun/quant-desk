"""관심 종목 뉴스 요약 + 체크리스트 (2026-12-21, daily_stock_analysis 방식을 규칙 기반으로).

대상(관심 종목): ① config/watchlist.txt 에 직접 적은 종목 ② 섹터 탭 '오늘의 주도주 후보' ③ 추세·가치 '매수' 신호 상위.
  국내 최대 STOCK_NEWS['kr_max'], 미국 최대 STOCK_NEWS['us_max'] 종목 (직접 적은 종목 우선).
출처 (무료·키 없이 또는 이미 있는 키로):
  국내 = DART 공시 목록(list.json, 공식) + 구글 뉴스 RSS(한국어)
  미국 = SEC EDGAR 제출 목록(data.sec.gov submissions, 공식) + 구글 뉴스 RSS(한글명이 있으면 한국어, 없으면 영어)
요약: LLM 없이 규칙으로 — 기사·공시 수, 제목 키워드로 호재/악재 표시(문맥 판단 아님), 눈에 띄는 공시 종류.
체크리스트: 추세·52주 고점·거래대금·수급(국내)·실적 발표일·악재성 공시/기사 — 이미 계산한 숫자 + 공시로 판정. 매수·매도 권유 아님.
소스 하나가 실패해도 나머지로 계속하고, 실패 내용은 errors 에 남긴다."""
import os
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import pandas as pd

import config as C
from util import log, now_kst, read_json, session, write_json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCH = os.path.join(ROOT, "config", "watchlist.txt")
STATE = os.path.join(C.STATE_DIR, "stock_news.json")
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"

# 제목 키워드 → 호재/악재 (단순 포함 여부. 문맥·부정문은 판단하지 않음)
POS = ["수주", "공급계약", "계약 체결", "흑자전환", "최대 실적", "사상 최대", "어닝 서프라이즈", "호실적", "목표가 상향", "상향",
       "신고가", "자사주 매입", "자사주 소각", "배당 확대", "승인", "허가", "특허", "기술이전", "수출", "급등", "상한가", "증설", "인수",
       "beat", "beats", "raises guidance", "upgrade", "upgraded", "record", "approval", "approved", "buyback", "contract", "surge", "soar"]
NEG = ["적자", "적자전환", "어닝 쇼크", "실적 부진", "목표가 하향", "하향", "유상증자", "전환사채", "감자", "소송", "횡령", "배임",
       "거래정지", "관리종목", "상장폐지", "불성실", "리콜", "급락", "하한가", "압수수색", "제재", "과징금", "블록딜", "오버행",
       "miss", "misses", "cuts guidance", "downgrade", "downgraded", "lawsuit", "probe", "investigation", "recall", "plunge", "tumble",
       "offering", "delisting", "fraud"]
# DART 공시명 → 종류 (앞쪽이 우선)
DART_NEG = ["유상증자", "전환사채", "신주인수권부사채", "교환사채", "감자", "최대주주변경", "소송", "횡령", "배임", "거래정지",
            "관리종목", "불성실공시", "영업정지", "회생", "부도", "감사의견", "상장폐지", "주식등의대량보유상황보고서"]
DART_POS = ["단일판매", "공급계약", "자기주식취득", "자기주식 취득", "자기주식소각", "주식소각", "무상증자", "현금ㆍ현물배당",
            "현금·현물배당", "특허권", "기술이전", "투자판단관련주요경영사항"]
DART_INFO = ["영업(잠정)실적", "잠정실적", "매출액또는손익구조", "분기보고서", "반기보고서", "사업보고서", "기업설명회"]
DART_TONE_FIX = {"주식등의대량보유상황보고서": "중립"}     # 5% 보고는 매수·매도 모두 있어 중립
# SEC 8-K 항목
SEC_ITEM = {"1.01": ("중요 계약 체결", "호재"), "1.02": ("중요 계약 해지", "악재"), "1.03": ("파산·회생", "악재"),
            "2.01": ("자산 인수·매각 완료", "중립"), "2.02": ("실적 발표", "중립"), "2.03": ("채무 발생", "중립"),
            "2.05": ("구조조정 비용", "악재"), "2.06": ("자산 손상", "악재"), "3.01": ("상장 유지 요건 미달 통보", "악재"),
            "3.02": ("미등록 주식 발행", "악재"), "4.01": ("감사인 변경", "악재"), "4.02": ("과거 재무제표 신뢰 불가", "악재"),
            "5.02": ("임원·이사 변동", "중립"), "5.07": ("주총 결과", "중립"), "7.01": ("공정공시(Reg FD)", "중립"),
            "8.01": ("기타 중요 사항", "중립")}
SEC_FORM = {"10-K": "연간보고서(10-K)", "10-Q": "분기보고서(10-Q)", "S-1": "증권신고서(S-1)", "S-3": "증권 발행 등록(S-3)",
            "424B5": "증권 발행 설명서(424B5)", "SC 13D": "5% 이상 보유 보고(13D)", "SC 13G": "5% 이상 보유 보고(13G)",
            "4": "내부자 거래(Form 4)", "DEF 14A": "주총 위임장(DEF 14A)"}
SEC_NEG_FORM = {"S-1", "S-3", "424B5", "424B3", "424B4"}


def read_watch() -> list[dict]:
    """config/watchlist.txt → [{market, code_or_name, memo}]  ('US:티커' 또는 영문 대문자 티커는 미국)"""
    out = []
    if not os.path.exists(WATCH):
        return out
    for line in open(WATCH, encoding="utf-8"):
        s, _, memo = line.partition("#")
        s = s.strip()
        if not s:
            continue
        if s.upper().startswith("US:"):
            out.append({"market": "US", "q": s[3:].strip().upper(), "memo": memo.strip()})
        elif s.upper().startswith("KR:"):
            out.append({"market": "KR", "q": s[3:].strip(), "memo": memo.strip()})
        elif re.fullmatch(r"[0-9][0-9A-Z]{5}", s):
            out.append({"market": "KR", "q": s, "memo": memo.strip()})
        elif re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", s):
            out.append({"market": "US", "q": s, "memo": memo.strip()})
        else:                                   # 한글 종목명
            out.append({"market": "KR", "q": s, "memo": memo.strip()})
    return out


def pick(stocks: dict, cands: dict, strat: dict) -> tuple[list[dict], list[str]]:
    """관심 종목 고르기. stocks = sectors.json 의 stocks({'KR:005930': {...}}), cands = {mk: [주도주 후보]},
    strat = strategies 결과({'trend': [...], 'value': [...]}). → ([{market, code, name, why:[...]}], 못 찾은 직접 입력)"""
    R = C.STOCK_NEWS
    by_name = {(v.get("mk"), v.get("name")): k.split(":", 1)[1] for k, v in stocks.items()}
    chosen, miss = {}, []

    def add(mk, code, why):
        st = stocks.get(f"{mk}:{code}")
        if not st:
            return False
        x = chosen.setdefault((mk, code), {"market": mk, "code": code, "name": st.get("name") or code,
                                           "name_en": st.get("name_en"), "why": []})
        if why not in x["why"]:
            x["why"].append(why)
        return True
    for w in read_watch():
        mk, q = w["market"], w["q"]
        code = q if f"{mk}:{q}" in stocks else by_name.get((mk, q))
        if not code or not add(mk, code, "직접 등록" + (f"({w['memo']})" if w["memo"] else "")):
            miss.append(q)
    for mk in ("KR", "US"):
        for c in [c for c in (cands.get(mk) or []) if c.get("full")][: R["from_cands"]]:
            add(mk, c["code"], "주도주 후보")
        rows = [r for k in ("trend", "value") for r in (strat.get(k) or []) if r.get("market") == mk and r.get("signal") == "매수"]
        rows.sort(key=lambda r: -(r.get("buy") or 0))
        n = 0
        for r in rows:
            if n >= R["from_signals"]:
                break
            if add(mk, r["code"], "매수 신호(" + ("추세" if r in (strat.get("trend") or []) else "가치") + ")"):
                n += 1
    out = []
    for mk, mx in (("KR", R["kr_max"]), ("US", R["us_max"])):
        xs = [x for x in chosen.values() if x["market"] == mk]
        xs.sort(key=lambda x: (not any(w.startswith("직접") for w in x["why"]), -len(x["why"])))
        out += xs[:mx]
    return out, miss


# ------------------------------------------------------------------ 수집
def _rss(q: str, lang: str = "ko", days: int = 2) -> list[dict]:
    hl, gl, ceid = ("ko", "KR", "KR:ko") if lang == "ko" else ("en-US", "US", "US:en")
    url = f"https://news.google.com/rss/search?q={quote(q + f' when:{days}d')}&hl={hl}&gl={gl}&ceid={ceid}"
    r = session().get(url, timeout=20)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):
        title = it.findtext("title") or ""
        src = it.findtext("source") or ""
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        try:
            t = parsedate_to_datetime(it.findtext("pubDate")).astimezone(now_kst().tzinfo)
        except Exception:  # noqa: BLE001
            t = None
        out.append({"title": title.strip(), "link": it.findtext("link"), "source": src,
                    "time": t.strftime("%m/%d %H:%M") if t else "", "_t": t.isoformat() if t else ""})
    return out


def _dart_list(corp: str, days: int) -> list[dict]:
    import data_dart
    key = os.environ.get("DART_API_KEY")
    if not key:
        raise RuntimeError("DART_API_KEY 없음")
    if data_dart.dart_down():
        raise RuntimeError("DART 연결 차단 중")
    end = now_kst()
    r = data_dart.session().get(f"{data_dart.API}/list.json", timeout=20, params={
        "crtfc_key": key, "corp_code": corp, "bgn_de": (end - timedelta(days=days)).strftime("%Y%m%d"),
        "end_de": end.strftime("%Y%m%d"), "page_count": 30})
    j = r.json()
    if j.get("status") == "013":          # 조회된 데이터 없음
        return []
    if j.get("status") != "000":
        raise RuntimeError(f"DART {j.get('status')} {j.get('message', '')[:40]}")
    out = []
    for x in j.get("list", []):
        nm = re.sub(r"\s+", "", x.get("report_nm", ""))
        out.append({"title": x.get("report_nm", "").strip(), "date": f"{x['rcept_dt'][:4]}-{x['rcept_dt'][4:6]}-{x['rcept_dt'][6:]}",
                    "link": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={x['rcept_no']}", "tone": dart_tone(nm),
                    "by": x.get("flr_nm", "")})
    return out


def dart_tone(nm: str) -> str:
    nm = re.sub(r"\s+", "", nm)
    for k, v in DART_TONE_FIX.items():
        if k in nm:
            return v
    if any(k in nm for k in DART_NEG):
        return "악재"
    if any(k in nm for k in DART_POS):
        return "호재"
    return "중립"


def _sec_cik(tickers: list[str]) -> dict:
    """티커 → CIK(10자리). state/stock_news.json 에 필요한 것만 캐시, 없는 티커가 있으면 SEC 목록을 다시 받음."""
    st = read_json(STATE, {}) or {}
    cache = st.get("cik", {})
    need = [t for t in tickers if t not in cache]
    if need:
        r = session(C.SEC_USER_AGENT).get(SEC_TICKERS, timeout=30)
        r.raise_for_status()
        m = {v["ticker"].upper().replace(".", "-"): str(v["cik_str"]).zfill(10) for v in r.json().values()}
        for t in need:
            cache[t] = m.get(t.upper()) or m.get(t.upper().replace(".", "-")) or ""
    return cache


def _sec_list(cik: str, days: int) -> list[dict]:
    r = session(C.SEC_USER_AGENT).get(f"https://data.sec.gov/submissions/CIK{cik}.json", timeout=30)
    if r.status_code != 200 or not r.text.lstrip().startswith("{"):
        raise RuntimeError(f"SEC HTTP {r.status_code}")
    rec = r.json().get("filings", {}).get("recent", {})
    cut = (now_kst() - timedelta(days=days)).strftime("%Y-%m-%d")
    out = []
    for i, form in enumerate(rec.get("form", [])):
        dt = rec["filingDate"][i]
        if dt < cut:
            break
        if form == "4":
            continue                     # 내부자 거래는 건수가 많아 따로 세기만
        acc = rec["accessionNumber"][i]
        link = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{rec['primaryDocument'][i]}"
        if form.startswith("8-K"):
            items = [x.strip() for x in (rec.get("items", [""] * (i + 1))[i] or "").split(",") if x.strip()]
            named = [SEC_ITEM.get(x, (f"항목 {x}", "중립")) for x in items if x != "9.01"]
            tone = "악재" if any(t == "악재" for _, t in named) else "호재" if any(t == "호재" for _, t in named) else "중립"
            title = "수시공시(8-K): " + (", ".join(n for n, _ in named) or "기타")
        else:
            tone = "주의" if form in SEC_NEG_FORM else "중립"      # 증권 발행 등록·설명서: 희석 가능성 (대형주는 회사채인 경우가 많음)
            title = SEC_FORM.get(form, form)
        out.append({"title": title, "date": dt, "link": link, "tone": tone, "by": ""})
    n4 = sum(1 for i, f in enumerate(rec.get("form", [])) if f == "4" and rec["filingDate"][i] >= cut)
    if n4:
        out.append({"title": f"내부자 거래 신고(Form 4) {n4}건", "date": "", "link": "", "tone": "중립", "by": ""})
    return out


def head_tone(t: str) -> str:
    tl = t.lower()
    neg = any(k in tl for k in NEG)
    pos = any(k in tl for k in POS)
    if pos and not neg:
        return "호재"
    if neg and not pos:
        return "악재"
    return "중립"


# ------------------------------------------------------------------ 요약·체크리스트
def checklist(st: dict, mk: str, earn: str | None, filings: list[dict] | None, heads: list[dict] | None, today) -> list[dict]:
    """[{label, state: ok|warn|bad|na, value}] — 규칙 기반 점검표 (투자 권유 아님)."""
    ck = []
    ma = st.get("ma")
    if ma:
        stt = "ok" if ma == "정배열" or st.get("pre") else "bad" if ma == "역배열" else "warn"
        ck.append({"label": "추세 (이평선 배열)", "state": stt, "value": "전환 직전" if (ma != "정배열" and st.get("pre")) else ma})
    else:
        ck.append({"label": "추세 (이평선 배열)", "state": "na", "value": "일봉 부족"})
    oh = st.get("off_hi")
    ck.append({"label": "52주 고점 대비", "state": "na" if oh is None else "ok" if oh >= -0.05 else "warn" if oh >= -0.2 else "bad",
               "value": "-" if oh is None else ("신고가" if oh >= -0.0005 else f"{oh * 100:+.1f}%")})
    tv = st.get("tv_chg")
    ck.append({"label": "거래대금 (5일 ÷ 20일)", "state": "na" if tv is None else "ok" if tv >= 0.3 else "warn" if tv >= -0.2 else "bad",
               "value": "-" if tv is None else f"{tv * 100:+.0f}%"})
    if mk == "KR":
        f5, i5 = st.get("f5"), st.get("i5")
        if f5 is None and i5 is None:
            ck.append({"label": "외국인+기관 5일 순매수", "state": "na", "value": "수급 자료 없음"})
        else:
            s = (f5 or 0) + (i5 or 0)
            ck.append({"label": "외국인+기관 5일 순매수", "state": "ok" if s > 0 else "bad", "value": f"{s / 1e8:+,.0f}억"})
    if earn:
        dd = (pd.Timestamp(earn).date() - today).days
        if 0 <= dd <= C.EARNINGS_BLACKOUT:
            ck.append({"label": "실적 발표 일정", "state": "warn", "value": f"D-{dd} ({earn}) — 발표 전후 변동성 주의"})
        elif dd > C.EARNINGS_BLACKOUT:
            ck.append({"label": "실적 발표 일정", "state": "ok", "value": f"{earn} (D-{dd})"})
    bad_f = [f["title"] for f in (filings or []) if f["tone"] == "악재"]
    warn_f = [f["title"] for f in (filings or []) if f["tone"] == "주의"]
    if filings is None:
        ck.append({"label": "악재성 공시", "state": "na", "value": "공시 수집 실패"})
    else:
        ck.append({"label": "악재성 공시 (최근 %d일)" % C.STOCK_NEWS["filing_days"], "state": "bad" if bad_f else "warn" if warn_f else "ok",
                   "value": ", ".join(dict.fromkeys(bad_f or warn_f))[:80] if (bad_f or warn_f) else "없음"})
    if heads is None:
        ck.append({"label": "기사 제목 분위기", "state": "na", "value": "뉴스 수집 실패"})
    else:
        bad_h = [h for h in heads if h["tone"] == "악재"]
        n_pos = sum(h["tone"] == "호재" for h in heads)
        ck.append({"label": "기사 제목 분위기", "state": "na" if not heads else "bad" if len(bad_h) > n_pos else "ok" if n_pos > len(bad_h) else "warn",
                   "value": f"호재 {n_pos} · 악재 {len(bad_h)} · 전체 {len(heads)}건" if heads else "기사 없음"})
    return ck


def summarize(x: dict) -> str:
    heads, fil = x.get("heads") or [], x.get("filings") or []
    parts = []
    if heads:
        n_p = sum(h["tone"] == "호재" for h in heads)
        n_n = sum(h["tone"] == "악재" for h in heads)
        sp = f" (평소의 {x['spike_x']:.1f}배)" if x.get("spike_x") and x["spike_x"] >= 2 else ""
        parts.append(f"최근 {C.STOCK_NEWS['news_days']}일 기사 {len(heads)}건{sp}, 제목 기준 호재 {n_p}·악재 {n_n}")
    else:
        parts.append("최근 기사 없음" if x.get("news_ok", True) else "뉴스 수집 실패" if x.get("live", True) else "데모 실행이라 뉴스·공시 수집 안 함")
    if fil:
        kinds = list(dict.fromkeys(f["title"] for f in fil if f["tone"] != "중립"))[:3] or list(dict.fromkeys(f["title"] for f in fil))[:2]
        parts.append(f"공시 {len(fil)}건 — " + ", ".join(k[:30] for k in kinds))
    ok = sum(c["state"] == "ok" for c in x.get("checklist", []))
    tot = sum(c["state"] != "na" for c in x.get("checklist", []))
    parts.append(f"체크 {ok}/{tot} 통과")
    return " · ".join(parts)


def build(watch: list[dict], stocks: dict, earnings: dict, mode: str | None, miss: list | None = None) -> dict:
    """watch: pick() 결과 → stock_news.json 내용. LIVE 가 아니면 수집 없이 체크리스트만."""
    R = C.STOCK_NEWS
    today = now_kst().date()
    live = mode == "LIVE"
    errs = []
    cmap, ciks = {}, {}
    if live:
        if any(w["market"] == "KR" for w in watch) and os.environ.get("DART_API_KEY"):
            try:
                import data_dart
                cmap = data_dart.corp_map()
            except Exception as e:  # noqa: BLE001
                errs.append(f"DART 고유번호: {str(e)[:60]}")
        us = [w["code"] for w in watch if w["market"] == "US"]
        if us:
            try:
                ciks = _sec_cik(us)
            except Exception as e:  # noqa: BLE001
                errs.append(f"SEC 티커 목록: {str(e)[:60]}")

    def job(w):
        mk, code = w["market"], w["code"]
        x = {**w, "heads": [], "filings": [], "news_ok": True, "filing_ok": True, "err": [], "live": live}
        if not live:
            x["news_ok"] = x["filing_ok"] = False
            return x
        # 뉴스
        try:
            if mk == "KR":
                q, lang = f'"{w["name"]}"', "ko"
            elif w.get("name_en") and w["name"] != w.get("name_en"):      # 한글명이 있는 미국 종목
                q, lang = f'"{w["name"]}"', "ko"
            else:
                q, lang = f'"{w.get("name_en") or w["name"]}" {code} stock', "en"
            hs = _rss(q, lang, R["news_days"])
            seen = set()
            for h in hs:
                k = re.sub(r"\W+", "", h["title"])[:40]
                if k in seen:
                    continue
                seen.add(k)
                h["tone"] = head_tone(h["title"])
                x["heads"].append(h)
            x["heads"].sort(key=lambda h: h.get("_t", ""), reverse=True)
            x["heads"] = x["heads"][: R["max_heads"]]
        except Exception as e:  # noqa: BLE001
            x["news_ok"] = False
            x["err"].append(f"뉴스: {str(e)[:60]}")
        # 공시
        try:
            if mk == "KR":
                corp = cmap.get(code)
                if not corp:
                    raise RuntimeError("DART 고유번호 없음" if cmap else "DART 사용 불가")
                x["filings"] = _dart_list(corp, R["filing_days"])
            else:
                cik = ciks.get(code)
                if not cik:
                    raise RuntimeError("SEC CIK 없음(ETF·해외 상장 등)")
                x["filings"] = _sec_list(cik, R["filing_days"])
        except Exception as e:  # noqa: BLE001
            x["filing_ok"] = False
            x["err"].append(f"공시: {str(e)[:60]}")
        return x

    with ThreadPoolExecutor(4) as ex:
        items = list(ex.map(job, watch))
    # 기사 수 기록 → 평소 대비 급증
    stt = read_json(STATE, {}) or {}
    days = stt.get("days", {})
    dkey = today.strftime("%Y-%m-%d")
    if live:
        days[dkey] = {f"{x['market']}:{x['code']}": len(x["heads"]) for x in items if x["news_ok"]}
    days = dict(sorted(days.items())[-30:])
    prev = [d for d in sorted(days) if d < dkey][-10:]
    for x in items:
        k = f"{x['market']}:{x['code']}"
        hist = [days[d][k] for d in prev if k in days[d]]
        avg = sum(hist) / len(hist) if hist else None
        x["avg"] = round(avg, 1) if avg is not None else None
        x["spike_x"] = round(len(x["heads"]) / max(avg, 1), 1) if avg is not None and x["heads"] else None
        st = stocks.get(k) or {}
        x["checklist"] = checklist(st, x["market"], earnings.get((x["market"], x["code"])),
                                   x["filings"] if x["filing_ok"] else None, x["heads"] if x["news_ok"] else None, today)
        x["summary"] = summarize(x)
        for h in x["heads"]:
            h.pop("_t", None)
        if x["err"]:
            errs.append(f"{x['name']} " + " / ".join(x["err"]))
        x.pop("err")
        x.pop("live", None)
    if live:
        write_json(STATE, {"days": days, "cik": {**(stt.get("cik") or {}), **ciks}})
    n_ok = sum(x["news_ok"] for x in items)
    log.info("관심 종목 뉴스: %d종목 · 뉴스 성공 %d · 공시 성공 %d · 오류 %d", len(items), n_ok, sum(x["filing_ok"] for x in items), len(errs))
    return {"asof": now_kst().strftime("%Y-%m-%d %H:%M"), "live": live, "items": items, "errors": errs[:30],
            "watch_miss": miss or [], "rules": {k: R[k] for k in ("news_days", "filing_days", "kr_max", "us_max")},
            "llm": False}
