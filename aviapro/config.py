from dataclasses import dataclass
from decimal import Decimal
from os import environ
from pathlib import Path

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class MailSettings:
    host: str
    port: int
    sender: str
    username: str | None = None
    password: str | None = None
    security: str = "starttls"


@dataclass(frozen=True)
class SmsSettings:
    api_id: str = ""
    sender: str | None = None
    demo: bool = False


@dataclass(frozen=True)
class Settings:
    database_url: str
    secure_cookies: bool = True
    pii_key: str | None = None
    mail: MailSettings | None = None
    telegram_token: str | None = None
    pdf_font: str | None = None
    sms: SmsSettings | None = None
    delay_threshold_minutes: int = 120
    delay_compensation: Decimal = Decimal("1200.00")
    cancellation_compensation: Decimal = Decimal("1200.00")
    web_dist: Path = PROJECT_ROOT / 'dist'

    @classmethod
    def from_env(cls) -> "Settings":
        values = {**dotenv_values(PROJECT_ROOT / ".env"), **environ}
        database_url = values.get("AVIAPRO_DATABASE_URL")
        if not database_url or not database_url.startswith("postgresql+psycopg://"):
            raise RuntimeError("Укажите строку AVIAPRO_DATABASE_URL для PostgreSQL.")
        local = values.get("AVIAPRO_LOCAL_HTTP") == "1"
        key_file = PROJECT_ROOT / ".local" / "pii-key"
        key = values.get("AVIAPRO_PII_KEY") or None
        if key is None and (local or values.get("AVIAPRO_LOCAL_DATA") == "1") and key_file.is_file():
            key = key_file.read_text(encoding="ascii").strip()

        mail = None
        external = values.get("AVIAPRO_DISABLE_EXTERNAL") != "1"
        host = values.get("AVIAPRO_SMTP_HOST")
        sender = values.get("AVIAPRO_SMTP_FROM")
        if external and host and sender:
            security = values.get("AVIAPRO_SMTP_SECURITY") or "starttls"
            if security not in {"starttls", "tls", "plain"}:
                raise RuntimeError("AVIAPRO_SMTP_SECURITY: укажите starttls, tls или plain.")
            username = values.get("AVIAPRO_SMTP_USER") or None
            password = values.get("AVIAPRO_SMTP_PASSWORD") or None
            if bool(username) != bool(password) or (username and security == "plain"):
                raise RuntimeError("Для учётной записи SMTP укажите логин, пароль и защищённое соединение.")
            mail = MailSettings(
                host=host,
                port=int(values.get("AVIAPRO_SMTP_PORT") or ("465" if security == "tls" else "587")),
                sender=sender,
                username=username,
                password=password,
                security=security,
            )
        api_id = values.get("AVIAPRO_SMS_API_ID") or ""
        sender = values.get("AVIAPRO_SMS_FROM") or None
        demo_sms = values.get("AVIAPRO_SMS_DEMO") == "1"
        sms = SmsSettings("" if demo_sms else api_id, sender, demo_sms) if external and (demo_sms or api_id) else None

        def amount(key):
            value = Decimal(values.get(key) or "1200.00")
            if not value.is_finite() or not 0 <= value <= Decimal("99999999.99"):
                raise RuntimeError(f"Укажите допустимую сумму {key}.")
            return value.quantize(Decimal("0.01"))

        threshold = int(values.get("AVIAPRO_DELAY_THRESHOLD_MINUTES") or "120")
        if threshold < 0:
            raise RuntimeError("Укажите неотрицательный порог задержки в минутах.")
        return cls(
            sms=sms,
            delay_threshold_minutes=threshold,
            delay_compensation=amount("AVIAPRO_DELAY_COMPENSATION_RUB"),
            cancellation_compensation=amount("AVIAPRO_CANCELLATION_COMPENSATION_RUB"),
            database_url=database_url,
            secure_cookies=not local,
            pii_key=key,
            mail=mail,
            telegram_token=(values.get("AVIAPRO_TELEGRAM_TOKEN") or None) if external else None,
            pdf_font=values.get("AVIAPRO_PDF_FONT") or None,
            web_dist=PROJECT_ROOT / (values.get("AVIAPRO_WEB_DIST") or "dist"),
        )
