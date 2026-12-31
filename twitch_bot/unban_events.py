"""Optional read-only EventSub subscription for unbans, which IRC does not emit."""
import asyncio
from collections import deque
import logging
import re

import aiohttp

from .errors import UserError
from . import eventsub

log=logging.getLogger(__name__)
ENDPOINT = eventsub.ENDPOINT
RELEASE_ACTIONS = {
    'unban': 'Разбан зрителя',
    'untimeout': 'Снятие таймаута',
    'shared_chat_unban': 'Разбан зрителя',
    'shared_chat_untimeout': 'Снятие таймаута',
}
MODERATOR_SCOPE_GROUPS = (
    *({'moderator:read:' + name, 'moderator:manage:' + name}
      for name in ('blocked_terms', 'chat_settings', 'unban_requests', 'banned_users', 'chat_messages', 'warnings')),
    {'moderator:read:moderators'},
    {'moderator:read:vips'},
)


class UnbanEvents:
    def __init__(self, api, store):
        self.api,self.store=api,store
        self.channel_id=None
        self.token=None
        self.moderator_mode=False
        self.connected=False
        self.status_message="Разбаны Twitch: подключение…"
        self.seen=set()
        self.order=deque()

    def record(self, message):
        if not isinstance(message,dict):return
        metadata=message.get('metadata',{})
        payload=message.get('payload',{})
        if not isinstance(metadata,dict) or not isinstance(payload,dict):return
        subscription,event=payload.get('subscription',{}),payload.get('event',{})
        if not isinstance(subscription,dict) or not isinstance(event,dict):return
        if metadata.get('message_type')!='notification':return
        if not self.channel_id or event.get('broadcaster_user_id')!=self.channel_id:return
        match subscription.get('type'):
            case 'channel.moderate':
                action = event.get('action')
                if not isinstance(action, str) or action not in RELEASE_ACTIONS:
                    return
                target = event.get(action)
                if not isinstance(target, dict):
                    return
            case 'channel.unban':
                action, target = 'unban', event
            case _:
                return
        message_id=metadata.get('message_id')
        login=target.get('user_login')
        if not isinstance(message_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',message_id) or message_id in self.seen:return
        if not isinstance(login,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,25}',login):return
        moderator=event.get('moderator_user_login') or ''
        moderator_id=event.get('moderator_user_id') or ''
        details={'Канал':self.api.config.channel,'Зритель':login,'ID зрителя':target.get('user_id',''),
                 'Время Twitch':metadata.get('message_timestamp',''),'ID события Twitch':message_id}
        self.store.record_audit(actor_id=moderator_id,actor_name=moderator or 'Модератор не указан Twitch',
                                source='twitch',action=RELEASE_ACTIONS[action],target=login,details=details)
        if len(self.order)>=2048:self.seen.remove(self.order.popleft())
        self.seen.add(message_id);self.order.append(message_id)

    async def connect(self, url, subscribe):
        condition = {"broadcaster_user_id": self.channel_id}
        if self.moderator_mode:
            condition["moderator_user_id"] = self.api.bot_id
        subscription = {
            "type": "channel.moderate" if self.moderator_mode else "channel.unban",
            "version": "2" if self.moderator_mode else "1",
            "condition": condition,
        }
        return await eventsub.connect(self.api, url, subscription if subscribe else None, self.token)

    async def subscribe(self, modes):
        for moderator_mode in modes:
            self.moderator_mode = moderator_mode
            try:
                if moderator_mode:
                    self.channel_id = await self.api.channel()
                    self.token = self.api.config.bot_token
                else:
                    self.channel_id, self.token = await self.api.owner_access('channel:moderate')
                return await self.connect(ENDPOINT, True)
            except (UserError, aiohttp.ClientError, TimeoutError) as exc:
                error = (exc.hint or str(exc)) if isinstance(exc, UserError) else type(exc).__name__
                mode = 'бот-модератор' if moderator_mode else 'владелец канала'
                self.status_message = f'Разбаны Twitch ({mode}): {error}'
                log.warning('%s', self.status_message)
        return None

    async def run(self):
        moderator_available = all(group & self.api.bot_scopes for group in MODERATOR_SCOPE_GROUPS)
        owner_available = bool(self.api.channel_token) or 'channel:moderate' in self.api.bot_scopes
        modes = [mode for mode, available in ((True, moderator_available), (False, owner_available)) if available]
        if not modes:
            self.status_message='Разбаны Twitch не подключены: нужен токен владельца с channel:moderate или токен бота-модератора с правами channel.moderate (см. README).'
            log.warning('Журнал разбанов: подключите TWITCH_CHANNEL_TOKEN владельца со scope channel:moderate. Остальные записи журнала работают.')
            return
        while True:
            try:
                connection = await self.subscribe(modes)
                if connection is None:
                    await asyncio.sleep(30)
                    continue
                self.connected=True
                self.status_message="Разбаны Twitch: подключены"
                log.info('Журнал разбанов: EventSub подключён к #%s',self.api.config.channel)
                await eventsub.consume(self.api, connection, self.record)
                self.status_message = 'Разбаны Twitch: подписка отозвана. Проверьте токен и разрешения, затем перезапустите бота.'
                log.warning('%s', self.status_message)
                return
            except asyncio.CancelledError:raise
            except Exception as exc:
                error = str(exc) if isinstance(exc, UserError) else type(exc).__name__
                self.status_message = f'Разбаны Twitch: ошибка подключения ({error}). Повтор через 30 секунд.'
                log.warning('%s', self.status_message)
            finally:
                self.connected=False
                if self.status_message.endswith("подключены"):self.status_message="Разбаны Twitch: соединение прервано; проверяйте права токена и подключение."
            await asyncio.sleep(30)
