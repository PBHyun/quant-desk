"""알림: 모의매매 상태 변화·리밸런싱 매매를 state/alerts.jsonl 에 쌓고, SMTP 설정이 있으면 메일 발송.
Gmail 예: SMTP_USER=내주소@gmail.com, SMTP_PASS=앱 비밀번호(2단계 인증 후 발급), ALERT_TO=받을 주소(생략 시 SMTP_USER).
네이버 메일: SMTP_HOST=smtp.naver.com (메일 설정에서 SMTP 사용 켜기)."""
import json
import os
import smtplib
import ssl
from email.mime.text import MIMEText

import config as C
from util import log, now_kst

LOG = os.path.join(C.STATE_DIR, "alerts.jsonl")


def record(alerts: list[dict]) -> list[dict]:
    if alerts:
        with open(LOG, "a", encoding="utf-8") as f:
            for a in alerts:
                a.setdefault("at", now_kst().isoformat(timespec="minutes"))
                f.write(json.dumps(a, ensure_ascii=False) + "\n")
    recent = []
    if os.path.exists(LOG):
        with open(LOG, encoding="utf-8") as f:
            recent = [json.loads(x) for x in f.readlines()[-100:]]
    return list(reversed(recent))


def email(alerts: list[dict], mode: str) -> bool:
    user, pw = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASS")
    if not alerts or not user or not pw or mode != "LIVE":
        return False
    host = os.environ.get("SMTP_HOST") or "smtp.gmail.com"
    port = int(os.environ.get("SMTP_PORT") or 465)
    to = os.environ.get("ALERT_TO") or user
    url = os.environ.get("DASHBOARD_URL", "")
    warn = any(a["level"] == "warn" for a in alerts)
    kind = "섹터" if all(a.get("kind") == "sector" for a in alerts) else "모의매매"
    subject = f"[Quant Desk] {'⚠ 상태 변경 · ' if warn else ''}{kind} 알림 {len(alerts)}건 ({alerts[0]['ts']})"
    body = []
    for a in sorted(alerts, key=lambda a: a["level"] != "warn"):
        body.append(f"■ {a['title']}")
        body += [f"   - {x}" for x in a["lines"][:25]]
        body.append("")
    if url:
        body.append(f"대시보드: {url}#tracker")
    body.append("※ 가상 계좌 모의매매·규칙 기반 섹터 판정 기록이며 투자 권유가 아닙니다.")
    msg = MIMEText("\n".join(body), "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    try:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
            s.login(user, pw)
            s.sendmail(user, [x.strip() for x in to.split(",")], msg.as_string())
        log.info("알림 메일 발송: %s → %s", subject, to)
        return True
    except Exception as e:
        log.warning("알림 메일 실패: %s", e)
        return False
