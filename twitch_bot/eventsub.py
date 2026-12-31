"""One subscription per WebSocket, with Twitch-directed session transfers."""
from urllib.parse import urlsplit

from .errors import UserError

ENDPOINT = "wss://eventsub.wss.twitch.tv/ws"


async def connect(api, url, subscription=None, token=None):
    parsed = urlsplit(url)
    if (parsed.scheme != "wss" or parsed.hostname != "eventsub.wss.twitch.tv"
            or parsed.username is not None or parsed.password is not None or parsed.port not in {None, 443}):
        raise UserError("Некорректный адрес EventSub")
    ws = await api.session.ws_connect(url, max_msg_size=1024 * 1024)
    try:
        welcome = await ws.receive_json(timeout=20)
        if welcome.get("metadata", {}).get("message_type") != "session_welcome":
            raise UserError("Нет приветствия EventSub")
        session = welcome.get("payload", {}).get("session", {})
        session_id = session.get("id")
        if not isinstance(session_id, str) or not session_id:
            raise UserError("Нет ID сессии EventSub")
        if subscription:
            result = await api.request("POST", "/eventsub/subscriptions", token=token, body={
                **subscription, "transport": {"method": "websocket", "session_id": session_id}})
            subscriptions = result.get("data", [])
            if not any(row.get("status") == "enabled" and row.get("type") == subscription["type"]
                       for row in subscriptions):
                raise UserError("Twitch не подтвердил подписку EventSub")
        keepalive = session.get("keepalive_timeout_seconds", 10)
        timeout = (keepalive if isinstance(keepalive, int) and 5 <= keepalive <= 600 else 10) + 10
        return ws, timeout
    except BaseException:
        await ws.close()
        raise


async def consume(api, connection, record):
    """Own and close the socket. Return on revocation, raise on connection loss."""
    ws, timeout = connection
    try:
        while True:
            message = await ws.receive_json(timeout=timeout)
            kind = message.get("metadata", {}).get("message_type")
            if kind == "session_reconnect":
                url = message.get("payload", {}).get("session", {}).get("reconnect_url")
                # Keep the original open through the handshake. Twitch transfers the subscription.
                old = ws
                ws, timeout = await connect(api, url)
                try:
                    for _ in range(128):
                        try:
                            queued = await old.receive_json(timeout=.05)
                        except Exception:
                            break
                        record(queued)
                finally:
                    await old.close()
            elif kind == "revocation":
                return
            elif kind == "notification":
                record(message)
    finally:
        await ws.close()
