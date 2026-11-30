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
