"""Literal word rules and official Twitch ban/timeout requests."""
import re
import shlex
import unicodedata
import aiohttp
from .errors import UserError, InputError

SCOPE = "moderator:manage:banned_users"
MAX_TIMEOUT = 1209600


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def definition(arguments):
    try:
        parts = shlex.split(arguments)
    except ValueError:
        raise InputError("Проверьте кавычки. Пример: !банс слово 10m") from None
    if not parts:
        raise InputError('Формат: !банс слово [срок]; по умолчанию 10 минут. Пример: !банс "фраза" 1h')
    duration = 600
    if len(parts) >= 2:
        last = parts[-1].casefold()
        match = re.fullmatch(r"([0-9]{1,9})(s|m|h|d|с|м|ч|д)?", last)
        if last in {"бан", "навсегда"}:
            duration = None
            parts.pop()
        elif last == "del":
            duration = "del"
            parts.pop()
        elif match:
            duration = int(match[1]) * {None:1,"s":1,"m":60,"h":3600,"d":86400,"с":1,"м":60,"ч":3600,"д":86400}[match[2]]
            parts.pop()
        else:
            # Multiword phrases must be quoted if no explicit duration is given.
            raise InputError('Формат: !банс "фраза" 10m. Срок: секунды, s/m/h/d или бан.')
    phrase = normalize(" ".join(parts))
    if not 1 <= len(phrase) <= 200:
        raise InputError("Фраза должна содержать 1–200 символов")
    if duration not in (None, "del") and not 1 <= duration <= MAX_TIMEOUT:
        raise InputError("Таймаут Twitch: от 1 секунды до 14 суток. Для постоянного бана явно укажите бан.")
    return phrase, duration


def matches(phrase, content):
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", normalize(content)) is not None


class TwitchModeration:
    def __init__(self, config, session, identity):
        self.config, self.session = config, session
        self.bot_id = identity["user_id"]
        self.enabled = SCOPE in identity.get("scopes", [])
        self.channel_id = None
        self.base_url = "https://api.twitch.tv/helix"

    async def request(self, method, path, *, params=None, body=None):
        try:
            async with self.session.request(method, self.base_url + path, params=params, json=body,
                headers={"Client-Id":self.config.client_id,"Authorization":"Bearer " + self.config.bot_token}) as response:
                if response.status >= 400:
                    messages = {400:"Twitch отклонил наказание: проверьте ID пользователя и его статус.",
                        401:"Токен бота недействителен или истёк.",
                        403:"Twitch запретил наказание. Аккаунт бота должен быть модератором и иметь scope " + SCOPE,
                        429:"Превышен лимит Twitch API; наказание не подтверждено."}
                    raise UserError(messages.get(response.status,"Ошибка Twitch API; наказание не подтверждено."))
                if response.status == 204:
                    return {}
                return await response.json()
        except (aiohttp.ClientError, TimeoutError):
            raise UserError("Нет ответа Twitch; результат наказания не подтверждён. Автоматического повтора нет.") from None

    async def punish(self, user_id, duration):
        if not self.enabled:
            raise UserError("Для автомодерации токену бота нужен scope " + SCOPE)
        if not user_id.isdecimal() or user_id == self.bot_id:
            raise UserError("Нет корректного ID нарушителя или сообщение принадлежит боту; наказание не применено")
        if duration is not None and (type(duration) is not int or not 1 <= duration <= MAX_TIMEOUT):
            raise UserError("Недопустимая длительность таймаута Twitch")
        if self.channel_id is None:
            result = await self.request("GET","/users",params={"login":self.config.channel})
            if not result.get("data"):
                raise UserError("Канал Twitch не найден")
            self.channel_id = result["data"][0]["id"]
        if user_id == self.channel_id:
            raise UserError("Владельца канала нельзя наказать")
        data = {"user_id":user_id,"reason":"Запрещённое слово или фраза"}
        if duration is not None:
            data["duration"] = duration
        await self.request("POST","/moderation/bans", params={"broadcaster_id":self.channel_id,"moderator_id":self.bot_id},body={"data":data})
