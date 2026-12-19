"""Chat pins via the bot's Helix session."""
import asyncio

from .errors import InputError, UserError


def validate_text(text):
    if not isinstance(text,str) or not 1<=len(text.strip())<=450 or any(ord(c)<32 or ord(c)==127 for c in text) or text.strip().startswith(('!','/','.')):
        raise InputError('Укажите обычный текст до 450 символов')
    return text.strip()


class ChatPin:
    def __init__(self, api):
        self.api = api
        self.lock = asyncio.Lock()

    async def _pins(self, method, **query):
        if "moderator:manage:chat_messages" not in self.api.bot_scopes:
            if method != "GET" or "moderator:read:chat_messages" not in self.api.bot_scopes:
                raise UserError("Токену бота нужен scope moderator:manage:chat_messages")
        params = {"broadcaster_id": await self.api.channel(), "moderator_id": self.api.bot_id, **query}
        return await self.api.request(method, "/chat/pins", params=params)

    async def current(self):
        result = await self._pins("GET")
        rows = result.get("data") if isinstance(result, dict) else None
        if not isinstance(rows, list) or (rows and not isinstance(rows[0], dict)):
            raise UserError("Twitch не вернул данные о закреплении")
        if not rows:
            return None
        if not isinstance(rows[0].get("message_id"), str) or not rows[0]["message_id"]:
            raise UserError("Twitch не вернул ID закреплённого сообщения")
        return rows[0]["message_id"]

    async def _current_id(self):
        message_id = await self.current()
        if not message_id:
            raise UserError("В чате нет закреплённого сообщения")
        return message_id

    async def _verify(self, message_id):
        if await self.current() != message_id:
            raise UserError("Twitch не подтвердил закрепление сообщения")

    async def send_and_pin(self, text):
        text = validate_text(text)
        async with self.lock:
            message_id = await self.api.send_bot_message(text, pin=True)
            try:
                await self._verify(message_id)
            except UserError as error:
                raise UserError(f"Сообщение отправлено (ID {message_id}). {error}") from error
            return message_id

    async def pin_existing(self, message_id):
        async with self.lock:
            await self._pins("PUT", message_id=message_id)
            await self._verify(message_id)

    async def change_duration(self, seconds):
        async with self.lock:
            await self._pins("PATCH", message_id=await self._current_id(), duration_seconds=seconds)

    async def unpin(self):
        async with self.lock:
            await self._pins("DELETE", message_id=await self._current_id())
