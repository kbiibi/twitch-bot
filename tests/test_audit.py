from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer
from twitchio import Message

from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import InputError, UserError
from twitch_bot.service import CommandService
from twitch_bot.web import create_app


@pytest.fixture
async def history(tmp_path):
    path = tmp_path / "bot.sqlite3"
    with CommandStore(path) as store:
        service = CommandService(store=store)
        async with TestClient(TestServer(create_app(service, "streamer", "secret"))) as client:
            yield store, service, client, path


async def login(client):
    assert (await client.post("/api/login", json={"password":"secret"})).status == 200


async def test_chat_attribution_and_original_result_survive_custom_reply(history):
    store, service, _, path = history
    store.edit_command("t", "Мой ответ")
    service.events = SimpleNamespace(set_title=AsyncMock(return_value="Новый стрим"))
    author = SimpleNamespace(name="some_mod", id="123", is_mod=True)
    channel = SimpleNamespace(name="streamer", send=AsyncMock())
    bot = SimpleNamespace(config=Config("client","secret","streamer"), service=service)
    message = Message(content="!t Новый стрим", author=author, channel=channel, tags={})
    await StreamBot.event_message(bot, message)
    channel.send.assert_awaited_once_with("Мой ответ")
    row = store.audit_entries()["entries"][0]
    assert row["actor_name"] == "some_mod"
    assert row["actor_id"] == "123"
    assert row["source"] == "chat"
    assert row["status"] == "success"
    assert row["details"]["Результат"] == ["Название стрима изменено: Новый стрим"]
    assert row["details"]["Изменения"] == {}
    with CommandStore(path) as reopened:
        assert reopened.audit_entries()["entries"] == [row]


async def test_only_real_privileged_actions_are_recorded(history):
    store, service, _, _ = history
    for command in ["!t title", "!командадд !hello hello", "!выкл"]:
        assert await service.execute(command, actor_id="viewer") == []
    with pytest.raises(InputError):
        await service.execute("!командадд", actor_id="123", can_manage=True)
    await service.execute("!помощь", actor_id="123", can_manage=True)
    assert store.audit_entries()["total"] == 0
    await service.execute("!командадд !hello Привет", actor_id="123", actor_name="mod", can_manage=True)
    assert store.get("hello") == "Привет"
    await service.execute("!hello", actor_id="123", can_manage=True)
    assert store.connection.execute("SELECT count(*) FROM moderation_log").fetchone()[0] == 0
    await service.execute("!командел !hello", actor_id="123", can_manage=True)
    assert store.audit_entries()["entries"][0]["details"]["Изменения"]["!hello"]["Стало"] is None


async def test_failed_api_action_is_not_marked_as_completed(history):
    store, service, _, _ = history
    service.events = SimpleNamespace(set_category=AsyncMock(side_effect=UserError("Twitch недоступен")))
    with pytest.raises(UserError):
        await service.execute("!g Minecraft", actor_id="123", actor_name="mod", can_manage=True)
    row = store.audit_entries()["entries"][0]
    assert row["status"] == "failed"
    assert "Twitch недоступен" in row["details"]["Ошибка"]
    assert "Изменения" not in row["details"]


async def test_panel_logs_edits_and_deletions_but_skips_creation_and_command_switches(history):
    store, service, client, _ = history
    await login(client)
    assert (await client.post("/api/commands", json={
        "kind":"text", "name":"!hello", "value":"old", "options":{"user_level":"vip"},
    })).status == 200
    assert store.options("hello")["user_level"] == "vip"
    assert store.connection.execute("SELECT count(*) FROM moderation_log").fetchone()[0] == 0
    assert (await client.put("/api/commands/hello", json={"value":"new"})).status == 200
    row = store.audit_entries()["entries"][0]
    assert row["actor_name"] == "Панель управления"
    assert row["source"] == "panel"
    assert row["details"]["Изменения"]["!hello"]["Было"]["Текст / параметры"] == "old"
    assert row["details"]["Изменения"]["!hello"]["Стало"]["Текст / параметры"] == "new"
    assert (await client.patch("/api/commands/hello", json={"enabled":False})).status == 200
    assert not store.command_enabled("hello")
    assert (await client.post("/api/commands/bulk", json={"enabled":False})).status == 200
    assert not store.command_enabled("t")
    await client.patch("/api/bot", json={"enabled":False})
    await client.delete("/api/commands/hello", json={})
    assert store.connection.execute("SELECT count(*) FROM moderation_log").fetchone()[0] == 3
    # Idempotent settings and invalid requests do not manufacture modifications.
    await client.patch("/api/bot", json={"enabled":False})
    await client.put("/api/commands/unknown", json={"value":"bad"})
    assert store.audit_entries()["total"] == 3
    assert not service.enabled


async def test_legacy_command_rows_are_hidden_from_history_and_search(history):
    store, _, client, _ = history
    for action in ("Переключение команды", "Переключение всех встроенных команд",
                   "Создание текстовой команды", "Настройки новой команды",
                   "Создание команды категории", "Создание шаблона опроса", "Создание шаблона прогноза"):
        store.record_audit(actor_id="web", actor_name="Панель управления", source="panel",
                           action=action, target="!old_command")
    store.record_audit(actor_id="8", actor_name="moderator", source="twitch",
                       action="Разбан зрителя", target="viewer")
    await login(client)
    data = await (await client.get("/api/audit")).json()
    assert data["total"] == 1
    assert [row["action"] for row in data["entries"]] == ["Разбан зрителя"]
    data = await (await client.get("/api/audit", params={"search":"old_command", "source":"panel"})).json()
    assert data["total"] == 0
    assert store.connection.execute("SELECT count(*) FROM moderation_log").fetchone()[0] == 8


async def test_web_execute_has_panel_source_not_fake_chat_actor(history):
    store, _, client, _ = history
    await login(client)
    await client.post("/api/execute", json={"command":"!выкл"})
    row = store.audit_entries()["entries"][0]
    assert row["source"] == "panel"
    assert row["actor_name"] == "Панель управления"
    assert row["details"]["Изменения"]["Состояние бота"] == {"Было":True,"Стало":False}


async def test_audit_endpoint_auth_search_filters_and_dates(history):
    store, _, client, _ = history
    store.record_audit(actor_id="12", actor_name="Модератор", source="chat",
                       action="Изменение названия", target="!t", details={"Текст":"<script>не выполнять</script>"})
    store.connection.execute("UPDATE moderation_log SET created_at='2026-10-20T12:00:00.000Z'")
    store.connection.commit()
    store.record_audit(actor_id="web", actor_name="Панель управления", source="panel",
                       action="Переключение бота", status="failed")
    assert (await client.get("/api/audit")).status == 401
    await login(client)
    data = await (await client.get("/api/audit", params={"search":"МОДЕРАТОР","source":"chat","status":"success",
                "since":"2026-10-20T00:00:00Z","until":"2026-10-21T00:00:00Z"})).json()
    assert data["total"] == 1
    assert data["entries"][0]["details"]["Текст"] == "<script>не выполнять</script>"
    assert (await (await client.get("/api/audit", params={"search":"' OR 1=1 --"})).json())["total"] == 0
    assert (await (await client.get("/api/audit", params={"status":"failed"})).json())["total"] == 1
    for params in [{"source":"bad"},{"status":"bad"},{"before":"-1"},{"before":"no"},
                   {"before":str(2**70)},{"since":"bad"},{"since":"2026-10-20"},
                   {"search":"x"*201},{"since":"2026-10-22T00:00:00Z","until":"2026-10-21T00:00:00Z"}]:
        assert (await client.get("/api/audit", params=params)).status == 400


async def test_cursor_pagination_is_stable_when_new_events_arrive(history):
    store, _, client, _ = history
    for number in range(125):
        store.record_audit(actor_id="mod", actor_name="mod", source="chat", action=str(number))
    await login(client)
    first = await (await client.get("/api/audit")).json()
    assert len(first["entries"]) == 50 and first["total"] == 125
    store.record_audit(actor_id="mod", actor_name="mod", source="chat", action="new")
    second = await (await client.get("/api/audit", params={"before":first["next_before"]})).json()
    third = await (await client.get("/api/audit", params={"before":second["next_before"]})).json()
    rows = first["entries"] + second["entries"] + third["entries"]
    assert len(rows) == len({row["id"] for row in rows}) == 125
    assert third["next_before"] is None


async def test_channel_action_does_not_claim_concurrent_local_edits(history):
    import asyncio
    store, service, _, _ = history
    started, finish = asyncio.Event(), asyncio.Event()
    async def title(value):
        started.set()
        await finish.wait()
        return value
    service.events = SimpleNamespace(set_title=title)
    store.add("hello", "hello", "other")
    pending = asyncio.create_task(service.execute("!t New", actor_id="mod", can_manage=True))
    await started.wait()
    await service.execute("!командаизм !hello hi", actor_id="other", can_manage=True)
    finish.set()
    await pending
    rows = store.audit_entries()["entries"]
    assert rows[0]["target"] == "!t"
    assert rows[0]["details"]["Изменения"] == {}
    assert "!hello" in rows[1]["details"]["Изменения"]
