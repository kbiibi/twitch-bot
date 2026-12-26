import logging
from collections.abc import Mapping
from pathlib import Path
import traceback
import uuid
from twitchio.ext import commands
from .errors import AutoModError, UserError, InputError
from .chat_audit import ChatModerationObserver

log = logging.getLogger(__name__)


def error_reference(exc, stage):
    """Keep source locations; exclude exception values, source text and frame locals."""
    reference = uuid.uuid4().hex[:8]
    locations = " -> ".join(
        f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
        for frame in traceback.extract_tb(exc.__traceback__))
    log.error("Ошибка %s [%s] %s: %s", stage, reference, type(exc).__name__, locations)
    return reference


def can_manage_channel(message, channel):
    author = message.author
    if (getattr(author, "name", "") or "").casefold() == channel.casefold():
        return True
    if bool(getattr(author, "is_mod", False)):
        return True
    tags = getattr(message, "tags", None)
    if isinstance(tags, Mapping):
        if str(tags.get("mod", "0")) == "1":
            return True
        # TwitchIO may leave badges only in the raw IRC tags.
        if "mod" not in tags and "moderator/1" in str(tags.get("badges", "")).split(","):
            return True
    badges = getattr(author, "badges", None)
    return isinstance(badges, Mapping) and "moderator" in badges


def command_roles(message, channel):
    """Use Twitch metadata, including subscribers with the founder badge."""
    author=message.author
    tags=getattr(message,'tags',None)
    tags=tags if isinstance(tags,Mapping) else {}
    badges=getattr(author,'badges',None)
    badges=badges if isinstance(badges,Mapping) else {}
    roles=[]
    if bool(getattr(author,'is_subscriber',False)) or str(tags.get('subscriber','0'))=='1' or 'subscriber' in badges:
        roles.append('subscriber')
    if bool(getattr(author,'is_vip',False)) or 'vip' in badges:roles.append('vip')
    if (getattr(author,'name','') or '').casefold()==channel.casefold():roles.append('broadcaster')
    return tuple(roles)


class StreamBot(commands.Bot):
    def __init__(self, config, service, *, chat_console=None):
        super().__init__(token=config.bot_token, prefix="!", initial_channels=[config.channel])
        self.config = config
        self.service = service
        self.chat_console = chat_console
        self.moderation_observer = ChatModerationObserver(service.store, config.channel)

    @property
    def chat_connected(self):
        return self._connection.is_ready.is_set()

    async def event_ready(self):
        console = getattr(self, "chat_console", None)
        if console and self.nick:
            console.bot_login = self.nick
            console.owner_configured = bool(self.config.channel_token) or self.nick.casefold() == self.config.channel
        log.info("Бот подключён к чату #%s", self.config.channel)

    async def event_message(self, message):
        console = getattr(self, "chat_console", None)
        if message.echo and console:
            try:
                console.echo(message)
            except Exception as exc:
                error_reference(exc, "консоли чата")
        if message.echo or message.author is None or message.channel is None:
            return
        if message.channel.name.lower() != self.config.channel or not isinstance(message.content, str):
            return
        author = message.author
        actor_name = getattr(author, "name", None) or ""
        if not actor_name:
            return
        own_login=getattr(console,"bot_login",None) or getattr(self,"nick","")
        if isinstance(own_login,str) and own_login.casefold()!=self.config.channel.casefold() and actor_name.casefold()==own_login.casefold():
            # The same moderator may type manually in a separate Twitch client.
            message_id = (getattr(message, "tags", None) or {}).get("id")
            if not message_id or not message.content.lstrip().startswith("!"):
                return
            api = self.service.events
            if message_id in getattr(api, "sent_message_ids", ()) or message.content in getattr(api, "pending_messages", ()):
                return
        # User-id is optional for ordinary chat; login is a fallback cooldown key.
        actor_id = str(getattr(author, "id", None) or "login:" + actor_name.lower())
        allowed = can_manage_channel(message, self.config.channel)
        try:
            replies = await self.service.execute(message.content, actor_id=actor_id, actor_name=actor_name,
                can_manage=allowed, roles=command_roles(message,self.config.channel),
                message_id=str((getattr(message,"tags",{}) or {}).get("id", "")))
        except InputError as exc:
            if allowed and message.content.lstrip().startswith("!"):
                log.info("Команда отклонена для %s (%s)", actor_name, type(exc).__name__)
            replies = []
        except AutoModError as exc:
            log.error("AutoMod %s%s", exc, " " + exc.hint if exc.hint else "")
            return
        except UserError as exc:
            if exc.hint:
                log.warning("Настройка: %s", exc.hint)
            replies = [str(exc)]
        except Exception as exc:
            reference = error_reference(exc, "команды")
            replies = [f"Не удалось обработать команду. Код ошибки: {reference}; подробности в журнале бота."]
        if not getattr(replies, "private", False):
            await send_replies(message.channel, replies)

    async def event_raw_data(self, data):
        # Observation stays active while chat commands are paused; it never sends
        # messages or applies a punishment. TwitchIO itself handles the IRC frame.
        try:
            if getattr(self, "chat_console", None):
                self.chat_console.ingest(data)
            self.moderation_observer.feed(data)
        except Exception as exc:
            error_reference(exc, "журнала модерации Twitch")

    async def event_error(self, error, data=None):
        error_reference(error, "TwitchIO")


async def send_replies(channel, replies):
    from .command_templates import ActionReply
    for reply in replies:
        safe = " ".join(reply.replace("\r", " ").replace("\n", " ").split())
        if not safe:continue
        if isinstance(reply,ActionReply):
            safe = "/me " + safe
        elif safe.startswith(("/", ".")):
            safe = "Сообщение: " + safe
        await channel.send(safe[:480])
