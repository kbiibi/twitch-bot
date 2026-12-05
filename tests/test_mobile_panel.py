"""Opt-in LAN listeners keep password and origin boundaries on both interfaces."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.service import CommandService
from twitch_bot.web import create_app, mobile_address, start_panel


@pytest.mark.parametrize("host", ["0.0.0.0", "127.0.0.1", "8.8.8.8", "localhost", "::", "169.254.1.1"])
def test_mobile_bind_requires_private_interface(monkeypatch, host):
    monkeypatch.setenv("WEB_MOBILE_ENABLED", "1")
    monkeypatch.setenv("WEB_MOBILE_HOST", host)
    with pytest.raises(ValueError, match="WEB_MOBILE_HOST"):
        mobile_address()


def test_mobile_is_explicitly_opt_in_and_accepts_private_address(monkeypatch):
    monkeypatch.delenv("WEB_MOBILE_ENABLED", raising=False)
    assert mobile_address() is None
    monkeypatch.setenv("WEB_MOBILE_ENABLED", "1")
    monkeypatch.setenv("WEB_MOBILE_HOST", "192.168.1.23")
    monkeypatch.setenv("WEB_MOBILE_PORT", "8081")
    assert mobile_address() == ("192.168.1.23", 8081)
    monkeypatch.setenv("WEB_MOBILE_PORT", "80")
    with pytest.raises(ValueError, match="WEB_MOBILE_PORT"):
        mobile_address()


async def test_lan_password_origin_host_and_public_cookie_boundaries(tmp_path):
    public_host = "panel.example.test"
    lan_host = "192.168.1.23:8081"
    with CommandStore(tmp_path / "db") as store:
        app = create_app(CommandService(store=store), "streamer", "secret",
                         public_url="https://" + public_host, local_hosts={lan_host})
        async with TestClient(TestServer(app)) as client:
            assert (await client.get("/api/state", headers={"Host": lan_host})).status == 401
            for host, origin in [("evil.test", "http://evil.test"),
                                 (lan_host, "http://evil.test"),
                                 (lan_host, "https://" + public_host)]:
                assert (await client.post("/api/login", json={"password": "secret"},
                                         headers={"Host": host, "Origin": origin})).status == 403
            response = await client.post("/api/login", json={"password": "secret"},
                                         headers={"Host": lan_host, "Origin": "http://" + lan_host})
            assert response.status == 200
            cookie = response.cookies["bot_session"]
            assert cookie["httponly"] and cookie["samesite"] == "Strict" and not cookie["secure"]
            headers = {"Host": lan_host, "Cookie": "bot_session=" + cookie.value}
            assert (await client.get("/api/state", headers=headers)).status == 200
            assert (await client.patch("/api/bot", json={"enabled": False},
                                      headers={**headers, "Origin": "http://" + lan_host})).status == 200
            response = await client.post("/api/login", json={"password": "secret"},
                                         headers={"Host": public_host, "Origin": "https://" + public_host})
            assert response.status == 200 and response.cookies["bot_session"]["secure"]


async def test_local_and_mobile_sites_share_runner_and_clean_up(tmp_path, monkeypatch, unused_tcp_port_factory):
    from aiohttp import ClientSession
    import twitch_bot.web as panel
    local_port, phone_port = unused_tcp_port_factory(), unused_tcp_port_factory()
    monkeypatch.setenv("WEB_PASSWORD", "secret")
    monkeypatch.setenv("WEB_HOST", "127.0.0.1")
    monkeypatch.setenv("WEB_PORT", str(local_port))
    monkeypatch.delenv("WEB_PUBLIC_URL", raising=False)
    monkeypatch.setattr(panel, "mobile_address", lambda: ("127.0.0.1", phone_port))
    with CommandStore(tmp_path / "db") as store:
        runner = await start_panel(CommandService(store=store), "streamer")
        try:
            async with ClientSession() as client:
                for port in (local_port, phone_port):
                    assert (await client.get(f"http://127.0.0.1:{port}/healthz")).status == 200
                    assert (await client.get(f"http://127.0.0.1:{port}/healthz", headers={"Host": "evil.test"})).status == 403
        finally:
            await runner.cleanup()
        assert not runner.sites


async def test_launcher_delivery_failure_does_not_reexecute_action(tmp_path):
    api = SimpleNamespace(set_title=AsyncMock(return_value="Новый стрим"))
    console = SimpleNamespace(send=AsyncMock(side_effect=UserError("Нет соединения")))
    with CommandStore(tmp_path / "db") as store:
        service = CommandService(store=store, events=api)
        async with TestClient(TestServer(create_app(service, "streamer", "secret", chat_console=console))) as client:
            await client.post("/api/login", json={"password": "secret"})
            response = await client.post("/api/execute", json={"command": "!t Новый стрим", "send_reply": True})
            assert response.status == 200
            data = await response.json()
            assert data["executed"] and not data["sent"] and data["sent_count"] == 0
            assert data["replies"] and "Нет соединения" in data["delivery_error"]
            api.set_title.assert_awaited_once_with("Новый стрим")
            console.send.assert_awaited_once()


async def test_launcher_sends_once_and_rejects_invalid_flag(tmp_path):
    console = SimpleNamespace(send=AsyncMock())
    with CommandStore(tmp_path / "db") as store:
        store.add("hello", "Привет", "web")
        async with TestClient(TestServer(create_app(CommandService(store=store), "streamer", "secret", chat_console=console))) as client:
            await client.post("/api/login", json={"password": "secret"})
            response = await client.post("/api/execute", json={"command": "!hello", "send_reply": "yes"})
            assert response.status == 400
            console.send.assert_not_awaited()
            response = await client.post("/api/execute", json={"command": "!hello", "send_reply": True})
            data = await response.json()
            assert data["sent"] and data["sent_count"] == 1 and "delivery_error" not in data
            console.send.assert_awaited_once_with("Привет", "bot")


async def test_launcher_action_response_uses_me_transport_end_to_end(tmp_path):
    from twitch_bot.chat_console import ChatConsole
    from twitch_bot.config import Config
    config = Config('client', 'secret', 'streamer')
    channel = SimpleNamespace(send=AsyncMock(), send_me=AsyncMock())
    console = ChatConsole(config, None, {'login': 'bot', 'user_id': '1'})
    console.attach(SimpleNamespace(chat_connected=True, get_channel=lambda name: channel))
    with CommandStore(tmp_path / 'db') as store:
        store.add('wave', 'машет чату', 'web')
        store.set_options('wave', {'response_type': 'action'})
        async with TestClient(TestServer(create_app(CommandService(store=store), 'streamer', 'secret', chat_console=console))) as client:
            await client.post('/api/login', json={'password': 'secret'})
            response = await client.post('/api/execute', json={'command': '!wave', 'send_reply': True})
            assert response.status == 200
            data = await response.json()
            assert data['executed'] and data['sent'] and data['sent_count'] == 1
            channel.send_me.assert_awaited_once_with('машет чату')
            channel.send.assert_not_awaited()


@pytest.mark.parametrize('confirmed,expected', [(False, False), (True, True)])
@pytest.mark.parametrize('deliver', [False, True])
async def test_launcher_distinguishes_confirmed_silent_result_from_no_execution(tmp_path, confirmed, expected, deliver):
    from twitch_bot.command_templates import CommandResult
    with CommandStore(tmp_path / 'db') as store:
        service = CommandService(store=store)
        service.execute = AsyncMock(return_value=CommandResult([]) if confirmed else [])
        async with TestClient(TestServer(create_app(service, 'streamer', 'secret'))) as client:
            await client.post('/api/login', json={'password': 'secret'})
            response = await client.post('/api/execute', json={'command': '!silent', 'send_reply': deliver})
            data = await response.json()
            assert response.status == 200
            assert data['executed'] is expected and data['replies'] == []
            assert 'delivery_error' not in data
            service.execute.assert_awaited_once()
