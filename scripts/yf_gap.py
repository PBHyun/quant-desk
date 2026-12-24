"""야후 일봉에서 거래일이 통째로 빠지는 문제 보정 (12/24: 미국 12/22 하루가 전 종목에서 빠져 이틀치 등락이 하루로 계산됨).
최근 며칠 중 평일인데 일봉이 없는 날을 찾아 1시간봉으로 그날 시가·고가·저가·종가·거래량을 다시 만든다.
휴장일은 1시간봉도 없으므로 채워지지 않는다(3종목으로 먼저 확인해 불필요한 호출을 막음)."""
import pandas as pd

from util import log, now_kst, safe

TZ = {"US": "America/New_York", "JP": "Asia/Tokyo", "CN": "Asia/Shanghai"}
CLOSE = {"US": "16:20", "JP": "15:45", "CN": "15:15"}     # 현지 시각이 이때를 지나면 그날도 끝난 거래일로 봄
MIN_BARS = 3


def _missing(idx: pd.DatetimeIndex, today: pd.Timestamp, back: int = 7) -> list[pd.Timestamp]:
    """최근 back일 안에서 평일인데 일봉이 없는 날. today = 장이 끝난 마지막 날짜(포함)."""
    days = pd.bdate_range(max(today - pd.Timedelta(days=back), idx[0]), today)
    have = set(pd.DatetimeIndex(idx).normalize())
    return [d for d in days if d not in have]


def _hourly(tickers: list[str], tz: str) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    df = yf.download(tickers, period="1mo", interval="60m", auto_adjust=False, group_by="ticker", threads=True,
                     progress=False, ignore_tz=False, prepost=False)
    out = {}
    if df is None or df.empty:
        return out
    for t in tickers:
        if t not in df.columns.get_level_values(0):
            continue
        h = df[t].rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
        if h.empty:
            continue
        ix = h.index if h.index.tz is not None else h.index.tz_localize("UTC")
        g = h.groupby(ix.tz_convert(tz).tz_localize(None).normalize())
        d = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(), "close": g["close"].last(),
                          "volume": g["volume"].sum()})
        out[t] = d[g.size() >= MIN_BARS]
    return out


def fill(data: dict[str, pd.DataFrame], market: str = "US", label: str = "") -> dict[str, pd.DataFrame]:
    """{티커: 일봉 DataFrame} 의 빠진 거래일을 채워 돌려줌. 실패하면 원래 자료 그대로."""
    if not data:
        return data
    tz = TZ[market]
    loc = pd.Timestamp(now_kst()).tz_convert(tz).tz_localize(None)
    today = loc.normalize() - pd.Timedelta(days=0 if loc.strftime("%H:%M") >= CLOSE[market] else 1)
    need = {t: m for t, d in data.items() if len(d) and (m := _missing(d.index, today))}
    if not need:
        return data
    ts = list(need)
    probe = safe(lambda: _hourly(ts[::max(1, len(ts) // 3)][:3], tz), {}, f"야후 1시간봉 확인 {label}") or {}
    real = {d for t in probe for d in need[t] if d in probe[t].index}
    if not real:                       # 휴장일이거나 1시간봉도 없음
        return data
    n = 0
    for i in range(0, len(ts), 100):
        part = [t for t in ts[i:i + 100] if any(d in real for d in need[t])]
        hr = safe(lambda: _hourly(part, tz), {}, f"야후 1시간봉 {label}") if part else {}
        for t, h in (hr or {}).items():
            add = h.loc[[d for d in need[t] if d in h.index]]
            if len(add):
                data[t] = pd.concat([data[t], add.reindex(columns=data[t].columns)]).sort_index()
                n += 1
    log.warning("야후 일봉 누락 %s %s → 1시간봉으로 %d/%d종목 보충", label or market, ", ".join(d.strftime("%m/%d") for d in sorted(real)), n, len(ts))
    return data


def fill_series(data: dict[str, pd.Series], market: str = "US", label: str = "") -> dict[str, pd.Series]:
    """종가 시리즈용."""
    r = fill({t: s.to_frame("close") for t, s in data.items()}, market, label)
    return {t: d["close"] for t, d in r.items()}
