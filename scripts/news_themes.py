"""뉴스로 본 관심 섹터 (2026-12-21).

구글 뉴스(최근 1일)를 테마별로 모아 오늘 어떤 테마가 기사로 많이 언급되는지, 어떤 종목이 같이 언급되는지 보여주고,
기존 테마에 없는 '○○ 관련주·수혜주' 표현을 새 테마 키워드로 뽑는다.
  출처 ① Macro Insight 상위 뉴스(market.json) ② '특징주·관련주·수혜주·급등' 검색 ③ 테마별 키워드 검색
  키워드: config/news_keywords.txt (테마별 직접 지정) + 테마 이름 조각 + 테마 종목명(3글자 이상)
기사 수 기록(state/news_themes.json, 60일)으로 7일 평균 대비 급증을 판정(화면 표시).
규칙 기반 문자열 매칭이라 문맥 판단(호재·악재)은 하지 않음."""
import os
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import config as C
from util import log, now_kst, read_json, session, write_json

STATE = os.path.join(C.STATE_DIR, "news_themes.json")
KW_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "news_keywords.txt")
MI_URL = "https://pbhyun.github.io/Macro-insight/data/market.json"
GENERAL = ["특징주", "관련주 강세", "수혜주", "테마주 급등", "상한가", "코스닥 급등"]
SPIKE_MIN, SPIKE_X = 5, 3.0
NOISE = {"분석", "앞두고", "신규", "오늘의", "주요", "대표", "국내외", "최근", "이번주", "다음주", "올해", "내년", "주간", "증권", "투자자"}          # 기사 5건 이상 + 7일 평균의 3배 이상 = 급증
STOP = {"관련", "테마", "수혜", "국내", "글로벌", "한국", "미국", "중국", "증시", "코스피", "코스닥", "외국인", "기관", "개인",
        "오늘", "이번", "주식", "종목", "투자", "시장", "급등", "강세", "약세", "상승", "하락", "특징", "기대", "소식"}


# 테마가 아닌데 '○○ 관련주' 앞에 붙는 말 (12/22)
NOT_THEME = {"상한가", "하한가", "다음", "이전", "지난", "새로운", "각종", "일부", "기존", "숨은", "진짜", "핵심", "유망", "추천", "인기", "최대", "직접",
             "신고가", "급락", "폭등", "폭락", "관심", "주목", "이들", "해당", "모든", "여러", "정책", "실적", "공시", "뉴스", "속보", "특징주"}


def clean_kw(k: str) -> str | None:
    """앞뒤 가운뎃점을 떼고, 테마로 볼 수 없는 말(일반 단어·'8개' 같은 숫자 표현)이면 None."""
    k = k.strip("·")
    if len(k) < 2 or k in STOP or k in NOISE or k in NOT_THEME:
        return None
    if re.fullmatch(r"[\d·]+(개|종목|선|가지|곳|위|일|월|년|주|배|조|억|만|원|차|대|건|분기|거래일|여개)?", k):
        return None
    return k


def read_keywords() -> dict:
    out, cur = {}, None
    if not os.path.exists(KW_FILE):
        return out
    for line in open(KW_FILE, encoding="utf-8"):
        s = line.split("#")[0].strip() if not line.strip().startswith("##") else line.strip()
        if s.startswith("##"):
            cur = s[2:].strip()
            out.setdefault(cur, [])
        elif s and cur:
            out[cur] += [k.strip() for k in s.split(",") if k.strip()]
    return out


def _rss(q: str, win: str = "when:1d") -> list[dict]:
    url = f"https://news.google.com/rss/search?q={quote(q + ' ' + win)}&hl=ko&gl=KR&ceid=KR:ko"
    r = session().get(url, timeout=20)
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):
        title = it.findtext("title") or ""
        src = it.findtext("source") or ""
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        try:
            dt = parsedate_to_datetime(it.findtext("pubDate")).astimezone(now_kst().tzinfo)
            t = dt.strftime("%m/%d %H:%M")
        except Exception:  # noqa: BLE001
            dt, t = None, ""
        out.append({"title": title.strip(), "link": it.findtext("link"), "source": src, "time": t, "dt": dt})
    return out


# 약어·종목명이 겹쳐 섞이는 스포츠 기사 (12/24: 'AI 서버 MLB' 에 메이저리그 야구)
SPORTS = re.compile(r"메이저리그|MLB\s*(?:커미셔너|통산|\d|드래프트|올스타|진출|팀|구단)|NPB|KBO|프로야구|프로축구|K리그|투수|타자|홈런|외야수|내야수|포수|월드시리즈|일본시리즈|샐러리캡|샐러리 캡|e스포츠|챔피언스리그")


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w가-힣%]", " ", t)).strip().lower()


def _terms(theme: dict, kw: dict, names: dict) -> list[str]:
    base = [x for x in re.split(r"[·()/,\s]+", re.sub(r"\(US\)", "", theme["name"])) if len(x) >= 2 and x not in STOP]
    extra = kw.get(theme["name"], [])
    stock = [names[c] for c in theme["codes"] if len(names.get(c, "")) >= 3]
    # 키워드 파일에 있으면 그것만 (테마 이름 조각 '반도체'·'AI' 같은 넓은 말로 엉뚱한 기사까지 잡지 않게)
    return list(dict.fromkeys(extra or base)), list(dict.fromkeys(stock))


def build(themes: list[dict], names: dict, mode: str | None) -> dict:
    """themes: [{name, codes}], names: {코드: 종목명} → sectors.json 의 news 블록."""
    if mode != "LIVE":
        return {}
    kw = read_keywords()
    themes = [t for t in themes if not t["name"].startswith("(US)")]
    arts, errs = {}, []

    def add(a, tag):
        k = _norm(a["title"])[:60]
        if k and k not in arts:
            arts[k] = {**a, "tags": {tag}}
        elif k:
            arts[k]["tags"].add(tag)
    # ① Macro Insight 상위 뉴스
    try:
        mi = session().get(MI_URL, timeout=20).json().get("news") or []
        for cat in mi:
            for cl in cat.get("clusters", []):
                add({"title": cl["title"], "link": cl.get("link"), "source": ", ".join(cl.get("sources", [])[:2]),
                     "time": cl.get("latest", "")}, "상위뉴스")
                for rel in cl.get("related", []):
                    add({"title": rel["title"], "link": rel.get("link"), "source": rel.get("source", ""), "time": cl.get("latest", "")}, "상위뉴스")
    except Exception as e:  # noqa: BLE001
        errs.append(f"Macro Insight 뉴스: {str(e)[:80]}")
    # ② 특징주·관련주 일반 검색 + ③ 테마별 키워드 검색
    terms = {t["name"]: _terms(t, kw, names) for t in themes}
    qs = [("일반", q) for q in GENERAL]
    for t in themes:
        words, stocks = terms[t["name"]]
        pick = (words[:4] + stocks[:3])[:6]
        if pick:
            qs.append((t["name"], " OR ".join(f'"{w}"' if " " in w else w for w in pick)))

    def job(x):
        tag, q = x
        try:
            return tag, _rss(q)
        except Exception as e:  # noqa: BLE001
            return tag, e
    with ThreadPoolExecutor(4) as ex:
        for tag, res in ex.map(job, qs):
            if isinstance(res, Exception):
                errs.append(f"검색 {tag}: {str(res)[:60]}")
                continue
            for a in res[:60]:
                add(a, "검색")
    # (12/22) 같은 이야기는 1건으로 합치고, 내린 이야기만 있는 제목은 관심도에서 뺌
    from rising_themes import dedupe, is_neg
    n_raw = len(arts)
    al = dedupe([a for a in arts.values() if not is_neg(a["title"]) and not SPORTS.search(a["title"])])
    # 테마 매칭 (제목에 키워드나 종목명이 들어간 기사)
    out = []
    for t in themes:
        words, stocks = terms[t["name"]]
        hit, cnt = [], {}
        for a in al:
            ttl = a["title"]
            w_ok = any(w.lower() in ttl.lower() for w in words)
            s_ok = [c for c in t["codes"] if len(names.get(c, "")) >= 3 and names[c] in ttl]
            if w_ok or s_ok:
                hit.append(a)
                for c in s_ok:
                    cnt[c] = cnt.get(c, 0) + 1
        if hit:
            hit.sort(key=lambda a: a.get("time", ""), reverse=True)
            out.append({"name": t["name"], "n": len(hit), "heads": [{k: a[k] for k in ("title", "link", "source", "time")} for a in hit[:8]],
                        "stocks": sorted(({"code": c, "name": names[c], "n": n} for c, n in cnt.items()), key=lambda x: -x["n"])[:8]})
    # 새 테마 키워드: '○○ 관련주·수혜주·테마주'
    known = " ".join(t["name"] for t in themes) + " " + " ".join(w for v in terms.values() for w in v[0])
    newkw = {}
    names_set = set(names.values())
    for a in al:
        for m in re.finditer(r"([가-힣A-Za-z0-9·]{2,12})\s*(?:관련주|수혜주|테마주)", a["title"]):
            k = clean_kw(m.group(1))
            if not k or k.lower() in known.lower() or re.search(r"(에|의|을|를|은|는|에서|으로)$", k) \
                    or k in names_set:
                continue
            newkw.setdefault(k, []).append({kk: a[kk] for kk in ("title", "link", "source", "time")})
    newkw = sorted(({"kw": k, "n": len(v), "heads": v[:4]} for k, v in newkw.items()), key=lambda x: -x["n"])[:20]
    # 새 키워드 → '○○ 관련주' 추가 검색으로 함께 언급된 상장 종목을 후보로 (테마로 만들지는 사람이 확인 후 themes.txt 에)
    def cand(k):
        try:
            res = _rss(f'"{k}" 관련주') + _rss(f'"{k}" 수혜주')
        except Exception:  # noqa: BLE001
            return k["kw"], {}
        cnt = {}
        for a in res[:80] + k["heads"]:
            for c_, nm in names.items():
                if len(nm) >= 3 and nm in a["title"]:
                    cnt[c_] = cnt.get(c_, 0) + 1
        return k["kw"], cnt
    with ThreadPoolExecutor(4) as ex:
        cands = dict(ex.map(lambda k: (k["kw"], cand(k)[1]), newkw[:10]))
    for k in newkw:
        cc = cands.get(k["kw"]) or {}
        k["cands"] = [{"code": c_, "name": names[c_], "n": n} for c_, n in sorted(cc.items(), key=lambda x: -x[1])[:10]]
    # 일별 기록 → 7일 평균 대비 급증
    st = read_json(STATE, {}) or {}
    days = st.get("days", {})
    today = now_kst().strftime("%Y-%m-%d")
    days[today] = {x["name"]: x["n"] for x in out}
    days = dict(sorted(days.items())[-60:])
    prev = [d for d in sorted(days) if d < today][-7:]
    for x in out:
        avg = sum(days[d].get(x["name"], 0) for d in prev) / len(prev) if prev else None
        x["avg7"] = round(avg, 1) if avg is not None else None
        x["spike"] = bool(avg is not None and x["n"] >= SPIKE_MIN and x["n"] >= SPIKE_X * max(avg, 1))
        x["trend"] = [days[d].get(x["name"], 0) for d in sorted(days)[-14:]]
    kwlog = st.get("kw", {})
    kwlog[today] = {k["kw"]: k["n"] for k in newkw}
    kwlog = dict(sorted(kwlog.items())[-30:])
    for k in newkw:
        k["days"] = sum(1 for d in kwlog if k["kw"] in kwlog[d])          # 최근 30일 중 등장한 날 수
    write_json(STATE, {"days": days, "kw": kwlog})       # 기사 급증 알림은 '새로 뜬 테마'(rising_themes) 알림으로 대체 (12/22)
    tone_ok = _tone(out)          # ANTHROPIC_API_KEY 있으면 상위 기사 호재·악재 분류
    out.sort(key=lambda x: (-x["spike"], -(x["n"] / max(x["avg7"] or 1, 1)), -x["n"]))
    log.info("뉴스 관심 섹터: 기사 %d · 테마 매칭 %d · 급증 %d · 새 키워드 %d%s", len(al), len(out), sum(x["spike"] for x in out),
             len(newkw), (" · 오류 " + "; ".join(errs[:3])) if errs else "")
    return {"asof": now_kst().strftime("%Y-%m-%d %H:%M"), "n_articles": len(al), "n_raw": n_raw, "themes": out, "newkw": newkw, "errors": errs, "tone": tone_ok}


TONE_CACHE = os.path.join(C.STATE_DIR, "news_tone.json")
TONE_MAX = 60          # 한 번에 분류할 최대 기사 수 (비용 상한)


def _tone(out: list[dict]) -> str | None:
    """기사 제목을 테마 관점에서 호재/악재/중립으로 분류 (Claude API, 제목 단위 캐시). 키가 없으면 건너뜀."""
    import hashlib
    import json as _json
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    model = os.environ.get("QD_LLM_MODEL") or "claude-haiku-5-5"
    cache = read_json(TONE_CACHE, {}) or {}
    todo = []
    for x in sorted(out, key=lambda x: -x["n"])[:20]:
        for h in x["heads"][:4]:
            k = hashlib.sha256(f"{x['name']}|{h['title']}".encode()).hexdigest()[:20]
            h["_k"] = k
            if k not in cache and len(todo) < TONE_MAX:
                todo.append((k, x["name"], h["title"]))
    if todo:
        lines = "\n".join(f"{i}. [{t}] {ttl}" for i, (_, t, ttl) in enumerate(todo))
        prompt = ("아래는 한국 주식 테마와 그 테마에 연결된 뉴스 제목이다. 각 줄의 제목이 그 테마 종목 주가에 "
                  "호재(+), 악재(-), 중립(0) 중 무엇인지 판단하라. 제목만 보고 판단하고 추측은 최소화한다. "
                  "JSON 배열만 출력: [{\"i\":번호,\"t\":\"+\"|\"-\"|\"0\",\"why\":\"20자 이내 이유\"}]\n\n" + lines)
        try:
            r = session().post("https://api.anthropic.com/v1/messages", timeout=90, headers={
                "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": model, "max_tokens": 4000, "thinking": {"type": "disabled"}, "messages": [{"role": "user", "content": prompt}]}).json()
            if "error" in r:
                err = r.get("error") or {}
                raise RuntimeError(f"API 오류 {err.get('type')}: {str(err.get('message'))[:200]}")
            txt = "".join(b.get("text", "") for b in r.get("content", []))
            arr = _json.loads(re.search(r"\[.*\]", txt, re.S).group(0))
            for it in arr:
                i = int(it["i"])
                if 0 <= i < len(todo) and it.get("t") in ("+", "-", "0"):
                    cache[todo[i][0]] = {"t": it["t"], "why": str(it.get("why", ""))[:40]}
        except Exception as e:  # noqa: BLE001
            log.warning("뉴스 호재·악재 분류 실패: %s", str(e)[:120])
        if len(cache) > 3000:
            cache = dict(list(cache.items())[-2000:])
        write_json(TONE_CACHE, cache)
    n = 0
    for x in out:
        pos = neg = 0
        for h in x["heads"]:
            v = cache.get(h.pop("_k", ""), None)
            if v:
                h["tone"], h["why"] = v["t"], v["why"]
                pos += v["t"] == "+"
                neg += v["t"] == "-"
                n += 1
        if pos or neg:
            x["tone"] = {"pos": pos, "neg": neg}
    for x in out:
        for h in x["heads"]:
            h.pop("_k", None)
    log.info("뉴스 호재·악재 분류: 새로 %d · 표시 %d (%s)", len(todo), n, model)
    return model
