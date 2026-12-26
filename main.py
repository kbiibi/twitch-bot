"""Run: python main.py; local checks: python main.py --check."""
import argparse
import asyncio
from contextlib import suppress
import logging
import signal
import sys

import aiohttp

from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.auth import validate_bot_token
from twitch_bot.service import CommandService
from twitch_bot.instance import InstanceLock
from twitch_bot.custom_commands import CommandStore
from twitch_bot.moderation import TwitchModeration
from twitch_bot.helix import Helix
from twitch_bot.web import start_panel
from twitch_bot.chat_console import ChatConsole
from twitch_bot.chat_pin import ChatPin
from twitch_bot.unban_events import UnbanEvents

log = logging.getLogger("twitch_bot")


async def run(config):
    with InstanceLock(config.channel):
        await run_connected(config)


async def run_connected(config):
    with CommandStore(config.database) as store:
        await run_chat(config, store)


async def run_chat(config, store):
    store.bind_audit_channel(config.channel)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), trust_env=True) as session:
        identity = await validate_bot_token(config, session)
        moderator = TwitchModeration(config, session, identity)
        events = Helix(config, session, identity)
        unban_events = UnbanEvents(events,store)
        console = ChatConsole(config, events, identity, store=store, unban_events=unban_events)
        pinner = ChatPin(events)
        bot = StreamBot(config, CommandService(store=store, moderator=moderator, events=events, pinner=pinner), chat_console=console)
        console.attach(bot)
        log.info("Канал #%s · бот %s · команды модераторов %s · отключено команд: %d",
                 config.channel, "включён" if bot.service.enabled else "на паузе",
                 "включены" if bot.service.staff_chat_enabled else "отключены",
                 sum(not row["enabled"] for row in store.list_commands()))
        stopped = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with suppress(NotImplementedError):
                loop.add_signal_handler(sig, stopped.set)

        async def validate_hourly():
            while True:
                await asyncio.sleep(3600)
                try:
                    await validate_bot_token(config, session)
                except ValueError:
                    log.error("Проверка токена бота не пройдена; обновите .env и перезапустите бота")
                    stopped.set()
                    return
                except (aiohttp.ClientError, TimeoutError):
                    log.warning("Twitch временно недоступен при плановой проверке токена бота")

        panel = await start_panel(bot.service, config.channel, connected=lambda: bot.chat_connected, chat_console=console)
        connection = asyncio.create_task(bot.start())
        validation = asyncio.create_task(validate_hourly())
        unbans = asyncio.create_task(unban_events.run())
        stopping = asyncio.create_task(stopped.wait())
        try:
            done, _ = await asyncio.wait({connection, stopping}, return_when=asyncio.FIRST_COMPLETED)
            if connection in done:
                await connection
        finally:
            await panel.cleanup()
            for task in (connection, validation, stopping, unbans):
                task.cancel()
            await asyncio.gather(connection, validation, stopping, unbans, return_exceptions=True)


def main():
    parser = argparse.ArgumentParser(description="Twitch-бот с панелью управления")
    parser.add_argument("--check", action="store_true", help="Проверить конфигурацию без сети")
    args = parser.parse_args()
    try:
        config = Config.load()
        logging.basicConfig(level=config.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        logging.getLogger("twitchio").setLevel(logging.CRITICAL)
        if args.check:
            print("Конфигурация исправна. Токен и чат в этом режиме не проверяются.")
        else:
            asyncio.run(run(config))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f"Не удалось запустить бота ({type(exc).__name__}). Проверьте сеть, доступ и настройки.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
