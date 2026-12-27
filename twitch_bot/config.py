from dataclasses import dataclass, field
from pathlib import Path
import os
import re

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    client_id: str
    bot_token: str = field(repr=False)
    channel: str
    log_level: str = "INFO"
    database: Path = Path("data/bot.sqlite3")
    channel_token: str = field(default="", repr=False)

    gql_client_id: str = ""
    gql_token: str = field(default="", repr=False)

    client_secret: str = field(default="", repr=False)

    @classmethod
    def load(cls):
        # Do not overwrite externally supplied bindings or log token values.
        load_dotenv(ROOT / ".env", override=False)
        required = ("TWITCH_CLIENT_ID", "TWITCH_BOT_TOKEN", "TWITCH_CHANNEL")
        missing = [name for name in required if not os.getenv(name, "").strip()]
        if missing:
            raise ValueError("Заполните .env: " + ", ".join(missing))
        token = os.environ["TWITCH_BOT_TOKEN"].strip().removeprefix("oauth:").strip()
        if not token:
            raise ValueError("TWITCH_BOT_TOKEN не должен быть пустым")
        channel = os.environ["TWITCH_CHANNEL"].strip().lstrip("#").lower()
        if not re.fullmatch(r"[a-z0-9_]{1,25}", channel):
            raise ValueError("Некорректный TWITCH_CHANNEL: укажите логин канала")
        level = (os.getenv("LOG_LEVEL") or "INFO").upper()
        if level not in {"INFO", "WARNING", "ERROR"}:
            raise ValueError("LOG_LEVEL: INFO, WARNING или ERROR")
        database = Path(os.getenv("DATABASE_PATH") or "data/bot.sqlite3").expanduser()
        if not database.is_absolute():
            database = ROOT / database
        gql_token = os.getenv("TWITCH_GQL_TOKEN", "").strip()
        if gql_token.lower().startswith(("oauth ", "oauth:")):
            gql_token = gql_token[6:].strip()
        return cls(os.environ["TWITCH_CLIENT_ID"].strip(), token, channel, level, database,
                   os.getenv("TWITCH_CHANNEL_TOKEN", "").strip().removeprefix("oauth:").strip(),
                   gql_client_id=os.getenv("TWITCH_GQL_CLIENT_ID", "").strip(), gql_token=gql_token,
                   client_secret=os.getenv("TWITCH_CLIENT_SECRET", "").strip())
