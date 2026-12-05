"""Translate console slash commands into Helix operations, never raw IRC commands."""
import re
from .errors import InputError, UserError

SETTINGS = {
    'slow': ('slow_mode', 'slow_mode_wait_time', 30, 3, 120),
    'followers': ('follower_mode', 'follower_mode_duration', 0, 0, 129600),
    'subscribers': ('subscriber_mode', None, None, None, None),
    'emoteonly': ('emote_mode', None, None, None, None),
    'uniquechat': ('unique_chat_mode', None, None, None, None),
    'r9kbeta': ('unique_chat_mode', None, None, None, None),
}
OWNER_SCOPES = {'mod':'channel:manage:moderators', 'unmod':'channel:manage:moderators',
                'vip':'channel:manage:vips', 'unvip':'channel:manage:vips',
                'raid':'channel:manage:raids', 'unraid':'channel:manage:raids',
                'commercial':'channel:edit:commercial', 'marker':'channel:manage:broadcast'}


def integer(text, default, minimum, maximum):
    if not text and default is not None:
        return default
    if not re.fullmatch(r'[0-9]+', text) or not minimum <= int(text) <= maximum:
        raise InputError(f'Укажите целое число от {minimum} до {maximum}')
    return int(text)


async def execute(api, text, sender):
    command, _, args = text[1:].partition(' ')
    command, args = command.lower(), args.strip()
    target, _, tail = args.partition(' ')
    tail = tail.strip()
    method, path, body, extra, scope = None, None, None, {}, None
    user_target = None
    owner_only = command in OWNER_SCOPES
    if command in {'mod','unmod','vip','unvip'}:
        if not target or tail:
            raise InputError('Укажите один никнейм')
        user_target = target
        method = 'DELETE' if command.startswith('un') else 'POST'
        path = '/moderation/moderators' if command in {'mod','unmod'} else '/channels/vips'
        scope = OWNER_SCOPES[command]
    elif command in {'ban','timeout','warn','unban','untimeout'}:
        if not target:
            raise InputError('Укажите никнейм')
        user_target = target
        if command in {'unban','untimeout'}:
            if tail:
                raise InputError('Укажите один никнейм')
            method,path,scope = 'DELETE','/moderation/bans','moderator:manage:banned_users'
        else:
            data = {}
            if command == 'timeout':
                duration, _, reason = tail.partition(' ')
                data['duration'] = integer(duration,600,1,1209600)
            else:
                reason = tail
            if len(reason)>500 or (command=='warn' and not reason):
                raise InputError('Причина: до 500 символов; для /warn обязательна')
            if reason:
                data['reason'] = reason
            body = {'data':data}
            method = 'POST'
            path,scope = ('/moderation/warnings','moderator:manage:warnings') if command=='warn' else ('/moderation/bans','moderator:manage:banned_users')
    elif command in {'clear','delete'}:
        if (command=='clear' and args) or (command=='delete' and not re.fullmatch(r'[A-Za-z0-9-]{1,100}',args)):
            raise InputError('/clear или /delete ID_сообщения')
        method,path,scope = 'DELETE','/moderation/chat','moderator:manage:chat_messages'
        if args:
            extra['message_id'] = args
    elif command in SETTINGS or (command.endswith('off') and command[:-3] in SETTINGS):
        enabled = command in SETTINGS
        name = command if enabled else command[:-3]
        flag, value, default, minimum, maximum = SETTINGS[name]
        body = {flag:enabled}
        if enabled and value:
            body[value] = integer(args,default,minimum,maximum)
        elif args:
            raise InputError('Эта команда вызывается без аргументов')
        method,path,scope = 'PATCH','/chat/settings','moderator:manage:chat_settings'
    elif command in {'announce','announceblue','announcegreen','announceorange','announcepurple'}:
        if not args:
            raise InputError('Укажите текст объявления')
        method,path,scope = 'POST','/chat/announcements','moderator:manage:announcements'
        body = {'message':args,'color':command.removeprefix('announce') or 'primary'}
    elif command in {'shield','shieldoff'}:
        if args:
            raise InputError('Эта команда вызывается без аргументов')
        method,path,scope = 'PUT','/moderation/shield_mode','moderator:manage:shield_mode'
        body = {'is_active':command=='shield'}
    elif command=='automod':
        action, _, message_id = args.partition(' ')
        if action not in {'allow','deny'} or not re.fullmatch(r'[A-Za-z0-9-]{1,100}',message_id):
            raise InputError('/automod allow|deny ID_сообщения')
        method,path,scope = 'POST','/moderation/automod/message','moderator:manage:automod'
        body = {'msg_id':message_id,'action':action.upper()}
    elif command in {'raid','shoutout'}:
        if not target or tail:
            raise InputError('Укажите один никнейм')
        user_target = target
        method,path,scope = ('POST','/raids',OWNER_SCOPES['raid']) if command=='raid' else ('POST','/chat/shoutouts','moderator:manage:shoutouts')
    elif command=='unraid':
        if args:
            raise InputError('/unraid вызывается без аргументов')
        method,path,scope = 'DELETE','/raids',OWNER_SCOPES[command]
    elif command=='commercial':
        length = integer(args,None,30,180)
        if length not in {30,60,90,120,150,180}:
            raise InputError('Длительность рекламы: 30, 60, 90, 120, 150 или 180')
        method,path,scope,body = 'POST','/channels/commercial',OWNER_SCOPES[command],{'length':length}
    elif command=='marker':
        if len(args)>140:
            raise InputError('Описание маркера: до 140 символов')
        method,path,scope,body = 'POST','/streams/markers',OWNER_SCOPES[command],{'description':args}
    else:
        raise InputError('Эта слэш-команда недоступна через публичный Twitch API или не поддерживается консолью')

    # Preserve the explicitly selected identity. Never silently borrow the owner's token.
    if owner_only and sender!='owner':
        raise UserError('Для этой команды выберите отправителя «Владелец канала»')
    if sender=='owner':
        try:
            channel, token = await api.owner_access(scope)
        except UserError as exc:
            raise UserError(str(exc)+' Требуется scope '+scope+'.') from None
        actor = channel
    else:
        if scope not in api.bot_scopes:
            raise UserError('Токену бота нужен scope '+scope+'; бот должен иметь необходимые права на канале.')
        channel, token, actor = await api.channel(), api.config.bot_token, api.bot_id
    target_id = None
    if user_target:
        login = user_target.removeprefix('@').lower()
        if not re.fullmatch(r'[a-z0-9_]{1,25}',login):
            raise InputError('Неверный никнейм Twitch')
        users = await api.request('GET','/users',params={'login':login},token=token)
        if not users.get('data'):
            raise InputError('Пользователь Twitch не найден')
        target_id = users['data'][0]['id']
    params = {'broadcaster_id':channel, **extra}
    if not owner_only:
        params['moderator_id'] = actor
    if command in {'mod','unmod','vip','unvip','unban','untimeout'}:
        params['user_id'] = target_id
    elif command in {'ban','timeout','warn'}:
        body['data']['user_id'] = target_id
    elif command in {'raid','unraid'}:
        params = {'from_broadcaster_id':channel}
        if target_id:
            params['to_broadcaster_id'] = target_id
    elif command=='shoutout':
        params = {'from_broadcaster_id':channel,'to_broadcaster_id':target_id,'moderator_id':actor}
    elif command=='automod':
        body['user_id'] = actor
        params = None
    elif command=='commercial':
        body['broadcaster_id'] = channel
        params = None
    elif command=='marker':
        body['user_id'] = channel
        params = None
    await api.request(method,path,params=params,body=body,token=token)
    return '/'+command+' — выполнено'
