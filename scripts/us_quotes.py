"""미국 시세만 가볍게 갱신 (30분 간격, 미국 장중~마감 직후). 전략 점수·진입가는 07:20/18:20 전체 실행에서만 계산.
결과: out/quotes_us.json → 워크플로가 'quotes' 브랜치에 덮어써서 올리고, 대시보드가 그 파일을 읽어 미국 종목 가격·등락만 바꿔 보여줌.
Yahoo 일봉 일괄 다운로드 1번(종목 수백 개를 묶어 요청)이라 호출 제한에 덜 걸림."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd
import yfinance as yf

import yf_gap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KST = timezone(timedelta(hours=9))


def tickers() -> list[str]:
    with open(os.path.join(ROOT, "state", "us_universe.json"), encoding="utf-8") as f:
        rows = json.load(f)
    return sorted({str(r["code"]) for r in rows if r.get("code")})


def ny_session(now_utc: datetime) -> str:
    """뉴욕 시간 기준 정규장 여부 (서머타임 자동 반영)."""
    try:
        from zoneinfo import ZoneInfo
        ny = now_utc.astimezone(ZoneInfo("America/New_York"))
    except Exception:  # noqa: BLE001
        return ""
    if ny.weekday() >= 5:
        return "휴장"
    m = ny.hour * 60 + ny.minute
    return "장 시작 전" if m < 570 else "장중" if m < 960 else "장 마감"


def main(out_path: str):
    tk = tickers()
    q, fails = {}, 0
    for i in range(0, len(tk), 200):              # 200개씩 묶어 요청
        part = tk[i:i + 200]
        try:
            df = yf.download(part, period="5d", interval="1d", auto_adjust=False, group_by="column",
                             threads=True, progress=False)
        except Exception as e:  # noqa: BLE001
            print("다운로드 실패", e, file=sys.stderr)
            fails += 1
            continue
        if df is None or df.empty:
            fails += 1
            continue
        close = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df[["Close"]].rename(columns={"Close": part[0]})
        ser = {t: close[t].dropna() for t in part if t in close}
        ser = {t: s for t, s in ser.items() if len(s)}
        for s in ser.values():
            s.index = pd.to_datetime(s.index).tz_localize(None)
        ser = yf_gap.fill_series(ser, "US", "30분 시세")        # 야후가 하루를 빠뜨리면 1시간봉으로 보충 (이틀치 등락이 하루로 보이던 문제)
        for t, s in ser.items():
            if len(s) < 2:
                continue
            px, prev = float(s.iloc[-1]), float(s.iloc[-2])
            q[t] = [round(px, 4), round(px / prev - 1, 5) if prev else None, s.index[-1].strftime("%Y-%m-%d")]
    now = datetime.now(timezone.utc)
    if len(q) < len(tk) * 0.5:
        print(f"받은 종목이 너무 적음 {len(q)}/{len(tk)} → 올리지 않음", file=sys.stderr)
        sys.exit(1)
    body = {"updated": now.astimezone(KST).strftime("%Y-%m-%d %H:%M"), "session": ny_session(now), "n": len(q), "q": q}
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, separators=(",", ":"))
    print(f"미국 시세 {len(q)}/{len(tk)}종목 ({body['session']}) {body['updated']} KST")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out/quotes_us.json")
