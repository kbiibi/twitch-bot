"""Public Twitch Watch Streak notices and independent live chat attendance."""
import asyncio
from datetime import datetime, timezone
import logging
import re
import time

from . import eventsub
from .errors import InputError

log = logging.getLogger(__name__)
NOTICE = "channel.chat.notification"
GRACE = 2
RECONNECT = 15 * 60
POLL = 30
LOGIN = re.compile(r"[a-zA-Z0-9_]{1,25}")
USER_ID = re.compile(r"[1-9][0-9]{0,24}")


def create_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS streak_streams(
        channel TEXT PRIMARY KEY, stream TEXT NOT NULL, started INTEGER NOT NULL,
        last_live INTEGER NOT NULL, seq INTEGER NOT NULL, closed INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS streak_viewers(
        channel TEXT NOT NULL, viewer TEXT NOT NULL, login TEXT, seen INTEGER NOT NULL,
        last_seq INTEGER NOT NULL DEFAULT 0, current INTEGER NOT NULL DEFAULT 0,
        best INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(channel,viewer), UNIQUE(channel,login))""")
    db.execute("""CREATE TABLE IF NOT EXISTS watch_streaks(
        channel TEXT NOT NULL, message TEXT NOT NULL, viewer TEXT NOT NULL,
        stamp INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(channel,message))""")
    db.execute("CREATE INDEX IF NOT EXISTS watch_by_user ON watch_streaks(channel,viewer,stamp DESC)")


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Missing Twitch time zone")
    return int(dt.timestamp() * 1000)


class StreakBook:
    """Only live broadcasts actually observed by this bot advance the local counter."""

    def __init__(self, db, channel):
        self.db = db
        self.channel = channel

    def _stream(self):
        return self.db.execute("SELECT stream,started,last_live,seq,closed FROM streak_streams WHERE channel=?",
                               (self.channel,)).fetchone()

    def update_stream(self, stream, now):
        with self.db:
            previous = self._stream()
            if stream is None:
                if previous and not previous[4] and now - previous[2] >= RECONNECT:
                    self.db.execute("UPDATE streak_streams SET closed=1 WHERE channel=?", (self.channel,))
                return None
            stream_id = stream["id"]
            start = timestamp(stream["started_at"]) // 1000
            if (not isinstance(stream_id, str) or not stream_id or start > now + 60
                    or stream["user_id"] != self.channel):
                raise ValueError("Invalid live stream")
            seq = 1
            if previous:
                last_id, last_start, last_live, seq, closed = previous
                if stream_id != last_id:
                    if start <= last_start:
                        raise ValueError("Out-of-order stream")
                    if closed or start > last_live + RECONNECT:
                        seq += 1
            self.db.execute("INSERT OR REPLACE INTO streak_streams VALUES(?,?,?,?,?,0)",
                            (self.channel, stream_id, start, now, seq))
            return seq, start

    def _identify(self, viewer, login, stamp):
        # A renamed account keeps its statistics. A recycled login never inherits them.
        self.db.execute("""UPDATE streak_viewers SET login=NULL
            WHERE channel=? AND login=? AND viewer!=? AND seen<=?""", (self.channel, login, viewer, stamp))
        # Late notices can arrive after another ID acquired the old login.
        if self.db.execute("SELECT 1 FROM streak_viewers WHERE channel=? AND login=? AND viewer!=?",
                           (self.channel, login, viewer)).fetchone():
            login = None
        self.db.execute("""INSERT INTO streak_viewers(channel,viewer,login,seen) VALUES(?,?,?,?)
            ON CONFLICT(channel,viewer) DO UPDATE SET login=excluded.login,seen=excluded.seen
            WHERE excluded.seen>=seen""", (self.channel, viewer, login, stamp))

    def notice(self, message, viewer, login, stamp, count):
        with self.db:
            inserted = self.db.execute("INSERT OR IGNORE INTO watch_streaks VALUES(?,?,?,?,?)",
                                       (self.channel, message, viewer, stamp, count)).rowcount
            if inserted:
                self._identify(viewer, login, stamp)

    def visit(self, seq, viewer, login, stamp):
        with self.db:
            self._identify(viewer, login, stamp)
            # No mass updates at stream end. Count only the completed streams in between.
            self.db.execute("""UPDATE streak_viewers SET last_seq=:seq, total=total+1,
                current=CASE WHEN last_seq>=:cutoff THEN current+1 ELSE 1 END,
                best=max(best, CASE WHEN last_seq>=:cutoff THEN current+1 ELSE 1 END)
                WHERE channel=:channel AND viewer=:viewer AND last_seq<:seq""",
                {"seq": seq, "cutoff": seq - GRACE - 1, "channel": self.channel, "viewer": viewer})

    def summary(self, target, actor_id, actor_name):
        stream = self._stream()
        finished = stream[3] - (not stream[4]) if stream else 0
        if target == "топ":
            records = self.db.execute("""SELECT v.login, max(w.count) AS best FROM watch_streaks w
                JOIN streak_viewers v ON w.channel=v.channel AND w.viewer=v.viewer
                WHERE w.channel=? AND v.login IS NOT NULL GROUP BY w.viewer
                ORDER BY best DESC, v.login LIMIT 5""", (self.channel,))
            top = [f"{login} — {count}" for login, count in records]
            if top:
                return "Рекорды Twitch по отметкам · " + " · ".join(top)
            rows = self.db.execute("""SELECT login,current FROM streak_viewers
                WHERE channel=? AND last_seq>=? AND current>0 AND login IS NOT NULL
                ORDER BY current DESC, total DESC, login LIMIT 5""", (self.channel, finished - GRACE))
            leaders = [f"{login} — {count}" for login, count in rows]
            return "Топ серий чата · " + " · ".join(leaders) if leaders else "В чате пока нет активных серий."
        if target:
            login = target.removeprefix("@")
            if not LOGIN.fullmatch(login):
                raise InputError("Формат !стрик @логин")
            by, key = "login", login.lower()
        else:
            if not actor_name:
                raise InputError("Укажите логин зрителя или топ")
            if USER_ID.fullmatch(str(actor_id)):
                by, key = "viewer", str(actor_id)
            else:
                by, key = "login", actor_name.lower()
        row = self.db.execute(f"""SELECT viewer,login,last_seq,current,best,total FROM streak_viewers
            WHERE channel=? AND {by}=?""", (self.channel, key)).fetchone()
        if not row:
            return f"@{key if target else actor_name} — пока нет данных о серии."
        uid, login, last, current, best, total = row
        parts = [f"@{login or actor_name}"]
        shared = self.db.execute("""SELECT count,stamp FROM watch_streaks WHERE channel=? AND viewer=?
            ORDER BY stamp DESC LIMIT 1""", (self.channel, uid)).fetchone()
        if shared:
            date = datetime.fromtimestamp(shared[1] / 1000, timezone.utc).strftime("%d.%m.%Y")
            parts.append(f"Twitch — {shared[0]} (последняя отметка {date} UTC)")
        else:
            parts.append("Twitch — нет отметки")
        if total:
            missed = max(0, finished - last)
            parts.append(f"Серия чата — {current if missed <= GRACE else 0}")
            if 0 < missed <= GRACE:
                parts.append(f"заморозка {missed}/{GRACE}")
            parts.extend([f"рекорд — {best}", f"всего эфиров — {total}"])
        return " · ".join(parts)


class StreamStreaks:
    def __init__(self, api, store, *, clock=time.time):
        self.api = api
        self.store = store
        self.clock = clock
        self.book = None
        self.live = None
        self.seen = {}
        self.pending = {}
        self.checked = float("-inf")
        self.checking = False
        self.unavailable = False
        self.lock = asyncio.Lock()

    async def _open(self):
        if self.book is None:
            self.book = StreakBook(self.store.connection, await self.api.channel())
        return self.book

    def record(self, message):
        """Only server-delivered Watch Streaks, never resubs, user text or relay events."""
        if not isinstance(message, dict) or not self.book:
            return
        meta, payload = message.get("metadata"), message.get("payload")
        if not isinstance(meta, dict) or not isinstance(payload, dict) or meta.get("message_type") != "notification":
            return
        sub, event = payload.get("subscription"), payload.get("event")
        if not isinstance(sub, dict) or sub.get("type") != NOTICE or not isinstance(event, dict):
            return
        if (event.get("notice_type") != "watch_streak" or event.get("chatter_is_anonymous")
                or event.get("broadcaster_user_id") != self.book.channel
                or event.get("source_broadcaster_user_id") not in (None, self.book.channel)):
            return
        viewer, login = event.get("chatter_user_id"), event.get("chatter_user_login")
        mid = event.get("message_id") or meta.get("message_id")
        watch = event.get("watch_streak")
        count = watch.get("streak_count") if isinstance(watch, dict) else None
        if isinstance(count, str) and re.fullmatch(r"[1-9][0-9]{0,8}", count):
            count = int(count)
        if (not isinstance(viewer, str) or not USER_ID.fullmatch(viewer)
                or not isinstance(login, str) or not LOGIN.fullmatch(login)
                or not isinstance(mid, str) or not 1 <= len(mid) <= 128
                or type(count) is not int or not 0 < count < 2**31):
            return
        try:
            stamp = timestamp(meta.get("message_timestamp"))
        except (TypeError, ValueError, OverflowError, OSError):
            return
        self.book.notice(mid, viewer, login.lower(), stamp, count)

    async def listen(self):
        if "user:read:chat" not in self.api.bot_scopes:
            log.warning("Для отметок Watch Streak нужен user:read:chat у TWITCH_BOT_TOKEN. Серии чата работают.")
            return
        while True:
            try:
                book = await self._open()
                connection = await eventsub.connect(self.api, eventsub.ENDPOINT, {
                    "type": NOTICE, "version": "1",
                    "condition": {"broadcaster_user_id": book.channel, "user_id": self.api.bot_id},
                }, self.api.config.bot_token)
                log.info("Watch Streak · EventSub подключён к #%s", self.api.config.channel)
                await eventsub.consume(self.api, connection, self.record)
                log.warning("Подписка Watch Streak отозвана. Проверьте user:read:chat и перезапустите бота.")
                return
            except Exception as exc:
                log.warning("Watch Streak · сбой EventSub (%s), повтор через 30 секунд", type(exc).__name__)
                await asyncio.sleep(30)

    def observe(self, viewer, login, tags):
        if not USER_ID.fullmatch(viewer) or not LOGIN.fullmatch(login) or viewer == self.api.bot_id:
            return
        room = tags.get("room-id")
        if tags.get("source-room-id") not in (None, room) or (room and self.book and room != self.book.channel):
            return
        now = self.clock()
        sent = tags.get("tmi-sent-ts", "")
        stamp = int(sent) if isinstance(sent, str) and re.fullmatch(r"[0-9]{13}", sent) else int(now * 1000)
        if not now - 300 <= stamp / 1000 <= now + 60:
            return
        if self.checking or self.unavailable or not self.live or now - self.checked >= POLL:
            # Buffer identities only, never message text, until Helix confirms live status.
            if len(self.pending) < 10000 or viewer in self.pending:
                self.pending[viewer] = (login.lower(), stamp)
            return
        self._visit(viewer, login.lower(), stamp)

    def _visit(self, viewer, login, stamp):
        seq, start = self.live
        if viewer == self.book.channel or stamp < start * 1000 or self.seen.get(viewer) == login:
            return
        self.book.visit(seq, viewer, login, stamp)
        self.seen[viewer] = login

    async def refresh(self):
        async with self.lock:
            now = self.clock()
            if now - self.checked < 10:
                return
            self.checked = now
            self.checking = True
            try:
                async with asyncio.timeout(6):
                    book = await self._open()
                    response = await self.api.request("GET", "/streams", params={"user_id": book.channel})
                rows = response["data"]
                if not isinstance(rows, list) or len(rows) > 1 or (rows and not isinstance(rows[0], dict)):
                    raise ValueError("Invalid streams response")
                live = book.update_stream(rows[0] if rows else None, int(now))
                if live != self.live:
                    self.seen.clear()
                self.live = live
                if live:
                    for viewer, (login, stamp) in self.pending.items():
                        if now - stamp / 1000 <= 300:
                            self._visit(viewer, login, stamp)
                self.pending.clear()
                self.unavailable = False
            except Exception as exc:
                if not self.unavailable:
                    log.warning("Серии чата · статус эфира недоступен (%s)", type(exc).__name__)
                self.unavailable = True
            finally:
                self.checking = False

    async def monitor(self, connected):
        while True:
            if connected():
                await self.refresh()
            await asyncio.sleep(POLL)

    async def reply(self, target, actor_id, actor_name):
        if not target and actor_id == "web":
            target = "топ"
        await self.refresh()
        if not self.book:
            return "Данные серий временно недоступны."
        result = self.book.summary(target.casefold(), actor_id, actor_name)
        if self.unavailable:
            result += " · Статус эфира не подтверждён."
        return result
