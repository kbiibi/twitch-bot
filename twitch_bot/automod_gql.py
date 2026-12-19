"""Experimental adapter for AutoMod controls only exposed by the Twitch dashboard."""
import logging
import re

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


VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"
log = logging.getLogger(__name__)
# Only known labels may reach the console, never arbitrary server text.
REASONS = {
    "unauthorized": "Unauthorized", "forbidden": "Forbidden",
    "unauthenticated": "Unauthenticated", "invalid oauth token": "Invalid OAuth token",
    "invalid token": "Invalid token", "invalid client id": "Invalid Client ID",
    "client id and oauth token do not match": "Client ID and OAuth token do not match",
    "invalid authorization token": "Invalid authorization token",
    "persistedquerynotfound": "PersistedQueryNotFound", "access denied": "Access denied",
    "integrity check failed": "Integrity check failed",
}


async def _validate(session, headers):
    try:
        async with session.get(VALIDATE_URL, headers={"Authorization": headers["Authorization"]},
                               allow_redirects=False, timeout=5) as response:
            if response.status == 401:
                return "validate отклонил токен (401)"
            if response.status != 200:
                return f"validate недоступен (HTTP {response.status})"
            data = await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return "проверка токена недоступна"
    client = data.get("client_id") if isinstance(data, dict) else None
    if not isinstance(client, str) or not client:
        return "validate не вернул Client ID"
    match = "совпадает" if client == headers["Client-Id"] else "не совпадает"
    return f"токен действителен, Client ID {match}"


def _diagnostic(response, payload, headers):
    item = payload[0] if isinstance(payload, list) and payload else payload
    item = item if isinstance(item, dict) else {}
    errors = item.get("errors")
    error = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
    ext = item.get("extensions")
    ext = ext if isinstance(ext, dict) else {}
    detail = error.get("extensions")
    detail = detail if isinstance(detail, dict) else {}
    request_id = (ext.get("requestID") or detail.get("requestID") or item.get("requestID")
                  or response.headers.get("X-Request-ID") or response.headers.get("Request-ID"))
    if (not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", request_id)
            or headers["Authorization"].removeprefix("OAuth ") in request_id):
        request_id = "нет"
    for value in (detail.get("code"), error.get("message"), item.get("message"), item.get("error")):
        if isinstance(value, str) and value.casefold() in REASONS:
            return REASONS[value.casefold()], request_id
    return "причина не распознана", request_id


async def _post(session, headers, operation):
    name = operation["operationName"]
    try:
        async with session.post(URL, headers=headers, json=[operation], allow_redirects=False) as response:
            status = response.status
            try:
                batch = await response.json(content_type=None)
            except (ValueError, aiohttp.ClientPayloadError):
                batch = None
            reason, request_id = _diagnostic(response, batch, headers)
    except (aiohttp.ClientError, TimeoutError, ValueError):
        raise UserError(f"Нет ответа Twitch GQL для {name}. Проверьте AutoMod перед повтором.") from None

    if status == 200 and isinstance(batch, list) and len(batch) == 1 and isinstance(batch[0], dict):
        item = batch[0]
        if not item.get("errors") and isinstance(item.get("data"), dict):
            return item["data"]

    validation = ""
    if status in (401, 403) or reason in ("Unauthorized", "Forbidden", "Unauthenticated"):
        validation = " · " + await _validate(session, headers)
    log.error("AutoMod GQL %s · HTTP %s · %s · Request ID %s%s", name, status, reason, request_id, validation)
    if status in (401, 403):
        stage = "чтении" if name == "ChannelAutoModSettings" else "сохранении"
        raise AccessDenied(f"Twitch GQL вернул HTTP {status} при {stage} AutoMod.")
    raise UserError(f"Twitch GQL не подтвердил операцию {name} (HTTP {status}). Проверьте AutoMod.")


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
