"""Simulated Twitch EventSub sessions, IRC messages and Helix broadcasts."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from twitchio import Message

from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import InputError, UserError
from twitch_bot.service import CommandService, HELP
from twitch_bot.streaks import StreamStreaks, StreakBook, RECONNECT
from twitch_bot.eventsub import ENDPOINT

START = 1_798_761_600
DAY = 86400


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def stream(index, start=None):
    return {"id": str(index), "user_id": "42", "started_at": iso(start or START + index * DAY)}


def notice(mid="a", count=12, when=START, **fields):
    event = {"notice_type": "watch_streak", "broadcaster_user_id": "42", "chatter_user_login": "viewer",
             "chatter_user_id": "10", "chatter_is_anonymous": False, "message_id": mid,
             "watch_streak": {"streak_count": count, "channel_points_awarded": 500}, **fields}
    return {"metadata": {"message_id": "delivery-" + mid, "message_type": "notification",
                         "message_timestamp": iso(when)},
            "payload": {"subscription": {"type": "channel.chat.notification"}, "event": event}}


@pytest.fixture
def setup(tmp_path):
    with CommandStore(tmp_path / "bot.db") as store:
        api = SimpleNamespace(config=Config("client", "secret", "streamer"),
                              bot_scopes={"user:read:chat"}, bot_id="9", channel=AsyncMock(return_value="42"),
                              request=AsyncMock(return_value={"data": [stream(0)]}),
                              session=SimpleNamespace(ws_connect=AsyncMock()))
        now = [START + 1]
        tracker = StreamStreaks(api, store, clock=lambda: now[0])
        service = CommandService(store=store, events=api, streaks=tracker, clock=lambda: now[0])
        yield SimpleNamespace(api=api, db=store.connection, store=store, tracker=tracker, now=now,
                              bot=SimpleNamespace(service=service, config=api.config),
                              channel=SimpleNamespace(name="streamer", send=AsyncMock()))


async def chat(s, text, login="viewer", uid="10", **tags):
    s.channel.send.reset_mock()
    msg = Message(content=text, channel=s.channel, author=SimpleNamespace(name=login, id=uid), tags=tags)
    await StreamBot.event_message(s.bot, msg)
    return [call.args[0] for call in s.channel.send.await_args_list]


async def test_live_messages_and_command_count_once_and_never_mention_target_as_visitor(setup):
    s = setup
    assert "!стрик" in HELP
    assert await chat(s, "привет") == []
    s.api.request.assert_not_awaited()
    result, = await chat(s, "!СТРИК")
    assert "@viewer" in result and "Серия чата — 1" in result and "нет отметки" in result
    assert await chat(s, "!стрик") == []  # cooldown
    for _ in range(10):
        await chat(s, "ещё одно сообщение")
    result, = await chat(s, "!стрик @VieWer", "reader", "11")
    assert "всего эфиров — 1" in result
    result, = await chat(s, "!стрик @unknown", "other", "12")
    assert "пока нет данных" in result
    assert await chat(s, "!стрик @viewer лишнее", "other2", "13") == []
    s.api.request.assert_awaited_once_with("GET", "/streams", params={"user_id": "42"})
    assert s.db.execute("SELECT login FROM streak_viewers ORDER BY login").fetchall() == [
        ("other",), ("other2",), ("reader",), ("viewer",)]


async def test_ignores_offline_foreign_echo_and_stale_chat(setup):
    s = setup
    s.api.request.return_value = {"data": []}
    await chat(s, "!стрик")
    await chat(s, "offline")
    s.now[0] += 60
    s.api.request.return_value = {"data": [stream(1, s.now[0])]}
    await s.tracker.refresh()
    await chat(s, "foreign", **{"source-room-id": "88", "room-id": "42"})
    await chat(s, "outdated", **{"tmi-sent-ts": str(START * 1000)})
    await chat(s, "!стрик", "mybot", "9")
    await chat(s, "hi", "streamer", "42")
    await chat(s, "hi", "missing", None)
    assert not s.db.execute("SELECT * FROM streak_viewers").fetchall()


def test_grace_counts_completed_broadcasts_not_days_and_preserves_best(setup):
    book = StreakBook(setup.db, "42")

    def start(index):
        seq, _ = book.update_stream(stream(index), START + index * DAY)
        return seq

    def close(index):
        book.update_stream(None, START + index * DAY + RECONNECT + 1)

    def visit(index):
        book.visit(start(index), "10", "viewer", (START + index * DAY) * 1000)

    def result():
        return book.summary("@viewer", None, None)

    visit(0)
    visit(0)
    close(0)
    book.update_stream(None, START + DAY * 10)
    assert "Серия чата — 1" in result() and "заморозка" not in result()
    for i in [11, 12]:
        start(i)
        close(i)
        assert f"заморозка {i-10}/2" in result()
    start(13)  # Joining late on the third stream must still be possible.
    assert "заморозка 2/2" in result()
    visit(13)
    assert "Серия чата — 2" in result() and "заморозка" not in result()
    for i in [14, 15, 16]:
        start(i)
        close(i)
    assert "Серия чата — 0" in result() and "рекорд — 2" in result()
    assert "viewer" not in book.summary("топ", None, None)
    visit(17)
    assert "Серия чата — 1" in result() and "всего эфиров — 3" in result()
    assert "viewer — 1" in book.summary("топ", None, None)


async def test_restart_long_stream_short_reconnect_and_rename(setup, tmp_path):
    s = setup
    await chat(s, "!стрик")
    s.tracker.record(notice())
    with CommandStore(tmp_path / "bot.db") as store:
        book = StreakBook(store.connection, "42")
        later = START + 2 * DAY
        assert book.update_stream(stream(0), later)[0] == 1
        book.update_stream(None, later + 20)
        assert book.update_stream(stream(1, later + 120), later + 130)[0] == 1
        book.visit(1, "10", "renamed", (later + 130) * 1000)
        assert "пока нет данных" in book.summary("@viewer", None, None)
        assert "Twitch — 12" in book.summary("@renamed", None, None)
        assert "всего эфиров — 1" in book.summary("@renamed", None, None)
        assert "пока нет данных" in StreakBook(store.connection, "88").summary("@renamed", None, None)


async def test_replays_late_notices_and_reset_are_independent_of_chat(setup):
    s = setup
    await s.tracker.refresh()
    for event in [notice(), notice(), notice("b", 2, START + 60), notice("c", 11, START - 60)]:
        s.tracker.record(event)
    result, = await chat(s, "!стрик")
    assert "Twitch — 2 " in result and "UTC" in result and "Серия чата — 1" in result
    assert s.db.execute("SELECT COUNT(*) FROM watch_streaks").fetchone()[0] == 3
    assert "viewer — 12" in s.tracker.book.summary("топ", None, None)
    s.tracker.book.visit(1, "777", "viewer", (START + 120) * 1000)
    s.tracker.record(notice("late", 3, START + 80))
    assert "нет отметки" in s.tracker.book.summary("@viewer", None, None)


@pytest.mark.parametrize("event", [None, {}, notice(count=-1), notice(count=True), notice(count=0),
                                   notice(broadcaster_user_id="123"), notice(source_broadcaster_user_id="8"),
                                   notice(chatter_is_anonymous=True), notice(chatter_user_id=""), notice(watch_streak=None),
                                   notice(notice_type="resub"), notice(chatter_user_login="BAD\nLOGIN")])
async def test_other_events_and_untrusted_fields_ignored(setup, event):
    await setup.tracker.refresh()
    setup.tracker.record(event)
    assert not setup.db.execute("SELECT * FROM watch_streaks").fetchall()


async def test_eventsub_subscribes_reconnects_and_does_not_duplicate(setup):
    s = setup
    api = s.api
    welcome = {"metadata": {"message_type": "session_welcome"}, "payload": {"session": {"id": "test"}}}
    transfer = {"metadata": {"message_type": "session_reconnect"},
                "payload": {"session": {"reconnect_url": ENDPOINT + "?session=next"}}}
    revoked = {"metadata": {"message_type": "revocation"}}
    def ws(*messages):
        return SimpleNamespace(receive_json=AsyncMock(side_effect=messages), close=AsyncMock())
    first = ws(welcome, notice(), transfer, notice("queued", 13, START + 100))
    second = ws(welcome, notice(), revoked)
    api.session.ws_connect.side_effect = [first, second]
    api.request.return_value = {"data": [{"type": "channel.chat.notification", "status": "enabled"}]}
    await asyncio.wait_for(s.tracker.listen(), timeout=1)
    api.request.assert_awaited_once_with("POST", "/eventsub/subscriptions", token="secret", body={
        "type": "channel.chat.notification", "version": "1",
        "condition": {"broadcaster_user_id": "42", "user_id": "9"},
        "transport": {"method": "websocket", "session_id": "test"}})
    first.close.assert_awaited_once()
    second.close.assert_awaited_once()
    assert s.db.execute("SELECT count(*) FROM watch_streaks").fetchone()[0] == 2
    assert "Twitch — 13" in s.tracker.book.summary("viewer", None, None)
    s.channel.send.assert_not_awaited()


async def test_no_scope_and_helix_failure_do_not_erase_or_leak_data(setup, caplog):
    s = setup
    s.api.bot_scopes.clear()
    await s.tracker.listen()
    s.api.session.ws_connect.assert_not_called()
    assert "user:read:chat" in caplog.text
    await chat(s, "!стрик")
    s.now[0] += 1800
    s.api.request.side_effect = UserError("very private")
    result, = await chat(s, "!стрик")
    assert "Серия чата — 1" in result and "не подтверждён" in result
    assert "very private" not in caplog.text + result
    await chat(s, "hi", "guest", "22")
    s.api.request.side_effect = None
    s.now[0] += 30
    await s.tracker.refresh()
    assert "Серия чата — 1" in s.tracker.book.summary("guest", None, None)


async def test_permissions_aliases_pause_and_no_fake_panel_visits(setup):
    s = setup
    assert s.store.options("стрик")["user_level"] == "everyone"
    s.store.set_options("стрик", {"user_level": "everyone", "aliases": ["streak"]})
    for name in ("g", "командадд"):
        with pytest.raises(InputError):
            s.store.set_options(name, {"user_level": "everyone"})
    with pytest.raises(InputError):
        s.store.set_options("стрик", {"user_level": "everyone", "response_type": "command"})
    s.bot.service.enabled = False
    assert not await chat(s, "!стрик")
    s.bot.service.enabled = True
    assert await chat(s, "!streak")
    assert await s.bot.service.execute("!стрик @viewer", actor_id="web", source="panel", can_manage=True)
    assert s.db.execute("SELECT count(*) FROM streak_viewers").fetchone()[0] == 1


async def test_existing_custom_command_keeps_its_access(setup):
    s = setup
    s.db.execute("INSERT INTO custom_commands(name,text,created_by) VALUES('стрик','old','mod')")
    s.db.commit()
    assert s.store.options("стрик")["user_level"] == "moderator"
    assert not await chat(s, "!стрик")
    assert await s.bot.service.execute("!стрик", actor_id="1", can_manage=True) == ["old"]
    assert sum(row["name"] == "стрик" for row in s.store.list_commands()) == 1
    assert await s.bot.service.execute("!командел !стрик", actor_id="1", can_manage=True)
    assert s.store.options("стрик")["user_level"] == "everyone"


async def test_concurrent_queries_share_one_refresh_and_save_once(setup):
    s = setup
    for _ in range(25):
        s.tracker.observe("10", "viewer", {})
    results = await asyncio.gather(*(s.tracker.reply("", "10", "viewer") for _ in range(25)))
    assert all("всего эфиров — 1" in result for result in results)
    assert s.api.request.await_count == 1


async def test_failure_after_welcome_isolated_from_chat(setup, caplog):
    s = setup
    ws = SimpleNamespace(receive_json=AsyncMock(return_value={
        "metadata": {"message_type": "session_welcome"}, "payload": {"session": {"id": "test"}}}),
        close=AsyncMock())
    s.api.session.ws_connect.return_value = ws
    s.api.request.side_effect = UserError("sensitive")
    with pytest.raises(UserError):
        from twitch_bot import eventsub
        await eventsub.connect(s.api, ENDPOINT, {"type": "channel.chat.notification"}, "secret")
    ws.close.assert_awaited_once()
    s.api.request.side_effect = None
    assert await chat(s, "!стрик")
    assert "secret" not in caplog.text
