"""Bounded live chat in memory, with explicit bot/owner sending identities."""
import asyncio
from collections import deque
from datetime import datetime, timezone
import time
import uuid

from .chat_audit import parse_line, unescape_tag
from .errors import InputError, UserError


class ChatConsole:
    def __init__(self, config, events, identity, *, clock=time.monotonic, capacity=300, store=None, unban_events=None):
        self.config, self.events = config, events
        self.store,self.unban_events=store,unban_events
        self.bot_login = identity.get("login") or "bot"
        self.owner_configured = bool(config.channel_token) or self.bot_login.casefold() == config.channel
        self.bot = None
        self.clock, self.next_send = clock, 0
        self.lock = asyncio.Lock()
        self.capacity = capacity
        self.messages = deque(maxlen=capacity)
        self.changes = deque(maxlen=1000)
        self.deleted_ids = deque(maxlen=1000)
        self.sequence = 0
        self.stream = uuid.uuid4().hex

    def attach(self, bot):
        self.bot = bot

    def publish(self, operation, **payload):
        self.sequence += 1
        self.changes.append({"seq": self.sequence, "op": operation, **payload})

    def add(self, login, text, *, message_id=None, display=None, badges="", kind="message"):
        key = "twitch:" + message_id if message_id else "local:" + uuid.uuid4().hex
        if any(row["id"] == key for row in self.messages):
            return
        deleted = key in self.deleted_ids
        row = {"id": key, "time": datetime.now(timezone.utc).isoformat(),
               "login": login, "display": display or login, "text": "Сообщение удалено" if deleted else text,
               "role": "owner" if login.casefold() == self.config.channel else
                       "bot" if login.casefold() == self.bot_login.casefold() else
                       "moderator" if "moderator/" in badges else "viewer",
               "kind": kind, "deleted": deleted}
        self.messages.append(row)
        self.publish("message", message=dict(row))

    def ingest(self, data):
        if not isinstance(data, str):
            return
        for line in data.split("\r\n"):
            # Only allowlisted IRC messages become visible; raw auth frames are never kept.
            moderation = parse_line(line)
            if moderation and moderation[1].lower() == "#" + self.config.channel:
                command, _, target, tags = moderation
                if command == "CLEARCHAT" and not target:
                    self.messages.clear()
                    self.publish("clear")
                    self.add("Twitch", "Чат очищен", kind="system")
                    continue
                message_id = tags.get("target-msg-id")
                if command == "CLEARMSG" and message_id:
                    self.deleted_ids.append("twitch:" + message_id)
                affected = []
                for row in self.messages:
                    matches = row["id"] == "twitch:" + message_id if command == "CLEARMSG" and message_id else (
                        command == "CLEARCHAT" and row["login"].casefold() == target.casefold())
                    if matches and not row["deleted"]:
                        row["deleted"] = True
                        row["text"] = "Сообщение удалено"
                        affected.append(row["id"])
                if affected:
                    self.publish("delete", ids=affected)
                continue
            tags, remaining = {}, line
            if remaining.startswith("@"):
                raw, separator, remaining = remaining[1:].partition(" ")
                if not separator:
                    continue
                tags = {key: unescape_tag(value) for key, _, value in
                        (item.partition("=") for item in raw.split(";"))}
            if not remaining.startswith(":"):
                continue
            prefix, _, rest = remaining[1:].partition(" ")
            head, separator, content = rest.partition(" :")
            parts = head.split()
            if len(parts) != 2 or parts[1].lower() != "#" + self.config.channel or not separator:
                continue
            if parts[0] == "PRIVMSG" and "!" in prefix:
                login = prefix.split("!", 1)[0]
                self.add(login, content, message_id=tags.get("id"),
                         display=tags.get("display-name"), badges=tags.get("badges", ""))
            elif parts[0] == "NOTICE" and prefix == "tmi.twitch.tv":
                self.add("Twitch", content, kind="system")

    def echo(self, message):
        if message.channel and message.channel.name.casefold() == self.config.channel:
            self.add(self.bot_login, message.content)

    def snapshot(self, *, after=0, stream=""):
        reset = stream != self.stream or after > self.sequence or (
            self.changes and after < self.changes[0]["seq"] - 1)
        return {"channel": self.config.channel, "stream": self.stream,
                "cursor": self.sequence, "reset": bool(reset),
                "messages": list(self.messages) if reset else [],
                "events": [] if reset else [dict(item) for item in self.changes if item["seq"] > after],
                "connected": bool(self.bot and self.bot.chat_connected),
                "bot_login": self.bot_login, "owner_configured": self.owner_configured,
                "capacity": self.capacity}

    async def send(self, text, sender, *, action=False):
        if not isinstance(sender, str) or sender not in {"bot", "owner"}:
            raise InputError("Выберите отправителя: бот или владелец канала")
        if type(action) is not bool or (action and sender != "bot"):
            raise InputError("Действие /me доступно только от бота")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 450:
            raise InputError("Сообщение: от 1 до 450 символов")
        if any(ord(char) < 32 or ord(char) == 127 for char in text):
            raise InputError("Сообщение должно быть одной строкой")
        text = text.strip()
        if action and text.startswith("/"):
            raise InputError("Текст действия не может быть слэш-командой")
        if text.startswith("."):
            raise InputError("Используйте / для слэш-команд")
        async with self.lock:
            if self.clock() < self.next_send:
                raise InputError("Подождите 2 секунды между сообщениями")
            if text.startswith("/"):
                self.next_send = self.clock() + 2
                try:
                    status = await self.events.execute_slash(text, sender)
                except UserError:
                    raise
                except Exception:
                    raise UserError("Выполнение не подтверждено. Проверьте состояние канала перед повтором.") from None
                parts=text.split()
                if self.store is not None and parts[0].lower() in {'/unban','/untimeout'} and not (self.unban_events and self.unban_events.connected):
                    actor=self.bot_login if sender=='bot' else self.config.channel
                    actor_id=getattr(self.events,'bot_id','') if sender=='bot' else getattr(self.events,'channel_id','')
                    target=parts[1].lstrip('@').casefold()
                    self.store.record_audit(actor_id=str(actor_id or ''),actor_name=actor,source='panel',
                        action='Разбан зрителя' if parts[0].lower()=='/unban' else 'Снятие таймаута',target=target,
                        details={'Канал':self.config.channel,'Зритель':target,'Команда':parts[0].lower()})
                self.add("Twitch", status, kind="system")
                return {"sender": self.bot_login if sender == "bot" else self.config.channel, "status": status}
            if sender == "bot":
                channel = self.bot.get_channel(self.config.channel) if self.bot and self.bot.chat_connected else None
                if channel is None:
                    raise UserError("Бот не подключён к чату. Дождитесь подключения.")
                self.next_send = self.clock() + 2
                try:
                    if action:
                        await channel.send_me(text)
                    else:
                        await channel.send(text)
                except Exception:
                    raise UserError("Отправка не подтверждена. Проверьте чат перед повтором.") from None
                # TwitchIO emits its own echo; do not insert a duplicate here.
                return {"sender": self.bot_login, "status": "Передано в Twitch"}
            if not self.owner_configured:
                raise UserError("Подключите TWITCH_CHANNEL_TOKEN владельца с правом user:write:chat.")
            self.next_send = self.clock() + 2
            try:
                message_id = await self.events.send_owner_message(text)
            except UserError as exc:
                raise UserError(str(exc) + " Проверьте TWITCH_CHANNEL_TOKEN и право user:write:chat.") from None
            except Exception:
                raise UserError("Отправка владельцем не подтверждена. Проверьте чат перед повтором.") from None
            self.add(self.config.channel, text, message_id=message_id)
            return {"sender": self.config.channel, "status": "Отправлено"}
