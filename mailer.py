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


class MailAuthError(MailError):
    """Naver가 아이디나 비밀번호를 거부했을 때 냅니다. 다시 시도해도 해결되지 않습니다."""


def _require_settings():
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
    return config.NAVER_USER.strip().split("@")[0]


def verify_login():
    """메일을 보내지 않고 SMTP 로그인만 확인합니다.

    감시를 시작하기 전에 불러서, 예매가 열린 뒤에야 비밀번호 문제를 알게 되는 일을 막습니다.
    """
    user = _require_settings()
    try:
        with smtplib.SMTP_SSL(
            config.SMTP_HOST, config.SMTP_PORT, timeout=config.REQUEST_TIMEOUT_SECONDS
        ) as smtp:
            smtp.login(user, config.NAVER_APP_PASSWORD)
    except smtplib.SMTPAuthenticationError as error:
        raise MailAuthError(f"Naver가 로그인을 거부했습니다: {error}") from error
    except (smtplib.SMTPException, OSError) as error:
        raise MailError(f"SMTP 서버에 연결하지 못했습니다: {error}") from error


def send_email(subject, body):
    """자기 Naver 계정에서 MAIL_TO로 메일을 보냅니다. 실패하면 몇 번 다시 시도합니다."""
    user = _require_settings()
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
