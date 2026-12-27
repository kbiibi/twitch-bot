"""Look up first release years using only numeric IGDB IDs supplied by Helix."""
import time
from datetime import datetime, timezone

import aiohttp

from .errors import UserError

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
GAMES_URL = "https://api.igdb.com/v4/games"


class IGDB:
    def __init__(self, config, session):
        self.config = config
        self.session = session
        self._token = None
        self._expires = 0

    async def _app_token(self):
        if self._token and time.monotonic() < self._expires:
            return self._token
        if not self.config.client_secret:
            raise UserError("Проверка года выпуска через IGDB не настроена.",
                            hint="Добавьте TWITCH_CLIENT_SECRET для TWITCH_CLIENT_ID в .env и перезапустите бота.")
        form = {"client_id": self.config.client_id, "client_secret": self.config.client_secret,
                "grant_type": "client_credentials"}
        async with self.session.post(TOKEN_URL, data=form, allow_redirects=False) as response:
            if response.status != 200:
                raise UserError("Не удалось получить токен приложения для IGDB.",
                                hint=f"Twitch OAuth HTTP {response.status}. Проверьте TWITCH_CLIENT_ID и TWITCH_CLIENT_SECRET.")
            data = await response.json()
        if not isinstance(data, dict) or not isinstance(data.get("access_token"), str) or not data["access_token"]:
            raise UserError("Twitch не вернул токен приложения для IGDB.")
        ttl = data.get("expires_in")
        self._expires = time.monotonic() + (max(0, ttl - 60) if type(ttl) is int else 0)
        self._token = data["access_token"]
        return self._token

    async def release_years(self, ids):
        if not ids:
            return {}
        query = "fields id,first_release_date; where id = (" + ",".join(map(str, sorted(ids))) + "); limit 500;"
        try:
            for attempt in range(2):
                headers = {"Client-ID": self.config.client_id,
                           "Authorization": "Bearer " + await self._app_token()}
                async with self.session.post(GAMES_URL, data=query, headers=headers, allow_redirects=False) as response:
                    if response.status == 401 and not attempt:
                        self._token = None
                        continue
                    if response.status != 200:
                        raise UserError(f"Не удалось проверить год выпуска в IGDB (HTTP {response.status}).")
                    rows = await response.json()
                    break
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise UserError("Не удалось получить данные IGDB для проверки года выпуска.") from None
        if not isinstance(rows, list):
            raise UserError("Некорректный ответ IGDB.")
        years = {}
        for row in rows:
            if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] not in ids:
                continue
            timestamp = row.get("first_release_date")
            if type(timestamp) is int:
                try:
                    years[row["id"]] = datetime.fromtimestamp(timestamp, timezone.utc).year
                except (ValueError, OverflowError, OSError):
                    continue
        return years
