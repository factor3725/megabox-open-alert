"""Naver SMTP로 알림 메일을 보냅니다."""

import smtplib
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import config


class MailError(Exception):
    """메일 설정이 빠졌거나 발송에 실패했을 때 냅니다."""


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


def _connect_and_login(user):
    smtp = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=config.REQUEST_TIMEOUT_SECONDS)
    try:
        smtp.login(user, config.NAVER_APP_PASSWORD)
    except BaseException:
        _close(smtp)
        raise
    return smtp


def _close(smtp):
    """연결을 닫습니다. 메일이 이미 접수된 뒤라서 여기서 나는 오류는 무시합니다."""
    try:
        smtp.quit()
    except (smtplib.SMTPException, OSError):
        pass


def build_message(subject, body, from_addr, mail_to):
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = from_addr
    message["To"] = mail_to
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain="naver.com")
    message.set_content(body)
    return message


def verify_login():
    """메일을 보내지 않고 SMTP 로그인만 확인합니다.

    예매가 열린 뒤에야 비밀번호 문제를 알게 되는 일을 막으려고 감시 중에 주기적으로 부릅니다.
    """
    user = _require_settings()
    try:
        _close(_connect_and_login(user))
    except smtplib.SMTPAuthenticationError as error:
        raise MailAuthError(f"Naver가 로그인을 거부했습니다: {error}") from error
    except (smtplib.SMTPException, OSError) as error:
        raise MailError(f"SMTP 서버에 연결하지 못했습니다: {error}") from error


def send_email(subject, body):
    """자기 Naver 계정에서 MAIL_TO로 메일을 보냅니다.

    서버가 메일을 접수해야 정상으로 돌아옵니다. 연결 문제는 몇 번 다시 시도하고,
    로그인이 거부되면 다시 시도해도 소용없으므로 바로 MailAuthError를 냅니다.
    """
    user = _require_settings()
    message = build_message(subject, body, f"{user}@naver.com", config.MAIL_TO)

    last_error = None
    for attempt in range(1, config.MAIL_RETRY_COUNT + 1):
        try:
            smtp = _connect_and_login(user)
            try:
                refused = smtp.send_message(message)
            finally:
                _close(smtp)
            if refused:
                raise MailError(f"일부 받는 주소가 거부됐습니다: {', '.join(refused)}")
            return
        except smtplib.SMTPAuthenticationError as error:
            raise MailAuthError(f"Naver가 로그인을 거부했습니다: {error}") from error
        except (smtplib.SMTPException, OSError) as error:
            last_error = error
            if attempt < config.MAIL_RETRY_COUNT:
                time.sleep(config.MAIL_RETRY_DELAY_SECONDS)
    raise MailError(f"메일 발송에 {config.MAIL_RETRY_COUNT}번 실패했습니다: {last_error}")
