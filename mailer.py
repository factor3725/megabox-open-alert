"""Naver SMTP로 알림 메일을 보냅니다."""

import smtplib
import time
from email.message import EmailMessage

import config


class MailError(Exception):
    """메일 설정이 빠졌거나 발송에 실패했을 때 냅니다."""


def build_message(subject, body, from_addr, mail_to):
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = from_addr
    message["To"] = mail_to
    message.set_content(body)
    return message


def send_email(subject, body):
    """자기 Naver 계정에서 MAIL_TO로 메일을 보냅니다. 실패하면 몇 번 다시 시도합니다."""
    missing = [
        name
        for name, value in (
            ("NAVER_USER", config.NAVER_USER),
            ("NAVER_APP_PASSWORD", config.NAVER_APP_PASSWORD),
            ("MAIL_TO", config.MAIL_TO),
        )
        if not value
    ]
    if missing:
        raise MailError(f"메일 설정이 비어 있습니다: {', '.join(missing)}")

    user = config.NAVER_USER.split("@")[0]
    message = build_message(subject, body, f"{user}@naver.com", config.MAIL_TO)

    last_error = None
    for attempt in range(1, config.MAIL_RETRY_COUNT + 1):
        try:
            with smtplib.SMTP_SSL(
                config.SMTP_HOST, config.SMTP_PORT, timeout=config.REQUEST_TIMEOUT_SECONDS
            ) as smtp:
                smtp.login(user, config.NAVER_APP_PASSWORD)
                smtp.send_message(message)
            return
        except (smtplib.SMTPException, OSError) as error:
            last_error = error
            if attempt < config.MAIL_RETRY_COUNT:
                time.sleep(config.MAIL_RETRY_DELAY_SECONDS)
    raise MailError(f"메일 발송에 {config.MAIL_RETRY_COUNT}번 실패했습니다: {last_error}")
