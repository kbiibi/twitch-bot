"""Local HTTP coverage of the Helix -> IGDB -> Helix category update."""
from datetime import datetime, timezone
from types import SimpleNamespace

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from twitch_bot import igdb
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import InputError, UserError
from twitch_bot.helix import Helix
from twitch_bot.service import CommandService


def release(game_id, year):
    return {"id": game_id, "first_release_date": int(datetime(year, 1, 1, tzinfo=timezone.utc).timestamp())}


@pytest.fixture
async def catalog(monkeypatch):
    state = SimpleNamespace(
        games=[{"id": "30", "name": "DOOM", "igdb_id": "3"},
               {"id": "20", "name": "DOOM", "igdb_id": "2"},
               {"id": "10", "name": "DOOM Eternal", "igdb_id": "1"}],
        dates=[release(2, 1993), release(3, 2016)], tokens=0, lookups=[], updates=[], failures=[])

    async def handle(req):
        if req.path == "/oauth":
            assert not req.query and "Authorization" not in req.headers
            assert dict(await req.post()) == {"client_id": "client", "client_secret": "app-secret",
                                              "grant_type": "client_credentials"}
            state.tokens += 1
            return web.json_response({"access_token": f"app-{state.tokens}", "expires_in": 3600})
        if req.path == "/igdb":
            assert req.headers["Client-ID"] == "client"
            assert req.headers["Authorization"] == f"Bearer app-{state.tokens}"
            state.lookups.append(await req.text())
            if state.failures:
                return web.Response(status=state.failures.pop(0), text="private data")
            return web.json_response(state.dates)
        assert req.headers["Authorization"] == "Bearer owner"
        if req.path == "/games":
            if "id" in req.query:
                return web.json_response({"data": [g for g in state.games if g["id"] in req.query.getall("id")]})
            found = [g for g in state.games if g["name"].casefold() == req.query["name"].casefold()]
            return web.json_response({"data": found[:1]})
        if req.path == "/search/categories":
            return web.json_response({"data": [{"id": g["id"], "name": g["name"]} for g in state.games]})
        assert req.method == "PATCH" and req.path == "/channels"
        state.updates.append(await req.json())
        return web.Response(status=204)

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        monkeypatch.setattr(igdb, "TOKEN_URL", str(server.make_url("/oauth")))
        monkeypatch.setattr(igdb, "GAMES_URL", str(server.make_url("/igdb")))
        def client(secret="app-secret"):
            api = Helix(Config("client", "owner", "streamer", client_secret=secret), session,
                        {"user_id": "42", "scopes": ["channel:manage:broadcast"]})
            api.base_url, api.channel_id = str(server.make_url("/")).rstrip("/"), "42"
            return api
        state.client = client
        yield state


async def test_homonyms_resolve_by_utc_year_for_direct_and_saved_commands(catalog, tmp_path):
    with CommandStore(tmp_path / "db") as store:
        service = CommandService(store=store, events=catalog.client())
        store.add_category("old", "doom 1993", "mod")
        assert await service.execute("!old", actor_id="viewer") == []
        assert catalog.tokens == 0
        for cmd, expected in [("!old", "DOOM (1993)"), ("!g DOOM (2016)", "DOOM (2016)")]:
            assert await service.execute(cmd, actor_id="mod", can_manage=True) == [
                "Категория стрима изменена: " + expected]
    assert catalog.tokens == 1
    assert catalog.updates == [{"game_id": "20"}, {"game_id": "30"}]
    assert len(catalog.lookups) == 2
    assert all("where id = (2,3)" in query for query in catalog.lookups)


@pytest.mark.parametrize("query", ["DOOM (2024)", "DOOM 2006", "DOOM (2019)", "DOOM (1993)"])
async def test_no_guessing_from_names_or_unconfirmed_dates(catalog, query):
    catalog.dates = [release(3, 1993), release(2, 1993), release(1, 2024)]
    with pytest.raises(InputError):
        await catalog.client().set_category(query)
    assert not catalog.updates


async def test_explicit_among_us_year_overrides_default_id(catalog):
    catalog.games = [{"name": "Among Us", "id": "510218", "igdb_id": "2"},
                     {"name": "Among Us (2021)", "id": "99", "igdb_id": "3"}]
    catalog.dates = [release(2, 2018), release(3, 2021)]
    assert await catalog.client().set_category("Among Us (2021)") == "Among Us (2021)"
    assert catalog.updates == [{"game_id": "99"}]


async def test_no_secret_needed_for_literal_numeric_title(catalog):
    api = catalog.client("")
    catalog.games.append({"id": "4", "name": "Battlefield 2042"})
    assert await api.set_category("battlefield 2042") == "Battlefield 2042"
    with pytest.raises(UserError, match="IGDB") as exc:
        await api.set_category("DOOM (2016)")
    assert "TWITCH_CLIENT_SECRET" in exc.value.hint
    assert catalog.tokens == 0 and catalog.updates == [{"game_id": "4"}]


async def test_unauthorized_refreshes_once_and_does_not_repeat_update(catalog):
    catalog.failures = [401]
    await catalog.client().set_category("DOOM (1993)")
    assert catalog.tokens == 2 and catalog.updates == [{"game_id": "20"}]


@pytest.mark.parametrize("failures", [[401, 401], [429], [503]])
async def test_igdb_failure_never_changes_category(catalog, failures):
    catalog.failures = failures.copy()
    with pytest.raises(UserError) as error:
        await catalog.client().set_category("DOOM (2016)")
    assert len(catalog.lookups) == len(failures)
    assert "private data" not in str(error.value)
    assert not catalog.updates


async def test_missing_igdb_links_never_trigger_name_fallback(catalog):
    catalog.games = [{"id": "3", "name": "DOOM", "igdb_id": ""}]
    with pytest.raises(InputError):
        await catalog.client().set_category("DOOM (2016)")
    assert not catalog.updates and not catalog.lookups


def test_secret_is_optional_and_private(monkeypatch):
    for key, value in {"TWITCH_CLIENT_ID": "id", "TWITCH_CHANNEL": "channel",
                       "TWITCH_BOT_TOKEN": "bot", "TWITCH_CLIENT_SECRET": " app-secret "}.items():
        monkeypatch.setenv(key, value)
    config = Config.load()
    assert config.client_secret == "app-secret"
    assert "app-secret" not in repr(config)


@pytest.mark.parametrize("command", ["!g DOOM (2016)", "!doom", "!mc"])
async def test_chat_category_errors_only_reach_console(command, tmp_path, caplog):
    from unittest.mock import AsyncMock
    from twitch_bot.bot import StreamBot

    channel = SimpleNamespace(name="streamer", send=AsyncMock())
    message = SimpleNamespace(content=command, echo=False, channel=channel, tags={},
                              author=SimpleNamespace(name="mod", id="12", is_mod=True))
    with CommandStore(tmp_path / "db") as store:
        store.add_category("doom", "DOOM (2016)", "mod")
        api = SimpleNamespace(set_category=AsyncMock(side_effect=[
            UserError("IGDB недоступна", hint="Проверьте TWITCH_CLIENT_SECRET"),
            InputError("Год выпуска не подтверждён"), "DOOM (2016)"]))
        bot = SimpleNamespace(config=Config("client", "token", "streamer"),
                              service=CommandService(store=store, events=api))
        await StreamBot.event_message(bot, message)
        await StreamBot.event_message(bot, message)
        channel.send.assert_not_awaited()
        assert "IGDB недоступна" in caplog.text and "TWITCH_CLIENT_SECRET" in caplog.text
        assert "Год выпуска не подтверждён" in caplog.text
        await StreamBot.event_message(bot, message)
        channel.send.assert_awaited_once_with("Категория стрима изменена: DOOM (2016)")
