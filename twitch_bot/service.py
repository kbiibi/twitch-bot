"""Channel management and saved commands for the broadcaster and moderators."""
import time
import logging
import asyncio
import re
import shlex
from .errors import AutoModError, UserError, InputError
from .automod import FILTERS
from .audit import ACTIONS, LOCAL_ACTIONS, PANEL_ACTOR, snapshot, diff
from .custom_commands import command_name, RESERVED, DEFAULT_PIN_TEXT
from .events import choices, event_definition, prediction_template, poll_template, duration_seconds
from .moderation import definition as parse_rule, matches, normalize, SCOPE

log = logging.getLogger(__name__)
CHAT_ACCESS_OWNER = "kbiibiiisi"
CATEGORY_SHORTCUTS = {"mc": "Minecraft", "rb": "ROBLOX", "cs": "Counter-Strike", "j": "Just Chatting"}
# Keep help synchronized with the registered built-in command names.
HELP = 'Команды: ' + ' | '.join(f'!{name}' for name in sorted(RESERVED))


class CommandService:
    def __init__(self, *, clock=time.monotonic, store=None, moderator=None, events=None, pinner=None):
        self.store = store
        self._enabled = True
        self._staff_chat_enabled = True
        self.casino_enabled = True
        self.pinner = pinner
        self.events = events
        self.event_lock = asyncio.Lock()
        from .deck_predictions import DeckPredictions
        self.deck_predictions = DeckPredictions(self)
        self.moderator = moderator
        self.next_moderation = {}
        self.clock = clock
        self.command_limits = {}
        self.command_locks = {}
        self.channel_name = getattr(getattr(events,"config",None),"channel","")

    @property
    def enabled(self):
        return self.store.setting("bot_enabled", "1") == "1" if self.store else self._enabled

    @enabled.setter
    def enabled(self, value):
        self._enabled = bool(value)
        if self.store:
            self.store.set_setting("bot_enabled", "1" if value else "0")

    @property
    def staff_chat_enabled(self):
        if self.store:
            return self.store.setting("staff_chat_enabled", "1") == "1"
        return self._staff_chat_enabled

    @staff_chat_enabled.setter
    def staff_chat_enabled(self, value):
        self._staff_chat_enabled = bool(value)
        if self.store:
            self.store.set_setting("staff_chat_enabled", "1" if value else "0")

    async def moderate(self, content, *, actor_id, protected):
        if not self.enabled or protected or self.store is None:
            return False
        rule = next((row for row in self.store.rules() if matches(row[0],content)), None)
        if rule is None:
            return False
        now = self.clock()
        if self.next_moderation.get(actor_id,float("-inf")) > now:
            return True
        self.next_moderation[actor_id] = now + 15
        if self.moderator is None:
            raise UserError("Автомодерация не подключена; наказание не применено")
        await self.moderator.punish(actor_id,rule[1])
        return True

    async def create_event(self, kind, title, outcomes, *, duration=None):
        duration = duration_seconds(duration if duration is not None else (60 if kind == 'polls' else 120),
                                    prediction=kind == 'predictions')
        if self.events is None:
            raise UserError("Twitch API не подключён. Перезапустите через main.py.")
        async with self.event_lock:
            result = await self.events.create(kind,title,outcomes,duration=duration)
            if kind == 'predictions' and self.store is not None:self.deck_predictions.created(result)
        label = "Опрос" if kind == "polls" else "Прогноз"
        options = "; ".join(f"{index}. {value}" for index,value in enumerate(outcomes,1))
        return [f"{label} «{title}» создан! {duration} сек. Варианты: {options}"]

    async def execute_from_deck(self, content):
        with self.deck_predictions.launch(content):
            return await self.execute(content, actor_id='web', can_manage=True, source='panel')

    def command_level(self, *, actor_name, can_manage, roles, source):
        from .command_templates import LEVELS
        if can_manage:
            if source=='panel' or 'broadcaster' in roles or self.channel_name and (actor_name or '').casefold()==self.channel_name.casefold():
                return LEVELS['broadcaster']
            return LEVELS['moderator']
        return max((LEVELS[role] for role in roles if role in {'subscriber','vip'}),default=0)

    async def execute(self, content, *, actor_id, actor_name=None, can_manage=False, source="chat",
                      roles=(), message_id="", _chain=()):
        from .command_templates import LEVELS, matches_message
        # Use the Twitch login only. Deny before public triggers, games or cooldowns.
        login = actor_name or ""
        owner = source == "chat" and login.isascii() and login.lower() == CHAT_ACCESS_OWNER
        if owner and not _chain and content.lstrip().startswith("!"):
            log.info("Получена команда от %s · права управления Twitch: %s", login, "есть" if can_manage else "нет")
        if source == "chat" and can_manage and not owner and not self.staff_chat_enabled:
            if content.lstrip().startswith("!"):
                log.info("Команда пропущена для %s — доступ модераторов отключён", login)
            return []
        content = re.sub(r'[\s\u200b\u200c\u200d\u2060\ufeff\U000e0000]+$', '', content).lstrip()
        if (self.store and self.enabled and source == "chat" and not _chain and not can_manage
                and any(matches(phrase, content) for phrase in self.store.deletion_phrases())):
            try:
                if not message_id or not re.fullmatch(r"[A-Za-z0-9-]{1,100}", message_id):
                    raise UserError("Нет корректного ID сообщения")
                if self.events is None:
                    raise UserError("Twitch API не подключён")
                await self.events.execute_slash("/delete " + message_id, "bot")
            except UserError as exc:
                logging.getLogger(__name__).error("!банс del — %s", exc)
            return []
        parts=content.split(maxsplit=1)
        if parts and parts[0].casefold() == "!доступкоманд":
            if not owner or _chain:
                return []
            return await self._execute_audited(content, actor_id=actor_id, actor_name=actor_name,
                                               can_manage=True, source=source)
        if self.store and self.enabled and source == 'chat' and not _chain and re.fullmatch(r'-?[0-9]{1,10}', content):
            replies = await self._guess_number_games(int(content), actor_name or actor_id, actor_id)
            if replies is not None:
                return replies
        if self.store and self.enabled and parts and not content.startswith('!'):
            level=self.command_level(actor_name=actor_name,can_manage=can_manage,roles=roles,source=source)
            # Bound total regex work as well as each individual expression.
            rows=self.store.list_commands()
            deadline=time.monotonic()+0.03
            for row in rows:
                if time.monotonic()>deadline:break
                if row['kind']=='text' and row['options']['response_type'] in {'say','action'} and row['enabled'] and level>=LEVELS[row['options']['user_level']] and matches_message(row['options'],content):
                    content='!'+row['name']+' '+content
                    parts=content.split(maxsplit=1)
                    break
        if not parts or not parts[0].startswith('!') or not self.store:
            return await self._execute_audited(content,actor_id=actor_id,actor_name=actor_name,can_manage=can_manage,source=source)
        original=parts[0][1:].casefold().strip("\u200b\u200c\u200d\u2060\ufeff\U000e0000")
        name=self.store.resolve_alias(original)
        if name == "доступкоманд":
            return []  # Only the direct invocation above can change staff access.
        arguments=parts[1] if len(parts)>1 else ''
        content='!'+name+(' '+arguments if arguments else '')
        if name in _chain or len(_chain)>=5:raise InputError('Циклический вызов команд')
        if name not in RESERVED and self.store.get(name) is None and self.store.get_category(name) is None and self.store.get_prediction(name) is None and self.store.get_poll(name) is None:
            if source == "chat" and (can_manage or owner):
                log.info("Команда не найдена в активной базе для %s", login)
            return []
        options=self.store.options(name)
        arguments_context=dict(actor_id=actor_id,actor_name=actor_name,can_manage=can_manage,source=source,
                               roles=roles,message_id=message_id,_chain=_chain)
        if options['response_type']=='command' and _chain:
            return await self._run_configured(content,name,arguments,**arguments_context)
        lock=self.command_locks.setdefault(name,asyncio.Lock())
        async with lock:
            return await self._run_configured(content,name,arguments,**arguments_context)

    async def _guess_number_games(self, guess, actor_name, actor_id):
        """Numeric chat can play games, never invoke a template or moderation."""
        from .command_templates import number_game_guess, has_number_game, Template
        replies = []
        handled = False
        for row in self.store.list_commands():
            name, options = row['name'], row['options']
            if row['kind'] != 'text' or options['response_type'] not in {'say', 'action'} or not row['enabled']:
                continue
            try:
                if not has_number_game(row['value']):continue
            except InputError:
                continue  # Ignore malformed legacy templates rather than evaluating them.
            state = self.store.game_state(name)
            if not state or state.get('finished') or not state['lower'] <= guess <= state['upper']:
                continue
            lock = self.command_locks.setdefault(name, asyncio.Lock())
            async with lock:
                # Another message may have won while this one was waiting.
                state = self.store.game_state(name)
                if not self.enabled or not self.store.command_enabled(name) or not state or state.get('finished'):
                    continue
                now = self.clock()
                if self.command_limits.get((name,None),float('-inf')) + options['global_cooldown'] > now or self.command_limits.get((name,actor_id),float('-inf')) + options['user_cooldown'] > now:
                    handled = True
                    continue
                if options['stream_status'] != 'both':
                    if not self.events:continue
                    streams = await self.events.request('GET','/streams',params={'user_id':await self.events.channel()})
                    if bool(streams.get('data')) != (options['stream_status'] == 'online'):continue
                if options['title_keywords']:
                    template = Template(self,name,'',actor_name,actor_id)
                    title = (await template.channel_info()).get('title','').casefold()
                    if not any(word.strip().casefold() in title for word in options['title_keywords'].split('|') if word.strip()):continue
                state, reply = number_game_guess(state, guess, actor_name, actor_id)
                self.store.set_game_state(name, state)
                self.command_limits[(name,None)] = now
                if options['user_cooldown']:self.command_limits[(name,actor_id)] = now
                replies.append(reply)
                handled = True
        while len(self.command_limits) > 10000:self.command_limits.pop(next(iter(self.command_limits)))
        return replies if handled else None

    async def _run_configured(self, content, name, arguments, *, actor_id, actor_name, can_manage, source, roles, message_id, _chain):
        from .command_templates import LEVELS, Template, ActionReply, CommandResult
        options=self.store.options(name)
        level=self.command_level(actor_name=actor_name,can_manage=can_manage,roles=roles,source=source)
        def skip(reason):
            if source == "chat" and (can_manage or (actor_name or "").lower() == CHAT_ACCESS_OWNER):
                log.info("!%s для %s пропущена — %s", name, actor_name, reason)
            return []

        if level < LEVELS[options['user_level']]:
            return skip("недостаточная роль Twitch")
        if not self.enabled and name != 'вкл':
            return skip("бот на паузе")
        if not self.store.command_enabled(name):
            return skip("команда отключена")
        now=self.clock()
        if self.command_limits.get((name,None),float('-inf'))+options['global_cooldown']>now or self.command_limits.get((name,actor_id),float('-inf'))+options['user_cooldown']>now:
            return skip('действует задержка')
        template=Template(self,name,arguments,actor_name or actor_id,actor_id,message_id=message_id)
        if options['stream_status']!='both':
            if not self.events:raise InputError('Для условий стрима нужен Twitch API')
            streams=await self.events.request('GET','/streams',params={'user_id':await self.events.channel()})
            if bool(streams.get('data')) != (options['stream_status']=='online'):
                return skip('не подходит статус трансляции')
        if options['title_keywords']:
            title=(await template.channel_info()).get('title','').casefold()
            if not any(word.strip().casefold() in title for word in options['title_keywords'].split('|') if word.strip()):
                return skip('не подходит название трансляции')
        text=self.store.get(name)
        if text is None:
            replies=await self._execute_audited(content,actor_id=actor_id,actor_name=actor_name,can_manage=can_manage,source=source)
        else:
            if arguments and '$(' not in text and options['response_type']=='say' and not (options['keywords'] or options['regex']):
                raise InputError('Сохранённая команда вызывается без аргументов')
            rendered=await template.render(text)
            success=await template.render(options['success_response']) if options['response_type'] in {'command','moderation'} and options['success_response'] else None
            if success is not None and len(success)>450:raise InputError('Ответ после подстановки длиннее 450 символов')
            if options['response_type']=='pin':
                if not can_manage:return []
                replies = await self._execute_audited(content, actor_id=actor_id, actor_name=actor_name,
                    can_manage=can_manage, source=source, pin_text=rendered)
            elif options['response_type']=='command':
                if not rendered.startswith('!'):raise InputError('Укажите вызов !команда')
                replies=await self.execute(rendered,actor_id=actor_id,actor_name=actor_name,can_manage=can_manage,
                    source=source,roles=roles,message_id=message_id,_chain=(*_chain,name))
                if not getattr(replies,'confirmed',bool(replies)):return []
                if getattr(replies, 'private', False):success=None
                if success is not None:replies=CommandResult([success.replace('{result}',' '.join(replies))[:450]])
            elif options['response_type']=='moderation':
                if not can_manage:return []
                if not self.events:raise UserError('Twitch API не подключён')
                verb=rendered.split(maxsplit=1)[0].lower() if rendered else ''
                if verb not in {'/ban','/timeout','/unban','/untimeout','/warn','/delete','/clear','/slow','/slowoff','/followers','/followersoff','/subscribers','/subscribersoff','/emoteonly','/emoteonlyoff','/uniquechat','/uniquechatoff'}:
                    raise InputError('Укажите поддерживаемое действие модерации /ban, /timeout, /unban, /warn или режим чата')
                action={'/ban':'Бан зрителя','/timeout':'Таймаут зрителя','/unban':'Разбан зрителя','/untimeout':'Снятие таймаута','/warn':'Предупреждение зрителя','/delete':'Удаление сообщения','/clear':'Очистка чата'}.get(verb,'Изменение режима чата')
                target=rendered.split()[1].lstrip('@') if verb in {'/ban','/timeout','/unban','/untimeout','/warn','/delete'} and len(rendered.split())>1 else '#'+self.channel_name
                details={'Команда':'!'+name,'Действие':rendered,'Канал':self.channel_name}
                actor=PANEL_ACTOR if source=='panel' else actor_name or actor_id
                try:
                    result=await self.events.execute_slash(rendered,'bot')
                except InputError:raise
                except UserError as exc:
                    self.store.record_audit(actor_id=actor_id,actor_name=actor,source=source,
                        action=action,target=target,status='failed',details={**details,'Ошибка':str(exc)})
                    raise
                self.store.record_audit(actor_id=actor_id,actor_name=actor,source=source,
                    action=action,target=target,details={**details,'Результат':result})
                replies=CommandResult([success.replace('{result}',str(result))[:450]] if success else [])
            else:
                if len(rendered)>450:raise InputError('Ответ после подстановки длиннее 450 символов')
                replies=CommandResult([ActionReply(rendered) if options['response_type']=='action' else rendered] if rendered.strip() else [])
        if not getattr(replies,'confirmed',bool(replies)):return []
        for counter in template.counts:self.store.counter(counter,increment=True)
        if template.game is not None:
            self.store.set_game_state(name,template.game)
            if template.new_game_round:
                from .command_templates import log_number_game
                log_number_game(name,template.game)
        self.command_limits[(name,None)]=now
        if options['user_cooldown']:self.command_limits[(name,actor_id)]=now
        while len(self.command_limits)>10000:self.command_limits.pop(next(iter(self.command_limits)))
        return replies

    async def _execute_audited(self, content, *, actor_id, actor_name=None, can_manage=False, source="chat", pin_text=None):
        clean = re.sub(r"[\s\u200b\u200c\u200d\u2060\ufeff\U000e0000]+$", "", content).lstrip()
        parts = clean.split(maxsplit=1)
        name = parts[0][1:].casefold() if parts and clean.startswith("!") else ""
        silent_automod = name in FILTERS or (
            name == "ам" and (len(parts) == 1 or parts[1].casefold() == "офф")
        )
        is_pin = name == "закреп" or pin_text is not None
        action = None if name == "t" and len(parts) == 1 else ACTIONS.get(name)
        if pin_text is not None:
            action = ACTIONS["закреп"]
        if name == "gamen" and len(parts) == 2 and parts[1].split()[0].casefold() == "удалить":
            action = "Удаление команды категории"
        if self.store and not action:
            if self.store.get_prediction(name):
                action = "Создание прогноза по шаблону"
            elif self.store.get_poll(name):
                action = "Создание опроса по шаблону"
            elif self.store.get_category(name):
                action = "Изменение категории по команде"
        # !ам разрешить only explains an API limitation; it changes nothing.
        if name == "ам" and len(parts) > 1 and parts[1].split()[0].casefold() == "разрешить":
            action = None
        audited = bool(self.store and can_manage and action)
        before = snapshot(self) if audited and name in LOCAL_ACTIONS else None
        details = {"Команда": clean[:2000]} if audited else None
        actor = PANEL_ACTOR if source == "panel" else (actor_name or actor_id)
        try:
            if pin_text is not None:
                replies = await self._send_pin(pin_text)
            else:
                replies = await self._execute(content, actor_id=actor_id, actor_name=actor_name, can_manage=can_manage)
        except InputError:
            raise
        except UserError as exc:
            if audited:
                self.store.record_audit(actor_id=actor_id, actor_name=actor, source=source,
                    action=action, target="!" + name, status="failed",
                    details={**details, "Ошибка": str(exc)})
            if silent_automod:
                raise AutoModError(f"!{name} — {exc}", hint=exc.hint) from exc
            if is_pin and source == "chat":
                return []  # Pin diagnostics must not be broadcast to Twitch chat.
            raise
        if audited and replies:
            self.store.record_audit(actor_id=actor_id, actor_name=actor, source=source,
                action=action, target="!" + name,
                details={**details, "Результат": replies,
                         "Изменения": diff(before, snapshot(self)) if before is not None else {}})
        if name == "t" and len(parts) == 1:
            return replies  # A title query must not use the title-change response template.
        if silent_automod and replies:
            from .command_templates import PrivateResult
            return PrivateResult(replies)
        if is_pin:
            if pin_text is None and len(parts) == 2 and parts[1].casefold() == "статус":
                return replies
            from .command_templates import CommandResult
            return CommandResult() if replies else []  # Already sent through Helix.
        # Replace successful replies only, after role checks and Twitch API confirmation.
        # No formatting evaluation: the single supported token is a literal replacement.
        if replies and self.store:
            name = content.lstrip().split(maxsplit=1)[0][1:].casefold().strip("\u200b\u200c\u200d\u2060\ufeff\U000e0000")
            if name in RESERVED and name not in {"помощь", "доступкоманд"}:
                template = self.store.response(name)
                if template is not None:
                    return [template.replace("{result}", " ".join(replies))]
        return replies

    async def _send_pin(self, text):
        if self.pinner is None:
            raise UserError("Закрепление через Helix не подключено")
        message_id = await self.pinner.send_and_pin(text)
        return [f"Сообщение закреплено (ID {message_id})"]

    async def _execute(self, content, *, actor_id, actor_name=None, can_manage=False):
        # Some Twitch clients append invisible markers to repeated messages.
        content = re.sub(r"[\s\u200b\u200c\u200d\u2060\ufeff\U000e0000]+$", "", content).lstrip()
        if not content.startswith("!"):
            return []
        parts = content.strip().split(maxsplit=1)
        name = parts[0][1:].casefold()
        arguments = parts[1].strip() if len(parts) == 2 else ""
        if self.store and not self.store.command_enabled(name):
            return []
        if not self.enabled and name != "вкл":
            return []
        if name == "доступкоманд":
            if arguments.casefold() not in {"вкл", "выкл"}:
                raise InputError("Формат: !доступкоманд вкл или !доступкоманд выкл")
            self.staff_chat_enabled = arguments.casefold() == "вкл"
            return ["Команды для модераторов и стримера " + ("включены" if self.staff_chat_enabled else "отключены")]
        if name in {"вкл", "выкл"}:
            if not can_manage:
                return []
            if arguments:
                raise InputError(f"Формат: !{name}")
            self.enabled = name == "вкл"
            return ["Бот включён" if self.enabled else "Бот временно отключён. Включить: !вкл"]
        if name == "закреп":
            if not can_manage:
                return []
            parts = arguments.split()
            action = parts[0].casefold() if parts else ""
            valid = (
                not parts
                or (len(parts) == 1 and action in {"снять", "статус"})
                or (len(parts) == 2 and action == "id" and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", parts[1]))
                or (len(parts) == 2 and action == "время" and re.fullmatch(r"[1-9][0-9]{1,3}", parts[1]) and 30 <= int(parts[1]) <= 1800)
            )
            if not valid:
                raise InputError("Неверные параметры закрепления")
            if self.pinner is None:
                raise UserError("Закрепление через Helix не подключено")
            if action == "id":
                await self.pinner.pin_existing(parts[1])
                return [f"Сообщение закреплено (ID {parts[1]})"]
            if action == "время":
                await self.pinner.change_duration(int(parts[1]))
                return ["Длительность закрепления изменена"]
            if action == "снять":
                await self.pinner.unpin()
                return ["Сообщение откреплено"]
            if action == "статус":
                current = await self.pinner.current()
                return [f"Закреплено сообщение (ID {current})" if current else "Нет закреплённого сообщения"]
            text = self.store.response(name) if self.store else DEFAULT_PIN_TEXT
            return await self._send_pin(text)
        if name in FILTERS:
            if not can_manage:
                return []
            if not re.fullmatch("[0-4]", arguments):
                raise InputError("Укажите уровень AutoMod от 0 до 4")
            if self.events is None:
                raise UserError("Twitch API не подключён. Перезапустите через main.py.")
            field, label = FILTERS[name]
            async with self.event_lock:
                await self.events.set_automod_filter(field, int(arguments))
            return [f"Twitch AutoMod — {label}, уровень {arguments}"]
        if name == "ам":
            if not can_manage:
                return []
            definition = arguments.split(maxsplit=1)
            action = definition[0] if definition else ""
            term = definition[1] if len(definition) == 2 else ""
            if action.casefold() in {"блок", "разрешить"}:
                if not term.strip():
                    raise InputError(f"Формат: !ам {action} слово или фраза")
                if self.events is None:
                    raise UserError("Twitch API не подключён. Перезапустите через main.py.")
                if action.casefold() == "разрешить":
                    return [self.events.allowed_terms_help()]
                async with self.event_lock:
                    saved = await self.events.add_blocked_term(term)
                return [f"В блокируемые слова Twitch добавлено: {saved}"]
            if arguments.casefold() not in {"", "офф"}:
                raise InputError("Формат: !ам | !ам офф | !ам блок слово | !ам разрешить слово")
            if self.events is None:
                raise UserError("Twitch API не подключён. Перезапустите через main.py.")
            async with self.event_lock:
                await self.events.set_automod(not arguments)
            return ["Twitch AutoMod включён (уровень 1)" if not arguments else "Twitch AutoMod отключён (уровень 0)"]
        if name in {"казвкл", "казвыкл"}:
            if not can_manage:
                return []
            if arguments:
                raise InputError(f"Формат: !{name}")
            self.casino_enabled = name == "казвкл"
            return ["Режим казино включён, но игровые команды сейчас удалены" if self.casino_enabled else "Режим казино отключён"]
        if name == "gamen":
            if not can_manage:
                return []
            definition = arguments.split(maxsplit=1)
            if len(definition) != 2:
                raise InputError("Формат: !gamen !имя Игра. Например: !gamen !val VALORANT")
            if definition[0].casefold() == "удалить":
                template = command_name(definition[1])
                if self.store is None:
                    raise UserError("Хранилище команд не подключено.")
                if not self.store.delete_category(template):
                    raise InputError(f"Команда смены категории !{template} не найдена")
                return [f"Команда смены категории !{template} удалена"]
            template = command_name(definition[0])
            category = definition[1].strip()
            if not 1 <= len(category) <= 100 or any(char in category for char in "\r\n\x00"):
                raise InputError("Укажите название игры/категории длиной от 1 до 100 символов")
            if self.store is None:
                raise UserError("Хранилище команд не подключено. Перезапустите через main.py.")
            self.store.add_category(template,category,actor_id)
            return [f"Команда !{template} сохранена: смена категории на «{category}». Вызов: !{template}"]
        if name in {"t", "g"} or name in CATEGORY_SHORTCUTS:
            if not can_manage:
                return []
            if name in CATEGORY_SHORTCUTS:
                if arguments:
                    raise InputError(f"!{name} вызывается без аргументов")
                arguments = CATEGORY_SHORTCUTS[name]
            if not arguments and name != "t":
                raise InputError("Формат: !t название стрима" if name == "t" else "Формат: !g название игры/категории")
            if self.events is None:
                raise UserError("Twitch API не подключён. Перезапустите через main.py.")
            try:
                async with self.event_lock:
                    if name == "t":
                        if not arguments:
                            title = await self.events.get_title()
                            return [f"Название стрима: {title}" if title else "Название стрима не задано"]
                        title = await self.events.set_title(arguments)
                        return [f"Название стрима изменено: {title}"]
                    category = await self.events.set_category(arguments)
                    return [f"Категория стрима изменена: {category}"]
            except UserError as exc:
                label = ("Не удалось получить название стрима" if not arguments else "Название не изменено") if name == "t" else "Категория не изменена"
                raise type(exc)(label + ": " + str(exc),hint=exc.hint) from None
        if name in {"пулл","пулладд","эндпулл","пред","предвин","предз","эндпред","предадд"}:
            if not can_manage:
                return []
            if name == "предадд":
                template,title,outcomes,duration = prediction_template(arguments)
                if self.store is None:
                    raise UserError("Хранилище команд не подключено. Перезапустите через main.py.")
                self.store.add_prediction(template,title,outcomes,actor_id,duration=duration)
                return [f"Шаблон !{template} сохранён: «{title}», {duration} сек. Вызов !{template} создаст официальный прогноз Twitch."]
            if name == "пулладд":
                template,title,outcomes,duration = poll_template(arguments)
                if self.store is None:
                    raise UserError("Хранилище команд не подключено. Перезапустите через main.py.")
                self.store.add_poll(template,title,outcomes,actor_id,duration=duration)
                return [f"Шаблон !{template} сохранён: «{title}», {duration} сек. Вызов !{template} создаст официальный опрос Twitch."]
            if name in {"пулл","пред"}:
                kind = "polls" if name == "пулл" else "predictions"
                title,outcomes,duration = event_definition(arguments,prediction=name == "пред")
                try:
                    return await self.create_event(kind,title,outcomes,duration=duration)
                except UserError as exc:
                    label = "Опрос" if name == "пулл" else "Прогноз"
                    raise type(exc)(label + " не создан: " + str(exc),hint=exc.hint) from None
            if self.events is None:
                raise UserError("Twitch API не подключён. Перезапустите через main.py.")
            async with self.event_lock:
                if name == "предвин":
                    if arguments not in {"1","2","3","4","5"}:
                        raise InputError("Формат: !предвин номер от 1 до 5")
                    return ["Прогноз завершён. Победитель: " + await self.events.winner(int(arguments))]
                if arguments:
                    raise InputError(f"!{name} вызывается без аргументов")
                if name == "эндпулл":
                    await self.events.end_poll()
                    return ["Опрос закрыт"]
                if name == "предз":
                    await self.events.lock_prediction()
                    return ["Ставки на прогноз закрыты. Победитель ещё не выбран."]
                await self.events.cancel_prediction()
                return ["Прогноз отменён (CANCELED). Twitch возвращает баллы участникам."]
        if name == "банс":
            if not can_manage:
                return []
            if self.store is None:
                raise UserError("Хранилище правил не подключено. Запустите бота через main.py.")
            head, _, tail = arguments.partition(" ")
            if head.casefold() == "удалить":
                try:
                    phrase = normalize(" ".join(shlex.split(tail)))
                except ValueError:
                    raise InputError("Проверьте кавычки") from None
                if not phrase or not self.store.delete_rule(phrase):
                    raise InputError("Правило не найдено")
                return ["Запрещённая фраза удалена"]
            phrase, duration = parse_rule(arguments)
            self.store.set_rule(phrase,duration,actor_id)
            if duration == "del":
                return ["Правило сохранено: удаление сообщений без бана и таймаута."]
            penalty = "постоянный бан" if duration is None else f"таймаут {duration} сек."
            note = " Автоматические наказания бота отключены."
            return [f"Правило сохранено: {penalty}.{note}"]
        if name in {"командел", "преддел", "пуллдел"}:
            if not can_manage:
                return []
            if len(arguments.split()) != 1:
                raise InputError(f"Формат: !{name} !имя")
            template = command_name(arguments)
            if self.store is None:
                raise UserError("Хранилище команд не подключено. Перезапустите бота через main.py.")
            if name == "преддел":
                if not self.store.delete_prediction(template):
                    raise InputError(f"Шаблон прогноза !{template} не найден")
                return [f"Шаблон прогноза !{template} удалён"]
            if name == "пуллдел":
                if not self.store.delete_poll(template):
                    raise InputError(f"Шаблон опроса !{template} не найден")
                return [f"Шаблон опроса !{template} удалён"]
            if not self.store.delete_command(template):
                raise InputError(f"Команда !{template} не найдена")
            return [f"Команда !{template} удалена"]
        if name in {"командадд","командаизм","команданастр"}:
            if not can_manage:return []
            if self.store is None:raise UserError("Хранилище команд не подключено. Перезапустите через main.py.")
            from .chat_commands import definition, settings
            if name=="команданастр":
                parts=arguments.split(maxsplit=1)
                if len(parts)!=2 or not parts[0].startswith('!'):raise InputError('Укажите !имя и параметры')
                target=self.store.resolve_alias(parts[0][1:].casefold())
                if not any(row['name']==target for row in self.store.list_commands()):raise InputError('Команда не найдена')
                options={**self.store.options(target),**settings(parts[1])}
                self.store.set_options(target,options)
                return [f"Настройки !{target} сохранены"]
            raw,text,patch=definition(arguments)
            if name=="командадд":
                target=command_name(raw)
                self.store.add(target,text,actor_id,options=patch or None)
                return [f"Команда !{target} сохранена"]
            if not raw.startswith('!'):raise InputError('Укажите !имя')
            target=self.store.resolve_alias(raw[1:].casefold())
            options={**self.store.options(target),**patch} if patch else None
            self.store.edit_command(target,text,options=options)
            return [f"Текст !{target} изменён"]
        if name == "помощь":
            if not can_manage or arguments:
                return []
            return [HELP]
        if self.store is not None:
            category = self.store.get_category(name)
            if category is not None:
                if not can_manage:
                    return []
                if arguments:
                    raise InputError("Сохранённая команда смены категории вызывается без аргументов")
                if self.events is None:
                    raise UserError("Twitch API не подключён. Перезапустите через main.py.")
                try:
                    async with self.event_lock:
                        actual = await self.events.set_category(category)
                    return ["Категория стрима изменена: " + actual]
                except UserError as exc:
                    raise type(exc)("Категория не изменена: " + str(exc),hint=exc.hint) from None
            prediction = self.store.get_prediction(name)
            poll = self.store.get_poll(name)
            if prediction is not None or poll is not None:
                definition = prediction if prediction is not None else poll
                is_prediction = prediction is not None
                label = "Прогноз" if is_prediction else "Опрос"
                if not can_manage:
                    return []
                if arguments:
                    raise InputError("Шаблон прогноза вызывается без аргументов" if is_prediction else "Шаблон опроса вызывается без аргументов")
                title,outcomes = choices(" | ".join([definition["title"],*definition["outcomes"]]),prediction=is_prediction)
                try:
                    return await self.create_event("predictions" if is_prediction else "polls",title,outcomes,
                        duration=definition.get("duration",120 if is_prediction else 60))
                except UserError as exc:
                    raise type(exc)(label + " не создан: " + str(exc),hint=exc.hint) from None
            text = self.store.get(name)
            if text is not None:
                if not can_manage:
                    return []
                if arguments:
                    raise InputError("Сохранённая команда вызывается без аргументов")
                return [text]
        return []
