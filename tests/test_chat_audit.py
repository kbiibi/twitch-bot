from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from twitch_bot.bot import StreamBot
from twitch_bot.chat_audit import ChatModerationObserver, UNKNOWN_MODERATOR, parse_line
from twitch_bot.custom_commands import CommandStore
from twitch_bot.service import CommandService
from twitch_bot.web import create_app

REMOVAL = ("@login=viewer;room-id=1;target-msg-id=deleted-123;tmi-sent-ts=1792638000000 "
           ":tmi.twitch.tv CLEARMSG #streamer :Удалённый текст <b>не HTML</b>")


@pytest.fixture
def observer(tmp_path):
    with CommandStore(tmp_path / "audit.sqlite3") as store:
        yield ChatModerationObserver(store, "streamer"), store


def test_real_removal_records_target_and_text_not_moderator_identity(observer):
    watcher, store = observer
    watcher.feed(REMOVAL)
    row = store.audit_entries()["entries"][0]
    assert row["source"] == "twitch"
    assert row["actor_name"] == UNKNOWN_MODERATOR
    assert row["actor_id"] == ""
    assert row["action"] == "Удаление сообщения"
    assert row["target"] == "viewer"
    assert row["details"]["Удалённый текст"] == "Удалённый текст <b>не HTML</b>"
    assert row["details"]["ID сообщения"] == "deleted-123"
    assert "Модератор" not in row["details"]
    assert row["details"]["Автор сообщения"] == "viewer"
    assert "Время Twitch" in row["details"]
    assert row["status"] == "success"


@pytest.mark.parametrize("tags,text,action,duration", [
    ("ban-duration=600;target-user-id=42;tmi-sent-ts=1792638000001", "viewer", "Таймаут зрителя", 600),
    ("target-user-id=42;tmi-sent-ts=1792638000002", "viewer", "Бан зрителя", None),
    ("tmi-sent-ts=1792638000003", "", "Очистка чата", None),
])
def test_timeout_ban_and_clear(observer, tags, text, action, duration):
    watcher, store = observer
    watcher.feed(f"@{tags} :tmi.twitch.tv CLEARCHAT #streamer" + (" :"+text if text else ""))
    row = store.audit_entries()["entries"][0]
    assert row["action"] == action
    assert row["actor_name"] == UNKNOWN_MODERATOR
    assert row["details"].get("Длительность (сек.)") == duration
    if text:
        assert row["details"]["Зритель"] == "viewer"
        assert row["details"]["ID зрителя"] == "42"
        assert row["target"] != row["actor_name"]


def test_multiline_frame_filters_channel_messages_and_duplicates(observer):
    watcher, store = observer
    clear = "@tmi-sent-ts=1792638000001 :tmi.twitch.tv CLEARCHAT #streamer :viewer"
    watcher.feed(REMOVAL + "\r\n" + clear + "\r\n" + REMOVAL + "\r\n" + clear)
    watcher.feed(REMOVAL.replace("#streamer", "#someone_else"))
    watcher.feed(":viewer!viewer@viewer.tmi.twitch.tv PRIVMSG #streamer :Moderator deleted a message")
    watcher.feed("PING :tmi.twitch.tv")
    assert store.audit_entries()["total"] == 2


@pytest.mark.parametrize("data", [
    None, b"not a text frame", "", "@broken", "CLEARMSG #streamer :fake",
    ":viewer!viewer@viewer.tmi.twitch.tv CLEARMSG #streamer :fake",
    ":attacker.example CLEARMSG #streamer :fake",
    ":tmi.twitch.tv PRIVMSG #streamer :CLEARMSG #streamer :fake",
    ":tmi.twitch.tv CLEARMSG #other :text",
    "@ban-duration=oops :tmi.twitch.tv CLEARCHAT #streamer :viewer",
    "@ban-duration=0 :tmi.twitch.tv CLEARCHAT #streamer :viewer",
    "@ban-duration=-10 :tmi.twitch.tv CLEARCHAT #streamer :viewer",
])
def test_malformed_and_unrelated_data_is_ignored(observer, data):
    watcher, store = observer
    watcher.feed(data)
    assert store.audit_entries()["total"] == 0


def test_irc_tag_unescaping_and_unknown_author(observer):
    watcher, store = observer
    parsed = parse_line(r"@display-name=hello\sworld\:test\\x :tmi.twitch.tv CLEARMSG #streamer :text")
    assert parsed[3]["display-name"] == "hello world;test\\x"
    watcher.feed("@target-msg-id=1 :tmi.twitch.tv CLEARMSG #streamer :message")
    row = store.audit_entries()["entries"][0]
    assert row["actor_name"] == UNKNOWN_MODERATOR
    assert row["target"] == "Автор не указан Twitch"


def test_dedup_cache_is_bounded_and_different_timeouts_are_not_lost(observer):
    watcher, store = observer
    watcher.max_recent = 2
    for stamp in range(3):
        watcher.feed(f"@tmi-sent-ts={stamp};ban-duration=10 :tmi.twitch.tv CLEARCHAT #streamer :viewer")
    assert store.audit_entries()["total"] == 3
    assert len(watcher.recent) == len(watcher.order) == 2
    watcher.feed("@tmi-sent-ts=2;ban-duration=10 :tmi.twitch.tv CLEARCHAT #streamer :viewer")
    assert store.audit_entries()["total"] == 3


async def test_raw_handler_observes_while_paused_without_sending_or_punishing(observer):
    watcher, store = observer
    service = CommandService(store=store, moderator=SimpleNamespace(punish=AsyncMock()))
    service.enabled = False
    bot = SimpleNamespace(moderation_observer=watcher, service=service)
    await StreamBot.event_raw_data(bot, REMOVAL)
    assert store.audit_entries()["total"] == 1
    assert not service.enabled
    service.moderator.punish.assert_not_awaited()


async def test_live_event_visible_in_authenticated_website_filter(observer):
    watcher, store = observer
    service = CommandService(store=store)
    async with TestClient(TestServer(create_app(service, "streamer", "secret"))) as client:
        watcher.feed(REMOVAL)
        assert (await client.get("/api/audit", params={"source":"twitch"})).status == 401
        await client.post("/api/login", json={"password":"secret"})
        response = await client.get("/api/audit", params={"source":"twitch","search":"viewer"})
        assert response.status == 200
        result = await response.json()
        assert result["total"] == 1
        assert result["entries"][0]["details"]["ID сообщения"] == "deleted-123"
        assert (await (await client.get("/api/audit", params={"source":"chat"})).json())["total"] == 0


async def test_observation_errors_are_not_sent_to_chat():
    watcher = SimpleNamespace(feed=lambda data: (_ for _ in ()).throw(RuntimeError("secret")))
    bot = SimpleNamespace(moderation_observer=watcher)
    # The existing safe error reporter records a reference, never the frame or exception value.
    await StreamBot.event_raw_data(bot, REMOVAL)


async def test_default_and_editable_actor_label_preserves_original_event(observer):
    watcher, store = observer
    watcher.feed(REMOVAL)
    original = store.audit_entries()["entries"][0]
    assert original["actor_display"] == "kbiibiiisi"
    assert original["actor_editable"]
    assert store.audit_entries(source="twitch", search="KBIIBIIISI")["total"] == 1
    async with TestClient(TestServer(create_app(CommandService(store=store), "streamer", "secret"))) as client:
        path = f"/api/audit/{original['id']}/actor"
        assert (await client.patch(path, json={"label":"other_mod"})).status == 401
        await client.post("/api/login", json={"password":"secret"})
        assert (await client.patch(path, json={"label":"Other_Mod"})).status == 200
    edited = store.audit_entries(source="twitch")["entries"][0]
    assert edited["actor_display"] == "other_mod"
    assert edited["actor_name"] == original["actor_name"]
    assert edited["actor_id"] == original["actor_id"]
    assert edited["details"] == original["details"]
    assert edited["created_at"] == original["created_at"]
    assert store.audit_entries(source="twitch", search="other_mod")["total"] == 1
    assert store.audit_entries(source="twitch", search="kbiibiiisi")["total"] == 0
    edit_event = store.audit_entries(source="panel")["entries"][0]
    assert edit_event["details"]["Изменения"]["Подпись автора"] == {"Было":"kbiibiiisi","Стало":"other_mod"}
    database = store.connection.execute("PRAGMA database_list").fetchone()[2]
    with CommandStore(database) as reopened:
        assert reopened.audit_entries(source="twitch")["entries"][0]["actor_display"] == "other_mod"


@pytest.mark.parametrize("label", ["", "<script>", "two names", "я", "x"*26, None])
async def test_invalid_actor_labels_do_not_change_event(observer, label):
    watcher, store = observer
    watcher.feed(REMOVAL)
    entry_id = store.audit_entries()["entries"][0]["id"]
    async with TestClient(TestServer(create_app(CommandService(store=store), "streamer", "secret"))) as client:
        await client.post("/api/login", json={"password":"secret"})
        assert (await client.patch(f"/api/audit/{entry_id}/actor", json={"label":label})).status == 400
    assert store.audit_entries()["total"] == 1
    assert store.audit_entries()["entries"][0]["actor_display"] == "kbiibiiisi"


async def test_known_actor_cannot_be_rewritten_and_labels_are_per_entry(observer):
    watcher, store = observer
    watcher.feed(REMOVAL)
    first = store.audit_entries()["entries"][0]["id"]
    watcher.feed(REMOVAL.replace("deleted-123", "another-message"))
    second = store.audit_entries()["entries"][0]["id"]
    store.set_audit_actor_label(first, "other_mod")
    assert store.audit_entries(source="twitch")["entries"][0]["actor_display"] == "kbiibiiisi"
    store.record_audit(actor_id="42", actor_name="real_mod", source="chat", action="test")
    known = store.audit_entries()["entries"][0]
    assert known["actor_display"] == "real_mod" and not known["actor_editable"]
    async with TestClient(TestServer(create_app(CommandService(store=store), "streamer", "secret"))) as client:
        await client.post("/api/login", json={"password":"secret"})
        assert (await client.patch(f"/api/audit/{known['id']}/actor", json={"label":"other_mod"})).status == 400
        assert (await client.patch("/api/audit/-1/actor", json={"label":"other_mod"})).status == 400
    assert second != first
