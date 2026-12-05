"""Only the bot's own OAuth token is needed for reading and sending chat."""
import aiohttp


async def validate_bot_token(config, session):
    async with session.get("https://id.twitch.tv/oauth2/validate", headers={
        "Authorization": f"OAuth {config.bot_token}"
    }) as response:
        if response.status == 401:
            raise ValueError("Токен бота недействителен или истёк; обновите TWITCH_BOT_TOKEN")
        if response.status != 200:
            raise aiohttp.ClientError("Сервис проверки токена Twitch временно недоступен")
        data = await response.json()
    if data.get("client_id") != config.client_id or not data.get("user_id"):
        raise ValueError("Токен бота должен быть пользовательским токеном указанного TWITCH_CLIENT_ID")
    missing = {"chat:read", "chat:edit"} - set(data.get("scopes", []))
    if missing:
        raise ValueError("В токене бота не хватает прав: " + ", ".join(sorted(missing)))

    return data
