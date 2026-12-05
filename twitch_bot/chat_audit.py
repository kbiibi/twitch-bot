"""Observe confirmed Twitch IRC moderation events without applying moderation.

CLEARMSG/CLEARCHAT do not include the acting moderator's identity. A message's
login or target-user-id identifies the affected viewer, never the moderator.
"""
from collections import deque
from datetime import datetime, timezone
import re

UNKNOWN_MODERATOR = "Модератор не указан Twitch"


def unescape_tag(value):
    escapes = {":": ";", "s": " ", "\\": "\\", "r": "\r", "n": "\n"}
    return re.sub(r"\\(.)", lambda match: escapes.get(match[1], match[1]), value)


def parse_line(line):
    tags = {}
    if line.startswith("@"):
        raw, separator, line = line[1:].partition(" ")
        if not separator:
            return None
        tags = {key: unescape_tag(value) for key, _, value in
                (item.partition("=") for item in raw.split(";"))}
    if not line.startswith(":"):
        return None
    prefix, separator, line = line[1:].partition(" ")
    if not separator or "!" in prefix or "@" in prefix:
        return None
    if prefix != "tmi.twitch.tv" and not prefix.endswith(".tmi.twitch.tv"):
        return None
    head, _, text = line.partition(" :")
    parts = head.split()
    if len(parts) != 2 or parts[0] not in {"CLEARMSG", "CLEARCHAT"}:
        return None
    return parts[0], parts[1], text, tags


class ChatModerationObserver:
    def __init__(self, store, channel, *, max_recent=2048):
        self.store = store
        self.channel = "#" + channel.lower().lstrip("#")
        self.max_recent = max_recent
        self.recent = set()
        self.order = deque()

    def feed(self, data):
        if self.store is None or not isinstance(data, str):
            return
        for line in data.split("\r\n"):
            parsed = parse_line(line)
            if parsed is not None and parsed[1].lower() == self.channel:
                self.record(*parsed)

    def record(self, command, channel, text, tags):
        details = {"Канал": self.channel}
        stamp = tags.get("tmi-sent-ts", "")
        if stamp.isdecimal() and len(stamp) <= 15:
            try:
                details["Время Twitch"] = datetime.fromtimestamp(
                    int(stamp) / 1000, timezone.utc).isoformat(timespec="milliseconds")
            except (ValueError, OverflowError, OSError):
                pass

        if command == "CLEARMSG":
            action = "Удаление сообщения"
            target = tags.get("login") or "Автор не указан Twitch"
            details["Автор сообщения"] = target
            details["Удалённый текст"] = text or "Twitch не передал текст сообщения"
            message_id = tags.get("target-msg-id")
            if message_id:
                details["ID сообщения"] = message_id
            key = ("message", self.channel, message_id) if message_id else None
        else:
            target = text or self.channel
            if text:
                duration = tags.get("ban-duration")
                if duration is not None:
                    if not duration.isdecimal() or len(duration) > 10 or int(duration) < 1:
                        return
                    action = "Таймаут зрителя"
                    details["Длительность (сек.)"] = int(duration)
                else:
                    action = "Бан зрителя"
                details["Зритель"] = text
                if tags.get("target-user-id"):
                    details["ID зрителя"] = tags["target-user-id"]
            else:
                action = "Очистка чата"
            key = ("chat", self.channel, stamp, target, tags.get("ban-duration")) if stamp else None
        if key is not None and key in self.recent:
            return
        self.store.record_audit(actor_id="", actor_name=UNKNOWN_MODERATOR, source="twitch",
                                action=action, target=target, details=details)
        # Keep deduplication bounded. Remember only after the DB write succeeds.
        if key is not None:
            if len(self.order) >= self.max_recent:
                self.recent.remove(self.order.popleft())
            self.order.append(key)
            self.recent.add(key)
