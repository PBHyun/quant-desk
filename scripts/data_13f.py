"""SEC EDGAR 13F-HR: 최신 2개 분기 보유종목 비교 (신규/추가/축소/청산).
CUSIP→티커 변환은 OpenFIGI(무료, 키 없이 분당 25회) 사용, 결과는 state/ 에 캐시."""
import os
import time
import xml.etree.ElementTree as ET

import config as C
from util import log, read_json, safe, session, write_json

CUSIP_CACHE = os.path.join(C.STATE_DIR, "cusip_map.json")
F13_CACHE = os.path.join(C.STATE_DIR, "13f_cache.json")


def _sec():
    return session(C.SEC_USER_AGENT)


def _filings(cik: str, n=2) -> list[dict]:
    r = _sec().get(f"https://data.sec.gov/submissions/CIK{cik}.json", timeout=30)
    if r.status_code != 200 or not r.text.lstrip().startswith("{"):
        ua = C.SEC_USER_AGENT
        raise ValueError(f"SEC 응답 HTTP {r.status_code} ({r.text[:60]!r}) — User-Agent '{ua[:40]}' 확인 필요"
                         + (" (기본값 사용 중: GitHub Secrets 에 SEC_USER_AGENT 등록)" if "example.com" in ua else ""))
    j = r.json()
    r = j["filings"]["recent"]
    out = []
    for form, acc, rep, fd in zip(r["form"], r["accessionNumber"], r["reportDate"], r["filingDate"]):
        if form == "13F-HR":
            out.append({"acc": acc, "period": rep, "filed": fd})
        if len(out) >= n:
            break
    return out


def _holdings(cik: str, acc: str) -> dict:
    s = _sec()
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
    idx = s.get(base + "/index.json", timeout=30).json()
    xmls = [i["name"] for i in idx["directory"]["item"] if i["name"].lower().endswith(".xml")]
    info = [x for x in xmls if "primary_doc" not in x.lower()]
    time.sleep(0.2)
    root = ET.fromstring(s.get(f"{base}/{info[0]}", timeout=60).content)
    agg = {}
    for it in root.iter():
        if not it.tag.endswith("infoTable"):
            continue
        g = {c.tag.split("}")[-1]: c for c in it.iter()}
        if g.get("putCall") is not None and (g["putCall"].text or "").strip():
            continue  # 옵션 포지션 제외
        cusip = g["cusip"].text.strip()
        a = agg.setdefault(cusip, {"cusip": cusip, "name": g["nameOfIssuer"].text.strip(), "value": 0.0, "shares": 0.0})
        a["value"] += float(g["value"].text)
        a["shares"] += float(g["sshPrnamt"].text)
    return agg


def _map_cusips(cusips: list[str]) -> dict:
    cache = read_json(CUSIP_CACHE, {}) or {}
    todo = [c for c in cusips if c not in cache]
    s = session()
    for i in range(0, len(todo), 10):
        jobs = [{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in todo[i:i + 10]]
        res = safe(lambda: s.post("https://api.openfigi.com/v3/mapping", json=jobs, timeout=30).json(), None, "OpenFIGI")
        if not isinstance(res, list):
            break
        for c, r in zip(todo[i:i + 10], res):
            d = (r.get("data") or [{}])[0]
            cache[c] = (d.get("ticker") or "").replace("/", "-")
        time.sleep(2.6)  # 무키 한도: 분당 25회
    write_json(CUSIP_CACHE, cache)
    return cache


def collect(top=25) -> dict:
    cache = read_json(F13_CACHE, {}) or {}
    out = {}
    for key, (cik, firm, person) in C.GURU_13F.items():
        try:
            fl = _filings(cik)
            if not fl:
                raise ValueError("13F-HR 없음")
            if cache.get(key, {}).get("acc") == fl[0]["acc"]:
                out[key] = cache[key]  # 새 분기 공시 없으면 캐시 재사용
                continue
            cur = _holdings(cik, fl[0]["acc"])
            prev = _holdings(cik, fl[1]["acc"]) if len(fl) > 1 else {}
            total = sum(h["value"] for h in cur.values()) or 1
            rows = []
            for c, h in cur.items():
                p = prev.get(c)
                if not p:
                    act, chg = "신규", None
                else:
                    chg = h["shares"] / p["shares"] - 1 if p["shares"] else None
                    act = "추가" if chg and chg > 0.02 else ("축소" if chg and chg < -0.02 else "유지")
                rows.append({**h, "weight": h["value"] / total, "action": act, "share_chg": chg})
            exits = [{**p, "weight": 0, "action": "청산", "share_chg": -1.0, "value": 0}
                     for c, p in prev.items() if c not in cur]
            prev_total = sum(p["value"] for p in prev.values()) or 1
            for e in exits:
                e["prev_weight"] = prev[e["cusip"]]["value"] / prev_total
            rows.sort(key=lambda r: -r["value"])
            exits.sort(key=lambda r: -r["prev_weight"])
            keep = rows[:top] + [r for r in rows[top:] if r["action"] == "신규"][:10] + exits[:10]
            cmap = _map_cusips([r["cusip"] for r in keep])
            for r in keep:
                r["ticker"] = cmap.get(r["cusip"], "")
            out[key] = {"acc": fl[0]["acc"], "period": fl[0]["period"], "filed": fl[0]["filed"],
                        "prev_period": fl[1]["period"] if len(fl) > 1 else None, "firm": firm, "person": person,
                        "total_value": total, "n_positions": len(cur), "holdings": keep}
            time.sleep(0.3)
        except Exception as e:
            log.warning("13F %s 실패: %s", key, e)
            if key in cache:
                out[key] = cache[key]
    write_json(F13_CACHE, out)
    return out


# ======================= 13F 기관 포트폴리오 탭 (헤지펀드 / 장기·주식형) =======================
INST_STATE = os.path.join(C.STATE_DIR, "inst13f.json")         # {fund: {period: {"acc","filed","eq":{cusip:[value,shares]},"opt":{cusip:[put,call]}}}}
INST_NAMES = os.path.join(C.STATE_DIR, "inst13f_names.json")   # cusip → 종목명
INST_CIK = os.path.join(C.STATE_DIR, "inst13f_cik.json")       # key → 확인된 CIK


def _submissions(cik: str) -> dict:
    r = _sec().get(f"https://data.sec.gov/submissions/CIK{cik}.json", timeout=30)
    if r.status_code != 200 or not r.text.lstrip().startswith("{"):
        raise ValueError(f"SEC 응답 HTTP {r.status_code}")
    return r.json()


def _resolve_cik(key: str, cik: str, kw: str, cache: dict) -> tuple[str, dict]:
    """설정 CIK 의 회사명이 키워드와 맞는지 확인. 틀리면 EDGAR 회사 검색(13F-HR 제출사)으로 다시 찾음."""
    import re as _re
    cik = cache.get(key) or cik
    try:
        j = _submissions(cik)
        if kw.upper() in (j.get("name") or "").upper():
            cache[key] = cik
            return cik, j
    except Exception:  # noqa: BLE001
        pass
    r = _sec().get("https://www.sec.gov/cgi-bin/browse-edgar", timeout=30, params={
        "action": "getcompany", "company": kw, "type": "13F-HR", "dateb": "", "owner": "include", "count": "10", "output": "atom"})
    ciks = _re.findall(r"<cik>(\d+)</cik>", r.text) or _re.findall(r"CIK=(\d{10})", r.text)
    for c in ciks:
        c = c.zfill(10)
        try:
            j = _submissions(c)
        except Exception:  # noqa: BLE001
            continue
        if kw.upper() in (j.get("name") or "").upper() and "13F-HR" in (j.get("filings", {}).get("recent", {}).get("form") or []):
            log.warning("13F %s: CIK %s → %s (%s) 로 다시 찾음", key, cik, c, j.get("name"))
            cache[key] = c
            return c, j
        time.sleep(0.15)
    raise ValueError(f"CIK 확인 실패 ({cik}, '{kw}')")


def _all_13f(j: dict, cik: str, since: str) -> list[dict]:
    """분기말(reportDate)별 마지막 13F-HR. 정정(/A)은 그 분기 원본이 없을 때만 사용
    (예: 퍼싱스퀘어 2026Q2 는 원본 없이 13F-HR/A 로만 제출). recent 에 없으면 과거 파일 페이지까지 확인."""
    rows, amend = [], []

    def take(r):
        for form, acc, rep, fd in zip(r.get("form", []), r.get("accessionNumber", []), r.get("reportDate", []), r.get("filingDate", [])):
            if rep and rep >= since and form in ("13F-HR", "13F-HR/A"):
                (rows if form == "13F-HR" else amend).append({"acc": acc, "period": rep, "filed": fd, "cik": cik,
                                                               "amend": form != "13F-HR"})
    take(j["filings"]["recent"])
    oldest = min((r["period"] for r in rows), default="9999")
    if oldest > since[:4] + "-03-31":
        for f in j["filings"].get("files", [])[:3]:
            try:
                take(_sec().get(f"https://data.sec.gov/submissions/{f['name']}", timeout=30).json())
            except Exception:  # noqa: BLE001
                pass
    best = {}
    for r in sorted(rows, key=lambda x: x["filed"]):
        best[r["period"]] = r       # 같은 분기 여러 건이면 가장 늦게 낸 것
    for r in sorted(amend, key=lambda x: x["filed"]):
        if r["period"] not in best or best[r["period"]].get("amend"):
            best[r["period"]] = r   # 원본이 없는 분기만 정정본으로 채움 (일부만 고친 정정본이 원본을 덮지 않게)
    return [best[k] for k in sorted(best)]


def _successor(key: str, cik: str, kw: str, after: str, cache: dict) -> list[dict]:
    """설정 CIK 의 13F 가 끊겼을 때, 같은 이름(키워드)의 다른 13F 제출사가 그 뒤 분기를 내는지 찾음.
    예: 퍼싱스퀘어 2026년 중반부터 모회사 Pershing Square Inc. 명의로 제출. 찾은 CIK 는 state/inst13f_cik.json 의 'key+' 에 저장."""
    import re as _re
    cands = [cache[key + "+"]] if cache.get(key + "+") else []
    if not cands:
        try:
            r = _sec().get("https://www.sec.gov/cgi-bin/browse-edgar", timeout=30, params={
                "action": "getcompany", "company": kw, "type": "13F-HR", "dateb": "", "owner": "include", "count": "40", "output": "atom"})
            cands = list(dict.fromkeys(c.zfill(10) for c in (_re.findall(r"<cik>(\d+)</cik>", r.text) or _re.findall(r"CIK=(\d{10})", r.text))))
        except Exception as e:  # noqa: BLE001
            log.warning("13F %s: 후속 제출사 검색 실패 %s", key, str(e)[:100])
            return []
    best, best_n = [], ("", 0)
    for c in cands:
        if c == cik:
            continue
        try:
            j = _submissions(c)
        except Exception:  # noqa: BLE001
            continue
        if kw.upper() not in (j.get("name") or "").upper():
            continue
        fl = [f for f in _all_13f(j, c, after) if f["period"] > after]
        # 가장 최근 분기를 낸 곳, 같으면 분기 수가 많은 곳 (지주사·GP 등 보유 몇 줄짜리 명의를 피하려고 마지막에 금액으로 한 번 더 확인)
        n = (fl[-1]["period"], len(fl)) if fl else ("", 0)
        if n > best_n:
            best, best_n = [dict(f, filer=j.get("name")) for f in fl], n
            cache[key + "+"] = c
        time.sleep(0.15)
    if best:
        log.warning("13F %s: %s 이후 분기는 %s (CIK %s) 명의로 이어 받음", key, after, best[0]["filer"], cache[key + "+"])
    return best


def _drop_self(eq: dict, names: dict, kw: str) -> tuple[dict, float]:
    """운용사 자기 회사 주식(예: Pershing Square Inc. 가 보유한 PS 주식)은 투자 판단이 아니므로 비중 계산에서 뺌."""
    import re as _re
    if not kw:
        return eq, 0.0
    pat = _re.compile(r"(?<![A-Z0-9])" + _re.escape(kw.upper()) + r"(?![A-Z0-9])")
    drop = [cu for cu in eq if pat.search((names.get(cu) or "").upper())]
    return {cu: v for cu, v in eq.items() if cu not in drop}, sum(eq[cu][0] for cu in drop)


def _holdings_full(cik: str, acc: str, names: dict) -> tuple[dict, dict]:
    """정보표 전체: 주식 {cusip: [가치$, 주식수]} · 옵션 {cusip: [풋$, 콜$]}."""
    s = _sec()
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
    idx = s.get(base + "/index.json", timeout=30).json()
    xmls = [i for i in idx["directory"]["item"] if i["name"].lower().endswith(".xml") and "primary_doc" not in i["name"].lower()]
    if not xmls:
        raise ValueError("정보표 XML 없음")
    big = max(xmls, key=lambda i: int(i.get("size") or 0))
    time.sleep(0.15)
    root = ET.fromstring(s.get(f"{base}/{big['name']}", timeout=120).content)
    eq, opt = {}, {}
    for it in root.iter():
        if not it.tag.endswith("infoTable"):
            continue
        g = {c.tag.split("}")[-1]: (c.text or "").strip() for c in it.iter()}
        cu = g.get("cusip", "").upper()
        if not cu:
            continue
        try:
            v = float(g.get("value") or 0)
            sh = float(g.get("sshPrnamt") or 0)
        except ValueError:
            continue
        names.setdefault(cu, g.get("nameOfIssuer", ""))
        pc = g.get("putCall", "").upper()
        if pc in ("PUT", "CALL"):
            o = opt.setdefault(cu, [0.0, 0.0])
            o[0 if pc == "PUT" else 1] += v
        elif g.get("sshPrnamtType", "SH").upper() == "SH":
            e = eq.setdefault(cu, [0.0, 0.0])
            e[0] += v
            e[1] += sh
    return ({k: [round(v[0]), round(v[1])] for k, v in eq.items()},
            {k: [round(v[0]), round(v[1])] for k, v in opt.items()})


def _expected_period() -> str:
    """제출 기한(분기말+45일)이 지난 가장 최근 분기말."""
    from datetime import date, timedelta
    d = date.today() - timedelta(days=46)
    q = (d.month - 1) // 3
    return date(d.year, 3 * q, [31, 30, 30, 31][q - 1]).isoformat() if q else date(d.year - 1, 12, 31).isoformat()


def collect_inst(budget: int | None = None) -> dict:
    """설정된 펀드들의 2025Q1~ 분기별 13F 를 state 에 누적. 새 공시만 받고, 최신 분기부터(모든 펀드의 최근 2개 분기가 먼저 차도록)
    실행당 budget 건까지. 정기 대시보드 실행은 적게(INST_13F_PER_RUN), 별도 워크플로(inst13f.yml)는 많이 받음."""
    budget = C.INST_13F_PER_RUN if budget is None else budget
    st = read_json(INST_STATE, {}) or {}
    names = read_json(INST_NAMES, {}) or {}
    cikc = read_json(INST_CIK, {}) or {}
    meta, todo = {}, []
    for grp, funds in C.INST_13F.items():
        for key, (cik, label, kw) in funds.items():
            try:
                cik, j = _resolve_cik(key, cik, kw, cikc)
                fl = _all_13f(j, cik, C.INST_13F_FROM)
                meta[key] = {"group": grp, "label": label, "cik": cik, "edgar_name": j.get("name"), "kw": kw}
                if fl and fl[-1]["period"] < _expected_period():
                    nxt = _successor(key, cik, kw, fl[-1]["period"], cikc)
                    if nxt:
                        fl = fl + nxt
                        meta[key]["successor"] = {"cik": cikc.get(key + "+"), "name": nxt[0]["filer"], "from": nxt[0]["period"]}
                have = st.setdefault(key, {})
                if not fl:
                    log.warning("13F 기관 %s(%s): 2025년 이후 13F-HR 없음 — CIK·제출 명의 확인", key, j.get("name"))
                elif fl[-1]["period"] < _expected_period():
                    log.warning("13F 기관 %s(%s): 최근 분기 13F 없음 (마지막 %s) — 제출 명의 변경 가능성", key, j.get("name"), fl[-1]["period"])
                for rank, f in enumerate(reversed(fl)):
                    if have.get(f["period"], {}).get("acc") != f["acc"]:
                        todo.append((rank, f["period"], key, cik, f))
                time.sleep(0.15)
            except Exception as e:  # noqa: BLE001
                log.warning("13F 기관 %s 실패: %s", key, str(e)[:150])
                if st.get(key):
                    meta[key] = {"group": grp, "label": label, "cik": cik, "edgar_name": None}
    todo.sort(key=lambda x: (x[0], x[1]))          # 펀드별 최신 분기(rank 0) → 그 전 분기 … 순서
    done = 0
    for rank, period, key, cik, f in todo[:max(budget, 0)]:
        try:
            eq, opt = _holdings_full(f.get("cik") or cik, f["acc"], names)
            eq, self_v = _drop_self(eq, names, meta[key].get("kw") or "")
            st[key][period] = {"acc": f["acc"], "filed": f["filed"], "eq": eq, "opt": opt}
            if f.get("amend"):
                st[key][period]["amend"] = True
            if f.get("filer"):
                st[key][period]["filer"] = f["filer"]
            if self_v:
                st[key][period]["self_value"] = round(self_v)
                log.info("13F %s %s: 자기 회사 주식 $%.1f억 비중 계산 제외", key, period, self_v / 1e8)
            done += 1
            log.info("13F %s %s: %d 종목", key, period, len(eq))
            time.sleep(0.2)
        except Exception as e:  # noqa: BLE001
            log.warning("13F 기관 %s %s 정보표 실패: %s", key, period, str(e)[:150])
    if done or not os.path.exists(INST_STATE):
        write_json(INST_STATE, st)
        write_json(INST_NAMES, names)
    write_json(INST_CIK, cikc)
    log.info("13F 기관: %d곳 · 이번에 %d건 받음 · 남은 공시 %d건", len(meta), done, max(len(todo) - done, 0))
    return {"state": st, "names": names, "meta": meta}


def map_tickers(cusips: list[str], limit: int = 600) -> dict:
    """OpenFIGI 로 CUSIP→티커 (캐시 없는 것만, 실행당 limit 개)."""
    cache = read_json(CUSIP_CACHE, {}) or {}
    todo = [c for c in dict.fromkeys(cusips) if c not in cache][:limit]
    if todo:
        _map_cusips(todo)
    return read_json(CUSIP_CACHE, {}) or {}
