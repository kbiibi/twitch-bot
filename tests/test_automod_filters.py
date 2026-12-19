from unittest.mock import AsyncMock, call

import pytest

from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore, RESERVED
from twitch_bot.errors import InputError, UserError
from twitch_bot.helix import AUTOMOD_SCOPE, Helix
from twitch_bot.service import CommandService, HELP

COMMANDS = {
    "амагр": "aggression", "аминв": "disability", "амизд": "bullying",
    "амгендерн": "sexuality_sex_or_gender", "амшов": "misogyny",
    "амраса": "race_ethnicity_or_religion", "аммат": "swearing", "амсекс": "sex_based_terms",
}
LEVELS = {field: i % 4 + 1 for i, field in enumerate(COMMANDS.values())}


@pytest.fixture
def service(tmp_path):
    api = Helix(Config("client", "token", "streamer"), None, {"user_id": "7", "scopes": [AUTOMOD_SCOPE]})
    api.channel_id = "42"
    api.request = AsyncMock()
    with CommandStore(tmp_path / "bot.db") as store:
        yield CommandService(store=store, events=api)


@pytest.mark.parametrize("name,field", COMMANDS.items())
@pytest.mark.parametrize("level", [0, 4])
async def test_change_one_filter_preserves_seven_others(service, name, field, level):
    assert name in RESERVED and "!" + name in HELP
    wanted = {**LEVELS, field: level}
    request = service.events.request
    request.side_effect = [
        {"data": [{**LEVELS, "overall_level": 2, "moderator_id": "7", "broadcaster_id": "42"}]},
        {"data": [{**wanted, "overall_level": None}]},
    ]
    command = f"!{name} {level}"
    assert await service.execute(command, actor_id="viewer") == []
    request.assert_not_awaited()
    reply = await service.execute(command, actor_id="mod", can_manage=True)
    assert f"уровень {level}" in reply[0]
    params = {"broadcaster_id": "42", "moderator_id": "7"}
    path = "/moderation/automod/settings"
    assert request.await_args_list == [
        call("GET", path, params=params, token="token"),
        call("PUT", path, params=params, token="token", body=wanted),
    ]
    entry = service.store.audit_entries()["entries"][0]
    assert entry["status"] == "success" and entry["target"] == "!" + name


@pytest.mark.parametrize("bad", ["", "-1", "5", "01", "0 1", "3.5", "офф"])
async def test_bad_level_ignored_before_request(service, bad):
    with pytest.raises(InputError):
        await service.execute("!амагр " + bad, actor_id="mod", can_manage=True)
    service.events.request.assert_not_awaited()


@pytest.mark.parametrize("bad", [{}, {"data": []}, {"data": [{"aggression": 1}]},
                                 {"data": [{**LEVELS, "swearing": False}]}])
async def test_incomplete_settings_never_overwritten(service, bad):
    service.events.request.return_value = bad
    with pytest.raises(UserError):
        await service.execute("!амагр 0", actor_id="mod", can_manage=True)
    assert service.events.request.await_count == 1
    assert service.events.request.await_args.args[0] == "GET"
    assert service.store.audit_entries()["entries"][0]["status"] == "failed"


async def test_unconfirmed_update_fails_even_if_only_other_level_differs(service):
    service.events.request.side_effect = [
        {"data": [LEVELS]}, {"data": [{**LEVELS, "aggression": 0, "disability": 0}]},
    ]
    with pytest.raises(UserError, match="не подтвердил"):
        await service.execute("!амагр 0", actor_id="mod", can_manage=True)
    assert service.store.audit_entries()["entries"][0]["status"] == "failed"


async def test_smart_filter_only_links_to_dashboard(service):
    assert await service.execute("!амумн 0", actor_id="viewer") == []
    reply = await service.execute("!амумн 0", actor_id="mod", can_manage=True)
    assert "не изменена" in reply[0] and "/u/streamer/settings/moderation" in reply[0]
    assert service.store.audit_entries()["total"] == 0
    service.events.request.assert_not_awaited()


async def test_scope_and_owner_identity_for_individual_levels(service):
    api = service.events
    api.bot_scopes.clear()
    with pytest.raises(UserError, match=AUTOMOD_SCOPE):
        await service.execute("!аммат 1", actor_id="mod", can_manage=True)
    api.request.assert_not_awaited()
    api.channel_token = "owner-token"
    api.owner_access = AsyncMock(return_value=("42", "owner-token"))
    api.request.side_effect = [{"data": [LEVELS]}, {"data": [{**LEVELS, "swearing": 1}]}]
    await service.execute("!аммат 1", actor_id="mod", can_manage=True)
    api.owner_access.assert_awaited_once_with(AUTOMOD_SCOPE)
    for request in api.request.await_args_list:
        assert request.kwargs["params"] == {"broadcaster_id": "42", "moderator_id": "42"}
        assert request.kwargs["token"] == "owner-token"
