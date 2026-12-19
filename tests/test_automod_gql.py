"""Exercise the chat and panel paths against a local Twitch GraphQL stand-in."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from twitch_bot import automod_gql
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore, RESERVED
from twitch_bot.errors import InputError, UserError
from twitch_bot.helix import AUTOMOD_SCOPE, Helix
from twitch_bot.service import CommandService, HELP

# Shape and levels from ChannelAutoModSettings, without account metadata.
LEVELS = {
    "ableismLevel": 1, "aggressionLevel": 1, "homophobiaLevel": 1,
    "misogynyLevel": 0, "nameCallingLevel": 0, "profanityLevel": 0,
    "racismLevel": 1, "sexualHarassmentLevel": 0, "sexualityLevel": 0,
    "smartDetectionLevel": 0,
}
COMMANDS = {"амумн": "smartDetectionLevel", "амдом": "sexualHarassmentLevel"}


def configuration(levels):
    return {"autoModConfiguration": {
        "isEnabled": True, "overallLevel": None,
        "detailedLevels": {**levels, "__typename": "DetailedAutoModConfiguration"},
    }}


def read(levels, channel="42"):
    return [{"data": {"channel": {"id": channel, **configuration(levels)}}}]


def updated(levels):
    return [{"data": {"updateAutoModLevels": configuration(levels)}}]


@pytest.fixture
async def gql(tmp_path, monkeypatch):
    requests, responses = [], []

    async def handle(request):
        requests.append((request.headers, await request.json()))
        if not responses:
            return web.Response(status=500)
        result = responses.pop(0)
        if isinstance(result, web.Response):
            return result
        if isinstance(result, int):
            return web.Response(status=result)
        return web.json_response(result)

    validations = []

    async def validate(request):
        validations.append(request.headers["Authorization"])
        return web.json_response({"client_id": "client"})

    app = web.Application()
    app.router.add_get("/validate", validate)
    app.router.add_post("/gql", handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        monkeypatch.setattr(automod_gql, "VALIDATE_URL", str(server.make_url("/validate")))
        monkeypatch.setattr(automod_gql, "URL", str(server.make_url("/gql")))
        api = Helix(Config("client", "bot-token", "streamer"), session,
                    {"user_id": "7", "scopes": [AUTOMOD_SCOPE]})
        api.channel_id = "42"
        api.request = AsyncMock(side_effect=AssertionError("Unexpected Helix request"))
        with CommandStore(tmp_path / "bot.db") as store:
            yield SimpleNamespace(service=CommandService(store=store, events=api),
                                  requests=requests, responses=responses, validations=validations)


@pytest.mark.parametrize("command,field", COMMANDS.items())
@pytest.mark.parametrize("level", range(5))
async def test_change_single_level(gql, command, field, level):
    assert command in RESERVED and "!" + command in HELP
    before = {**LEVELS, "smartDetectionLevel": 2, "sexualHarassmentLevel": 3, field: 0 if level else 2}
    after = {**before, field: level}
    gql.responses.extend([read(before), updated(after)])
    reply = await gql.service.execute(f"!{command} {level}", actor_id="mod", can_manage=True)
    assert f"уровень {level}" in reply[0]
    (headers, [query]), (write_headers, [mutation]) = gql.requests
    for h in (headers, write_headers):
        assert h["Authorization"] == "OAuth bot-token"
        assert h["Client-Id"] == "client"
    assert query["operationName"] == "ChannelAutoModSettings"
    assert query["variables"] == {"channelID": "42"}
    assert "query" not in query
    assert query["extensions"] == {"persistedQuery": {
        "version": 1, "sha256Hash": "c75933902889f6f788df90e3c2b4ce5e98ae34740842a6db36375ca56e6d41d5",
    }}
    assert mutation["operationName"] == "StandaloneUpdateAutoModLevels"
    assert mutation["extensions"]["persistedQuery"] == {
        "version": 1, "sha256Hash": "00e8646bd35b8796fd6aa63a268945c42d72dc8759615f18a1ba3714dd6d670c",
    }
    assert mutation["variables"]["input"] == {
        "channelID": "42", "detailedLevels": {k: v or None for k, v in after.items()},
    }
    entry = gql.service.store.audit_entries()["entries"][0]
    assert entry["target"] == "!" + command and entry["status"] == "success"


@pytest.mark.parametrize("command", COMMANDS)
async def test_guards_prevent_requests(gql, command):
    service = gql.service
    content = f"!{command} 2"
    assert await service.execute(content, actor_id="viewer") == []
    for invalid in ["", "5", "3.5", "-1", "0 1"]:
        with pytest.raises(InputError):
            await service.execute(f"!{command} {invalid}", actor_id="mod", can_manage=True)
    service.store.set_command_enabled(command, False)
    assert await service.execute(content, actor_id="mod", can_manage=True) == []
    service.store.set_command_enabled(command, True)
    service.events.bot_scopes.clear()
    with pytest.raises(UserError, match=AUTOMOD_SCOPE):
        await service.execute(content, actor_id="mod", can_manage=True)
    assert not gql.requests


@pytest.mark.parametrize("response", [
    429, [], [None], read(LEVELS, "other"), read({}),
    read({**LEVELS, "smartDetectionLevel": False}), read({**LEVELS, "aggressionLevel": 5}),
    [{"data": {"channel": None}}], [{**read(LEVELS)[0], "errors": [{"message": "private"}]}],
])
async def test_failed_read_never_writes(gql, response):
    gql.responses.append(response)
    with pytest.raises(UserError) as exc:
        await gql.service.execute("!амумн 2", actor_id="mod", can_manage=True)
    assert "private" not in str(exc.value)
    assert len(gql.requests) == 1
    assert gql.service.store.audit_entries()["entries"][0]["status"] == "failed"


@pytest.mark.parametrize("result", [
    500, [{"errors": [{"message": "private"}]}], updated(LEVELS),
    updated({**LEVELS, "smartDetectionLevel": 2, "aggressionLevel": 0}),
])
async def test_failed_write_never_retries_or_confirms(gql, result):
    gql.responses.extend([read(LEVELS), result])
    with pytest.raises(UserError):
        await gql.service.execute("!амумн 2", actor_id="web", source="panel", can_manage=True)
    assert len(gql.requests) == 2
    entry = gql.service.store.audit_entries()["entries"][0]
    assert entry["status"] == "failed" and "private" not in str(entry)


async def test_owner_fallback_and_no_rewrite_if_already_set(gql):
    api = gql.service.events
    api.bot_scopes.clear()
    api.channel_token = "owner-token"
    api.owner_access = AsyncMock(return_value=("42", "owner-token"))
    gql.responses.append(read(LEVELS))
    assert await gql.service.execute("!амдом 0", actor_id="web", source="panel", can_manage=True)
    api.owner_access.assert_awaited_once_with(AUTOMOD_SCOPE)
    assert len(gql.requests) == 1
    assert gql.requests[0][0]["Authorization"] == "OAuth owner-token"


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("writing", [False, True])
@pytest.mark.parametrize("helix_ok", [False, True])
async def test_gql_denial_checks_same_identity_without_retry(gql, status, writing, helix_ok):
    from twitch_bot.automod import HELIX_FIELDS
    api = gql.service.events
    if writing:
        gql.responses.append(read(LEVELS))
    gql.responses.append(status)
    api.request = AsyncMock(return_value={"data": [dict.fromkeys(HELIX_FIELDS, 1)]},
                            side_effect=None if helix_ok else UserError("private"))
    with pytest.raises(UserError) as exc:
        await gql.service.execute("!амумн 1", actor_id="mod", can_manage=True)
    message = str(exc.value)
    assert f"HTTP {status}" in message
    assert ("сохранении" if writing else "чтении") in message
    assert ("работает с тем же токеном" if helix_ok else "не удалось") in message
    assert "private" not in message and "bot-token" not in message
    assert len(gql.requests) == (2 if writing else 1)
    api.request.assert_awaited_once_with("GET", "/moderation/automod/settings",
                                        params={"broadcaster_id": "42", "moderator_id": "7"}, token="bot-token")
    assert gql.service.store.audit_entries()["entries"][0]["status"] == "failed"


@pytest.mark.parametrize("command", COMMANDS)
async def test_gql_error_logged_to_console_only(gql, command, caplog):
    from twitchio import Message
    from twitch_bot.bot import StreamBot

    gql.responses.append(403)
    gql.service.events.request = AsyncMock(side_effect=UserError("private"))
    channel = SimpleNamespace(name="streamer", send=AsyncMock())
    bot = SimpleNamespace(config=gql.service.events.config, service=gql.service)
    author = SimpleNamespace(id="9", name="mod", is_mod=True)
    message = Message(content=f"!{command} 1", author=author, channel=channel, tags={})
    await StreamBot.event_message(bot, message)
    channel.send.assert_not_awaited()
    assert f"!{command}" in caplog.text and "HTTP 403" in caplog.text
    assert "private" not in caplog.text and "bot-token" not in caplog.text
    assert gql.service.store.audit_entries()["entries"][0]["status"] == "failed"


async def test_separate_credentials(gql, monkeypatch):
    api = gql.service.events
    for key, value in {"TWITCH_CLIENT_ID": "client", "TWITCH_BOT_TOKEN": "bot-token",
                       "TWITCH_CHANNEL": "streamer", "TWITCH_GQL_CLIENT_ID": "other",
                       "TWITCH_GQL_TOKEN": "OAuth separate-token"}.items():
        monkeypatch.setenv(key, value)
    api.config = Config.load()
    assert "separate-token" not in repr(api.config)
    api.bot_scopes.clear()
    gql.responses.extend([read(LEVELS), updated({**LEVELS, "smartDetectionLevel": 2}), 401])
    await api.set_automod_filter("smartDetectionLevel", 2)
    with pytest.raises(UserError, match="401"):
        await api.set_automod_filter("sexualHarassmentLevel", 1)
    assert len(gql.requests) == 3
    for headers, _ in gql.requests:
        assert headers["Authorization"] == "OAuth separate-token"
        assert headers["Client-Id"] == "other"
    api.request.assert_not_awaited()
    api.bot_scopes.add(AUTOMOD_SCOPE)
    assert await api.moderator_access(AUTOMOD_SCOPE) == ("42", "bot-token", "7")


@pytest.mark.parametrize("options", [{"gql_client_id": "other"}, {"gql_token": "secret"}])
async def test_incomplete_gql_pair_rejected_locally(gql, options):
    api = gql.service.events
    api.config = Config("client", "bot-token", "streamer", **options)
    with pytest.raises(UserError, match="TWITCH_GQL_TOKEN"):
        await api.set_automod_filter("smartDetectionLevel", 1)
    assert not gql.requests


@pytest.mark.parametrize("client,expected", [("client", "ID совпадает"), ("other", "ID не совпадает")])
async def test_console_diagnostics(gql, caplog, client, expected):
    gql.service.events.config = Config("client", "bot-token", "streamer",
                                       gql_client_id=client, gql_token="test-secret")
    gql.responses.append(web.json_response({
        "error": "Unauthorized", "message": "private test-secret",
        "extensions": {"requestID": "01SAFEID"},
    }, status=401))
    with pytest.raises(UserError):
        await gql.service.execute("!амумн 2", actor_id="mod", can_manage=True)
    assert gql.validations == ["OAuth test-secret"]
    for text in ("ChannelAutoModSettings", "HTTP 401", "Unauthorized", "01SAFEID", expected):
        assert text in caplog.text
    assert "test-secret" not in caplog.text and "private" not in caplog.text
    assert "01SAFEID" not in str(gql.service.store.audit_entries())
