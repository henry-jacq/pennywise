import os, inspect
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
