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
