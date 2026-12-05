from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from twitch_bot.custom_commands import CommandStore
from twitch_bot.service import CommandService
from twitch_bot.web import create_app, public_origin

ORIGIN = "https://bot.example.test"
HOST = "bot.example.test"


@pytest.mark.parametrize("value,expected", [
    ("", None), ("https://bot.example.test", ORIGIN),
    ("https://BOT.EXAMPLE.TEST/", ORIGIN), ("https://bot.example.test:443", ORIGIN),
    ("https://bot.example.test:8443", ORIGIN+":8443"),
])
def test_public_origin_normalization(value, expected):
    assert public_origin(value) == expected


@pytest.mark.parametrize("value", [
    "http://bot.example.test", "bot.example.test", "https://bot.example.test/panel",
    "https://user:secret@bot.example.test", "https://bot.example.test/?token=x",
    "https://bot.example.test/#fragment", "https://", "https://bot.example.test:0",
    "https://bot.example.test:99999", "https://-bad.example", "https://bot..example", "https://bot.example.test\\evil", "https://bot. example.test",
])
def test_public_origin_rejects_ambiguous_or_non_https_addresses(value):
    with pytest.raises(ValueError, match="WEB_PUBLIC_URL"):
        public_origin(value)


async def test_https_proxy_login_commands_and_logs_work_on_same_service(tmp_path):
    with CommandStore(tmp_path / "bot.sqlite3") as store:
        api = SimpleNamespace(set_title=AsyncMock(return_value="Новый стрим"))
        service = CommandService(store=store, events=api)
        app = create_app(service, "streamer", "secret", public_url=ORIGIN)
        async with TestClient(TestServer(app)) as client:
            headers = {"Host": HOST, "Origin": ORIGIN}
            response = await client.post("/api/login", json={"password":"secret"}, headers=headers)
            assert response.status == 200
            cookie = response.cookies["bot_session"]
            assert cookie["secure"] and cookie["httponly"] and cookie["samesite"] == "Strict"
            # Browser -> HTTPS proxy -> HTTP upstream, with its secure cookie forwarded.
            headers["Cookie"] = "bot_session=" + cookie.value
            response = await client.post("/api/execute", json={"command":"!t Новый стрим"}, headers=headers)
            assert response.status == 200
            assert "Новый стрим" in (await response.json())["replies"][0]
            api.set_title.assert_awaited_once_with("Новый стрим")
            assert (await client.patch("/api/bot", json={"enabled":False}, headers=headers)).status == 200
            assert not service.enabled
            assert (await client.patch("/api/bot", json={"enabled":True}, headers=headers)).status == 200
            response = await client.post("/api/commands", json={"kind":"text","name":"!hello","value":"Привет"}, headers=headers)
            assert response.status == 200 and store.get("hello") == "Привет"
            assert (await client.get("/api/audit", headers=headers)).status == 200
            assert (await client.get("/assets/fluttershy.webp", headers=headers)).status == 200
            assert (await client.get("/healthz", headers=headers)).status == 200
            assert (await client.get("/api/state", headers={"Host":HOST})).status == 401


async def test_proxy_headers_cannot_bypass_expected_domain_or_origin(tmp_path):
    with CommandStore(tmp_path / "bot.sqlite3") as store:
        service = CommandService(store=store)
        async with TestClient(TestServer(create_app(service, "streamer", "secret", public_url=ORIGIN))) as client:
            for headers in [
                {"Host":HOST,"Origin":"https://evil.test","X-Forwarded-Proto":"https"},
                {"Host":"evil.test","Origin":ORIGIN,"X-Forwarded-Host":HOST},
                {"Host":HOST,"Origin":"null"},
                {"Host":HOST,"Origin":"http://"+HOST},
            ]:
                assert (await client.post("/api/login", json={"password":"secret"}, headers=headers)).status == 403


async def test_local_mode_does_not_trust_forwarded_headers(tmp_path):
    with CommandStore(tmp_path / "bot.sqlite3") as store:
        async with TestClient(TestServer(create_app(CommandService(store=store), "streamer", "secret"))) as client:
            response = await client.post("/api/login", json={"password":"secret"},
                                         headers={"Origin":ORIGIN, "X-Forwarded-Host":HOST,"X-Forwarded-Proto":"https"})
            assert response.status == 403
            response = await client.post("/api/login", json={"password":"secret"})
            assert response.status == 200 and not response.cookies["bot_session"]["secure"]
