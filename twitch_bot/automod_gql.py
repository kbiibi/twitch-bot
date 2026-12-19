"""Experimental adapter for AutoMod controls only exposed by the Twitch dashboard."""
import aiohttp

from .automod import GQL_FIELDS
from .errors import UserError

URL = "https://gql.twitch.tv/gql"
UPDATE_HASH = "00e8646bd35b8796fd6aa63a268945c42d72dc8759615f18a1ba3714dd6d670c"
# The dashboard writes a complete detailedLevels object, including disabled filters.
LEVELS = (
    "ableismLevel", "aggressionLevel", "homophobiaLevel", "misogynyLevel",
    "nameCallingLevel", "profanityLevel", "racismLevel", "sexualityLevel",
    *GQL_FIELDS,
)
# Only the mutation's persisted query was supplied. Use an explicit query for reads.
READ_QUERY = """
query ChannelAutoModSettings($channelID: ID!) {
  channel(id: $channelID) {
    id
    autoModConfiguration {
      detailedLevels { %s }
    }
  }
}
""" % " ".join(LEVELS)


class AccessDenied(UserError):
    """HTTP rejection by the dashboard endpoint, independent of Helix scopes."""


async def _post(session, headers, operation):
    try:
        async with session.post(URL, headers=headers, json=[operation], allow_redirects=False) as response:
            if response.status in (401, 403):
                stage = "чтении" if operation["operationName"] == "ChannelAutoModSettings" else "сохранении"
                raise AccessDenied(f"Twitch GQL вернул HTTP {response.status} при {stage} AutoMod.")
            if response.status != 200:
                raise UserError(f"Twitch GQL вернул HTTP {response.status}. Проверьте настройки AutoMod.")
            batch = await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError):
        raise UserError("Не удалось получить ответ Twitch GQL. Проверьте AutoMod перед повтором.") from None

    if not isinstance(batch, list) or len(batch) != 1 or not isinstance(batch[0], dict):
        raise UserError("Неожиданный ответ Twitch GQL для AutoMod")
    item = batch[0]
    if item.get("errors") or not isinstance(item.get("data"), dict):
        # Raw GQL errors may contain request data. Never relay those to chat or the audit log.
        raise UserError(f"Twitch GQL не подтвердил операцию {operation['operationName']}. Проверьте AutoMod.")
    return item["data"]


def _levels(parent):
    config = parent.get("autoModConfiguration") if isinstance(parent, dict) else None
    levels = config.get("detailedLevels") if isinstance(config, dict) else None
    if not isinstance(levels, dict) or any(
        type(levels.get(key)) is not int or not 0 <= levels[key] <= 4 for key in LEVELS
    ):
        raise UserError("Twitch GQL не подтвердил все десять уровней AutoMod")
    return {key: levels[key] for key in LEVELS}


async def set_level(session, client_id, token, channel_id, field, level):
    headers = {"Client-Id": client_id, "Authorization": "OAuth " + token}
    data = await _post(session, headers, {
        "operationName": "ChannelAutoModSettings",
        "variables": {"channelID": channel_id},
        "query": READ_QUERY,
    })
    channel = data.get("channel")
    if not isinstance(channel, dict) or channel.get("id") != channel_id:
        raise UserError("Twitch GQL не подтвердил канал для AutoMod")
    wanted = _levels(channel)
    if wanted[field] == level:
        return
    wanted[field] = level
    # Twitch returns zero for disabled levels but the dashboard submits null.
    values = {key: value if value else None for key, value in wanted.items()}
    result = await _post(session, headers, {
        "operationName": "StandaloneUpdateAutoModLevels",
        "variables": {"input": {"channelID": channel_id, "detailedLevels": values}},
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": UPDATE_HASH}},
    })
    if _levels(result.get("updateAutoModLevels")) != wanted:
        raise UserError("Уровни AutoMod в ответе Twitch отличаются от запрошенных. Проверьте панель.")
