from pathlib import Path

from cryptography.fernet import Fernet

from aviapro.config import PROJECT_ROOT


def create_once(path: Path, value: str) -> None:
    try:
        with path.open("x", encoding="ascii", newline="\n") as file:
            file.write(value)
    except FileExistsError:
        pass


def main() -> None:
    local = PROJECT_ROOT / ".local"
    local.mkdir(exist_ok=True)
    create_once(local / "pii-key", Fernet.generate_key().decode("ascii"))
    create_once(
        PROJECT_ROOT / ".env",
        "AVIAPRO_TELEGRAM_TOKEN=\n"
        "AVIAPRO_SMTP_HOST=\n"
        "AVIAPRO_SMTP_PORT=587\n"
        "AVIAPRO_SMTP_FROM=\n"
        "AVIAPRO_SMTP_USER=\n"
        "AVIAPRO_SMTP_PASSWORD=\n"
        "AVIAPRO_SMTP_SECURITY=starttls\n"
        "AVIAPRO_SMS_API_ID=\n"
        "AVIAPRO_SMS_FROM=\n",
    )


if __name__ == "__main__":
    main()
