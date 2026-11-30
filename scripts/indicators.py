"""기술적 지표. 입력 df 는 index=날짜, columns=open/high/low/close/volume."""
import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0):
    m = sma(close, n)
    sd = close.rolling(n).std()
    return m + k * sd, m, m - k * sd


def obv(df: pd.DataFrame) -> pd.Series:
    sign = np.sign(df["close"].diff()).fillna(0)
    return (sign * df["volume"]).cumsum()


def macd(close: pd.Series, f=12, s=26, sig=9):
    line = ema(close, f) - ema(close, s)
    signal = ema(line, sig)
    return line, signal, line - signal


def ret(close: pd.Series, n: int) -> float:
    if len(close) <= n or close.iloc[-n - 1] == 0:
        return np.nan
    return close.iloc[-1] / close.iloc[-n - 1] - 1


def streak(mask: pd.Series) -> int:
    """마지막 날부터 거꾸로 True 가 연속된 일수."""
    c = 0
    for v in reversed(mask.tolist()):
        if v:
            c += 1
        else:
            break
    return c


def volume_profile_poc(df: pd.DataFrame, bins: int = 30, days: int = 250) -> float:
    """매물대: 최근 N일 거래량이 가장 많이 쌓인 가격대(POC)."""
    d = df.tail(days)
    if d.empty:
        return np.nan
    tp = (d["high"] + d["low"] + d["close"]) / 3
    hist, edges = np.histogram(tp, bins=bins, weights=d["volume"])
    i = int(np.argmax(hist))
    return float((edges[i] + edges[i + 1]) / 2)


def enrich(df: pd.DataFrame) -> pd.DataFrame:
    """공통 지표를 한 번에 계산해 컬럼으로 붙인다."""
    df = df.copy()
    c = df["close"]
    for n in (5, 10, 20, 50, 60, 120, 200):
        df[f"ma{n}"] = sma(c, n)
    df["rsi"] = rsi(c)
    df["atr"] = atr(df)
    df["bb_up"], _, df["bb_dn"] = bollinger(c)
    df["vol20"] = sma(df["volume"], 20)
    df["vol50"] = sma(df["volume"], 50)
    df["hi52"] = df["high"].rolling(250, min_periods=60).max()
    df["lo52"] = df["low"].rolling(250, min_periods=60).min()
    return df
