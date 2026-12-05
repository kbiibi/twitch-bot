"""One-time manual Twitch login for the optional chat pin browser."""
import argparse
import asyncio
import json
from twitch_bot.config import Config
from twitch_bot.chat_pin import ChatPin
from twitch_bot.errors import UserError


async def login(config, *, diagnose=False, inspect_pin=None):
    pin=ChatPin(config,None)
    try:
        if inspect_pin:
            print(json.dumps(await pin.inspect_pin(inspect_pin), ensure_ascii=False, indent=2))
            return
        if diagnose:
            print(json.dumps(await pin.diagnose(), ensure_ascii=False, indent=2))
            return
        await pin.start(login=True)
        await pin.page.goto(pin.chat_url,wait_until='domcontentloaded')
        await asyncio.to_thread(input,'Войдите в Twitch аккаунтом модератора/стримера, откройте чат нужного канала, затем нажмите Enter: ')
        pin.check_channel()
        print('Профиль сохранён локально. Права закрепления проверяются при команде !закреп.')
    finally:
        await pin.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--inspect-pin',metavar='MESSAGE_ID',help='Проверить кнопки существующего сообщения без отправки и закрепления')
    modes.add_argument('--diagnose',action='store_true',help='Проверить браузер и чат без отправки сообщений')
    args=parser.parse_args()
    try:asyncio.run(login(Config.load(),diagnose=args.diagnose,inspect_pin=args.inspect_pin))
    except (ValueError,UserError) as exc:print(str(exc));raise SystemExit(1)
    except KeyboardInterrupt:pass
    except Exception as exc:print(f'Не удалось сохранить профиль ({type(exc).__name__}). Проверьте доступ и сеть.');raise SystemExit(1)
