import re
import json
import logging
import math
import os
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

KST = timezone(timedelta(hours=9))
log = logging.getLogger("qd")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def session(ua: str = UA) -> requests.Session:
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=0.8, status_forcelist=[429, 500, 502, 503, 504])
    s.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    s.mount("http://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    s.headers.update({"User-Agent": ua})
    return s


def now_kst() -> datetime:
    return datetime.now(KST)


def clean(o):
    """NaN/inf/numpy 타입을 JSON 직렬화 가능하게 변환."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 6)
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.strftime("%Y-%m-%d")
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(clean(obj), f, ensure_ascii=False, separators=(",", ":"))


def read_json(path: str, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def timed(fn):
    def wrap(*a, **k):
        t = time.time()
        r = fn(*a, **k)
        log.info("%s 완료 (%.1fs)", fn.__name__, time.time() - t)
        return r
    return wrap


def safe(fn, default=None, label=""):
    """수집 실패가 전체 빌드를 멈추지 않도록 감싸는 헬퍼."""
    try:
        return fn()
    except Exception as e:  # noqa
        log.warning("실패 %s: %s", label or getattr(fn, "__name__", "?"), e)
        return default


def num(x, default=np.nan):
    try:
        if x is None:
            return default
        if isinstance(x, str):
            x = x.replace(",", "").replace("%", "").strip()
            if x in ("", "N/A", "-"):
                return default
        f = float(x)
        return f if math.isfinite(f) else default
    except Exception:
        return default


# ── 비밀값 가리기: 경고·로그·last_run.json 에 API 키가 URL째 찍혀 공개 저장소에 커밋되는 것을 막음 ──
_SECRET_Q = re.compile(r"(?i)\b(crtfc_key|auth_?key|api_?key|apikey|servicekey|access_?token|token|secret|password|passwd|pw|key)=([^&\s'\"<>)]+)")


def _secret_values():
    vals = []
    for k, v in os.environ.items():
        if v and len(v) >= 6 and re.search(r"KEY|TOKEN|SECRET|PASS|_PW$|_ID$|AGENT", k.upper()) and not k.upper().startswith(("GITHUB_", "RUNNER_", "PATH")):
            vals.append(v.strip())
    return sorted(set(vals), key=len, reverse=True)


def scrub(text) -> str:
    """URL 쿼리의 키 값과 환경변수 비밀값을 *** 로 바꿈."""
    t = _SECRET_Q.sub(lambda m: m.group(1) + "=***", str(text))
    for v in _secret_values():
        if v in t:
            t = t.replace(v, "***")
    return t


class ScrubFilter(logging.Filter):
    def filter(self, record):
        try:
            msg = record.getMessage()
            clean_msg = scrub(msg)
            if clean_msg != msg:
                record.msg, record.args = clean_msg, None
        except Exception:  # noqa: BLE001
            pass
        return True


log.addFilter(ScrubFilter())
for _h in logging.getLogger().handlers:
    _h.addFilter(ScrubFilter())
