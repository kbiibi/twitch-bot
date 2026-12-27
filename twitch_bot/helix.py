"""Official Helix operations; missing optional permissions never block chat startup."""
import re
import aiohttp
from . import automod, automod_gql
from .errors import UserError, InputError
from .events import duration_seconds
from .igdb import IGDB

AUTOMOD_SCOPE = "moderator:manage:automod_settings"
BLOCKED_TERMS_SCOPE = "moderator:manage:blocked_terms"


class Helix:
    def __init__(self, config, session, identity):
        self.config, self.session = config, session
        self.igdb = IGDB(config, session)
        self.bot_id = identity["user_id"]
        self.bot_scopes = set(identity.get("scopes", []))
        self.channel_id = None
        self.base_url = "https://api.twitch.tv/helix"
        self.channel_token = config.channel_token
        self.channel_validated = False

    async def request(self, method, path, *, body=None, params=None, token=None):
        try:
            async with self.session.request(method, self.base_url + path, json=body, params=params,
                headers={"Client-Id": self.config.client_id,
                         "Authorization": "Bearer " + (token or self.config.bot_token)}) as response:
                if response.status >= 400:
                    messages = {400: "Twitch отклонил параметры запроса или текущее состояние канала.",
                                401: "Токен Twitch истёк или недействителен.",
                                403: "Twitch запретил действие: проверьте scopes, роль и доступность функции каналу.",
                                429: "Лимит Twitch API; повторите позднее."}
                    raise UserError(messages.get(response.status, "Ошибка Twitch API; проверьте панель перед повтором."))
                if response.status == 204:
                    return {}
                return await response.json()
        except (aiohttp.ClientError, TimeoutError):
            raise UserError("Нет ответа Twitch. Проверьте панель перед повтором действия.") from None

    async def channel(self):
        if self.channel_id is None:
            data = await self.request("GET", "/users", params={"login": self.config.channel})
            if not data.get("data"):
                raise UserError("Канал Twitch не найден")
            self.channel_id = data["data"][0]["id"]
        return self.channel_id

    async def owner_access(self, scope):
        channel_id = await self.channel()
        token = self.channel_token or self.config.bot_token
        if self.channel_token:
            if not self.channel_validated:
                try:
                    async with self.session.get("https://id.twitch.tv/oauth2/validate",
                        headers={"Authorization": "OAuth " + token}) as response:
                        if response.status != 200:
                            raise UserError("Разрешение владельца канала недействительно или истекло.",
                                hint="Получите новый TWITCH_CHANNEL_TOKEN владельца канала для этого Client ID и перезапустите бота.")
                        identity = await response.json()
                except (aiohttp.ClientError, TimeoutError):
                    raise UserError("Не удалось проверить токен владельца канала") from None
                if identity.get("client_id") != self.config.client_id or identity.get("user_id") != channel_id:
                    raise UserError("Подключён аккаунт другого канала или приложения.",
                        hint="TWITCH_CHANNEL_TOKEN должен принадлежать владельцу TWITCH_CHANNEL и тому же TWITCH_CLIENT_ID.")
                self.channel_scopes = set(identity.get("scopes", []))
                self.channel_validated = True
            scopes = self.channel_scopes
        else:
            if self.bot_id != channel_id:
                raise UserError("Twitch требует разрешение владельца канала. Попросите стримера подключить свой аккаунт по инструкции в README.",
                    hint="Добавьте в .env TWITCH_CHANNEL_TOKEN владельца канала со scope " + scope + ". Токен модератора не заменяет токен стримера. Перезапустите бота.")
            scopes = self.bot_scopes
        if scope not in scopes:
            raise UserError("Разрешение владельца канала не включает управление этой функцией.",
                hint="Повторно авторизуйте владельца канала со scope " + scope + "; обновите токен и перезапустите бота.")
        return channel_id, token

    async def execute_slash(self, text, sender):
        from .slash_commands import execute
        return await execute(self, text, sender)

    async def send_bot_message(self, text, *, pin=False):
        if "user:write:chat" not in self.bot_scopes:
            raise UserError("Токену бота нужен scope user:write:chat")
        if pin and "moderator:manage:chat_messages" not in self.bot_scopes:
            raise UserError("Для закрепления нужен scope moderator:manage:chat_messages")
        body = {"broadcaster_id": await self.channel(), "sender_id": self.bot_id, "message": text}
        if pin:
            body["pin"] = True
        result = await self.request("POST", "/chat/messages", body=body)
        rows = result.get("data", [])
        if not rows or rows[0].get("is_sent") is not True or not isinstance(rows[0].get("message_id"), str) or not rows[0]["message_id"]:
            raise UserError("Twitch не подтвердил отправку сообщения бота")
        return rows[0]["message_id"]

    async def send_owner_message(self, text):
        channel, token = await self.owner_access("user:write:chat")
        result = await self.request("POST", "/chat/messages", token=token,
            body={"broadcaster_id": channel, "sender_id": channel, "message": text})
        sent = result.get("data", [])
        if (not sent or sent[0].get("is_sent") is not True
                or not isinstance(sent[0].get("message_id"), str) or not sent[0]["message_id"]):
            raise UserError("Twitch не подтвердил отправку сообщения владельца.")
        return sent[0]["message_id"]

    async def create(self, kind, title, outcomes, *, duration=None):
        duration = duration_seconds(duration if duration is not None else (60 if kind == 'polls' else 120),
                                    prediction=kind == 'predictions')
        channel, token = await self.owner_access("channel:manage:" + kind)
        body = {"broadcaster_id": channel, "title": title}
        if kind == "polls":
            body.update(choices=[{"title": x} for x in outcomes], duration=duration)
        else:
            body.update(outcomes=[{"title": x} for x in outcomes], prediction_window=duration)
        return await self.request("POST", "/" + kind, body=body, token=token)

    async def moderator_access(self, scope):
        if scope in self.bot_scopes:
            channel, token, moderator = await self.channel(), self.config.bot_token, self.bot_id
        elif self.channel_token:
            channel, token = await self.owner_access(scope)
            moderator = channel
        else:
            raise UserError("Для этой команды токену бота нужен scope " + scope,
                            hint="Повторно авторизуйте TWITCH_BOT_TOKEN с " + scope +
                                 "; аккаунт бота должен быть модератором канала. Перезапустите бота.")
        return channel, token, moderator

    async def add_blocked_term(self, text):
        text = text.strip()
        if not 2 <= len(text) <= 500 or any(char in text for char in "\r\n\x00"):
            raise InputError("Слово или фраза — от 2 до 500 символов без переносов строк")
        channel, token, moderator = await self.moderator_access(BLOCKED_TERMS_SCOPE)
        result = await self.request("POST", "/moderation/blocked_terms",
            params={"broadcaster_id":channel,"moderator_id":moderator},
            body={"text":text}, token=token)
        terms = result.get("data", [])
        if not any(item.get("id") and isinstance(item.get("text"), str) and
                   item["text"].casefold() == text.casefold() for item in terms):
            raise UserError("Twitch не подтвердил добавление слова. Проверьте список блокируемых слов перед повтором.")
        return text

    def allowed_terms_help(self):
        # Helix exposes blocked terms only, not the channel's allowed-terms list.
        return ("Слово не добавлено: публичный Twitch API не поддерживает список разрешённых слов. "
                "Добавьте его вручную в настройках модерации: "
                f"https://dashboard.twitch.tv/u/{self.config.channel}/settings/moderation")

    async def set_automod(self, enabled):
        channel, token, moderator = await self.moderator_access(AUTOMOD_SCOPE)
        level = 1 if enabled else 0
        result = await self.request("PUT", "/moderation/automod/settings",
            params={"broadcaster_id":channel,"moderator_id":moderator},
            body={"overall_level":level}, token=token)
        settings = result.get("data", [])
        if not settings or settings[0].get("overall_level") != level:
            raise UserError("Twitch не подтвердил изменение AutoMod. Проверьте настройки канала перед повтором.")
        return level

    async def set_automod_filter(self, field, level):
        if field not in automod.HELIX_FIELDS + automod.GQL_FIELDS or type(level) is not int or not 0 <= level <= 4:
            raise InputError("Неверный фильтр или уровень AutoMod")
        if field in automod.GQL_FIELDS and (self.config.gql_client_id or self.config.gql_token):
            if not self.config.gql_client_id or not self.config.gql_token:
                raise UserError("Для отдельного доступа укажите TWITCH_GQL_CLIENT_ID и TWITCH_GQL_TOKEN вместе.")
            # Resolve the channel with Helix. Never send separate GQL credentials to Helix.
            return await automod_gql.set_level(
                self.session, self.config.gql_client_id, self.config.gql_token,
                await self.channel(), field, level,
            )
        channel, token, moderator = await self.moderator_access(AUTOMOD_SCOPE)
        params = {"broadcaster_id": channel, "moderator_id": moderator}
        path = "/moderation/automod/settings"
        if field in automod.GQL_FIELDS:
            try:
                return await automod_gql.set_level(self.session, self.config.client_id, token, channel, field, level)
            except automod_gql.AccessDenied as error:
                # Diagnose with the same identity. Never retry the mutation or switch accounts.
                try:
                    settings = await self.request("GET", path, params=params, token=token)
                    automod.levels(settings)
                except UserError:
                    diagnostic = "Проверить чтение через Helix не удалось."
                else:
                    diagnostic = "Чтение AutoMod через Helix работает с тем же токеном."
                raise UserError(f"{error} {diagnostic} Проверьте настройку в панели Twitch.") from None
        # Twitch resets omitted individual levels to zero. Never send overall_level here.
        current = await self.request("GET", path, params=params, token=token)
        body = automod.levels(current)
        body[field] = level
        result = await self.request("PUT", path, params=params, token=token, body=body)
        if automod.levels(result) != body:
            raise UserError("Twitch не подтвердил изменение фильтров AutoMod. Проверьте настройки канала.")

    async def current(self, kind, token, channel, statuses):
        data = await self.request("GET", "/" + kind,
            params={"broadcaster_id": channel, "first": "20"}, token=token)
        return next((item for item in data["data"] if item["status"] in statuses), None)

    async def end_poll(self):
        channel, token = await self.owner_access("channel:manage:polls")
        poll = await self.current("polls", token, channel, {"ACTIVE"})
        if not poll:
            raise InputError("Активных опросов нет")
        await self.request("PATCH", "/polls", token=token,
            body={"broadcaster_id": channel, "id": poll["id"], "status": "TERMINATED"})

    async def lock_prediction(self):
        channel, token = await self.owner_access("channel:manage:predictions")
        prediction = await self.current("predictions", token, channel, {"ACTIVE"})
        if not prediction:
            raise InputError("Нет прогноза с открытым приёмом ставок")
        result = await self.request("PATCH", "/predictions", token=token,
            body={"broadcaster_id": channel, "id": prediction["id"], "status": "LOCKED"})
        if not any(row.get("id") == prediction["id"] and row.get("status") == "LOCKED"
                   for row in result.get("data", [])):
            raise UserError("Twitch не подтвердил закрытие ставок. Проверьте прогноз перед повтором.")

    async def get_prediction(self, prediction_id):
        from .deck_predictions import identifier
        if not identifier(prediction_id):raise InputError('Неверный ID прогноза')
        channel, token = await self.owner_access('channel:manage:predictions')
        result = await self.request('GET', '/predictions', token=token,
            params={'broadcaster_id':channel, 'id':prediction_id})
        row = next((item for item in result.get('data', []) if item.get('id') == prediction_id), None)
        if row is None:raise InputError('Этот прогноз больше не доступен на Twitch. Обновите панель.')
        return row

    async def manage_prediction(self, prediction_id, action, outcome_id=None):
        from .deck_predictions import prediction_state
        if not isinstance(action, str) or action not in {'lock','resolve','cancel'}:raise InputError('Неизвестное действие прогноза')
        current = prediction_state(await self.get_prediction(prediction_id))
        if current['status'] not in {'ACTIVE','LOCKED'}:
            raise InputError('Этот прогноз уже завершён. Обновите панель.')
        if action == 'resolve' and outcome_id not in {item['id'] for item in current['outcomes']}:
            raise InputError('Выберите вариант этого прогноза')
        if action == 'lock' and current['status'] == 'LOCKED':return current
        channel, token = await self.owner_access('channel:manage:predictions')
        async def update(status, **extra):
            result = await self.request('PATCH', '/predictions', token=token,
                body={'broadcaster_id':channel, 'id':prediction_id, 'status':status, **extra})
            row = next((item for item in result.get('data', []) if item.get('id') == prediction_id and item.get('status') == status), None)
            if row is None:raise UserError('Twitch не подтвердил изменение прогноза. Проверьте его перед повтором.')
            return prediction_state(row)
        if action == 'lock':return await update('LOCKED')
        if action == 'cancel':return await update('CANCELED')
        if current['status'] == 'ACTIVE':await update('LOCKED')
        return await update('RESOLVED', winning_outcome_id=outcome_id)

    async def winner(self, number):
        channel, token = await self.owner_access("channel:manage:predictions")
        prediction = await self.current("predictions", token, channel, {"ACTIVE", "LOCKED"})
        if not prediction:
            raise InputError("Незавершённого прогноза нет")
        if not 1 <= number <= len(prediction["outcomes"]):
            raise InputError("Номер варианта должен быть от 1 до " + str(len(prediction["outcomes"])))
        body = {"broadcaster_id": channel, "id": prediction["id"]}
        if prediction["status"] == "ACTIVE":
            await self.request("PATCH", "/predictions", token=token, body={**body, "status": "LOCKED"})
        outcome = prediction["outcomes"][number - 1]
        await self.request("PATCH", "/predictions", token=token,
            body={**body, "status": "RESOLVED", "winning_outcome_id": outcome["id"]})
        return outcome["title"]

    async def cancel_prediction(self):
        channel, token = await self.owner_access("channel:manage:predictions")
        prediction = await self.current("predictions", token, channel, {"ACTIVE", "LOCKED"})
        if not prediction:
            raise InputError("Незавершённого прогноза нет")
        await self.request("PATCH", "/predictions", token=token,
            body={"broadcaster_id":channel,"id":prediction["id"],"status":"CANCELED"})

    async def get_title(self):
        result = await self.request("GET", "/channels", params={"broadcaster_id": await self.channel()})
        rows = result.get("data", [])
        if not rows or not isinstance(rows[0].get("title"), str):
            raise UserError("Twitch не вернул название стрима")
        return rows[0]["title"]

    async def set_title(self, title):
        title = title.strip()
        if not 1 <= len(title) <= 140 or any(char in title for char in "\r\n\x00"):
            raise InputError("Название должно содержать 1–140 символов без переносов строк")
        channel, token = await self.owner_access("channel:manage:broadcast")
        await self.request("PATCH", "/channels", params={"broadcaster_id":channel},
                           body={"title":title}, token=token)
        return title

    async def set_category(self, query):
        query = query.strip()
        if not 1 <= len(query) <= 100 or any(char in query for char in "\r\n\x00"):
            raise InputError("Укажите название игры/категории: !g Just Chatting (до 100 символов)")
        channel, token = await self.owner_access("channel:manage:broadcast")
        query = " ".join(query.split())
        chosen, year = await self._resolve_category(query, token)
        await self.request("PATCH", "/channels", params={"broadcaster_id": channel},
                           body={"game_id": chosen["id"]}, token=token)
        if year is not None and not chosen["name"].endswith(f"({year})"):
            return f"{chosen['name']} ({year})"
        return chosen["name"]

    async def _resolve_category(self, query, token):
        # Parentheses always specify a release. A bare number may belong to a
        # literal Twitch title, for example "Battlefield 2042".
        release = re.fullmatch(r"(.+?) ?\(([0-9]{4})\)", query)
        if not release:
            release = re.fullmatch(r"(.+) ([0-9]{4})", query)
            if not release:
                return await self._category_by_name(query, token), None
            literal = await self.request("GET", "/games", params={"name": query}, token=token)
            matches = [game for game in literal["data"] if game["name"].casefold() == query.casefold()]
            if len(matches) == 1:
                return matches[0], None
        title, year = release.groups()
        return await self._category_by_year(title, int(year), token), int(year)

    async def _category_by_year(self, title, year, token):
        # Get Games by name can omit homonyms. Search exposes additional Twitch IDs.
        games = await self.request("GET", "/games", params={"name": title}, token=token)
        search = await self.request("GET", "/search/categories", params={"query": title, "first": "100"}, token=token)
        names = {title.casefold(), f"{title} ({year})".casefold()}

        def relevant(game):
            return " ".join(game["name"].split()).casefold() in names

        candidates = {game["id"]: game for game in games["data"] if relevant(game)}
        missing = {row["id"] for row in search["data"] if relevant(row) and row["id"] not in candidates}
        if missing:
            # Search Categories does not include igdb_id. Resolve these in one batch.
            details = await self.request("GET", "/games", params=[("id", i) for i in sorted(missing)], token=token)
            candidates.update({g["id"]: g for g in details["data"] if g["id"] in missing and relevant(g)})
        linked = {}
        for game in candidates.values():
            igdb_id = str(game.get("igdb_id", ""))
            if re.fullmatch(r"[1-9][0-9]{0,18}", igdb_id):
                linked[game["id"]] = int(igdb_id)
        years = await self.igdb.release_years(set(linked.values()))
        matches = [candidates[key] for key, igdb_id in linked.items() if years.get(igdb_id) == year]
        if len(matches) != 1:
            raise InputError(f"Не удалось однозначно определить игру с годом выпуска {year} в IGDB.")
        return matches[0]

    async def _category_by_name(self, query, token):
        # Two different releases share the name Among Us. Prefer Innersloth's 2018 game.
        preferred_id = "510218" if query.casefold() == "among us" else None
        params = {"id": preferred_id} if preferred_id else {"name": query}
        games = await self.request("GET", "/games", params=params, token=token)

        def matches(item):
            if preferred_id:
                return item["id"] == preferred_id
            return " ".join(item["name"].split()).casefold() == query.casefold()

        exact = [item for item in games.get("data", []) if matches(item)]
        if not exact:
            result = await self.request("GET", "/search/categories",
                                        params={"query": query, "first": "100"}, token=token)
            categories = result.get("data", [])
            exact = [item for item in categories if matches(item)]
            if not exact and not preferred_id and len(categories) == 1 and not result.get("pagination", {}).get("cursor"):
                exact = categories
            if not categories or (preferred_id and not exact):
                raise InputError("Категория не найдена. Проверьте название игры в Twitch.")
        if len(exact) != 1:
            raise InputError("Найдено несколько категорий. Укажите точное название игры.")
        return exact[0]
