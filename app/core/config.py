import os, inspect
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

DB_URL = os.getenv("DATABASE_URL", "")


def validate_config() -> dict:
    """Checks that all uppercase module constants are set (not None or empty)."""
    missing = []
    config = {}

    for key, value in list(globals().items()):
        if (
            key.isupper()
            and not key.startswith("_")
            and not inspect.ismodule(value)
            and not callable(value)
        ):
            # Check for None or blank whitespace strings
            if value is None or (isinstance(value, str) and not value.strip()):
                missing.append(key)
            else:
                config[key] = value

    if missing:
        raise EnvironmentError(
            f"Missing required environment configuration: {', '.join(missing)}"
        )

    return config


# Automatically validate when config.py is imported
settings = validate_config()


@dataclass
class MailSettings:
    host: str
    user: str
    password: str = field(repr=False)
    to: str


def mail_settings() -> MailSettings:
    """Read only when an email is sent, so everything else works without them."""
    user, password = os.getenv("MAIL_USER"), os.getenv("MAIL_PASSWORD")
    if not user or not password:
        raise ValueError("Set MAIL_USER and MAIL_PASSWORD in .env to send email")
    return MailSettings(
        host=os.getenv("MAIL_HOST") or "smtp.gmail.com",
        user=user,
        password=password,
        to=os.getenv("MAIL_TO") or user,
    )


def sync_folder() -> Path | None:
    """None when this device does not share its data."""
    folder = os.getenv("SYNC_FOLDER")
    return Path(folder).expanduser() if folder else None


@dataclass
class SyncthingSettings:
    url: str
    api_key: str = field(repr=False)


def syncthing_settings() -> SyncthingSettings | None:
    """None when another tool keeps the sync folder up to date."""
    api_key = os.getenv("SYNCTHING_API_KEY")
    if not api_key:
        return None
    return SyncthingSettings(os.getenv("SYNCTHING_URL") or "http://127.0.0.1:8384", api_key)
