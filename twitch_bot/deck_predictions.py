"""Associate a deck launch with the exact Twitch prediction, across panel sessions."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import re

from .audit import PANEL_ACTOR
from .errors import InputError, UserError

STATUSES = {'ACTIVE', 'LOCKED', 'RESOLVED', 'CANCELED'}


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9-]{1,128}', value) is not None


def prediction_state(row):
    if not isinstance(row, dict) or not identifier(row.get('id')) or not isinstance(row.get('status'), str) or row['status'] not in STATUSES:
        raise UserError('Twitch не подтвердил состояние прогноза. Проверьте его на канале перед повтором.')
    outcomes = row.get('outcomes', [])
    if not isinstance(outcomes, list) or not 2 <= len(outcomes) <= 5 or any(
        not isinstance(item, dict) or not identifier(item.get('id')) or not isinstance(item.get('title'), str)
        for item in outcomes
    ):
        raise UserError('Twitch не вернул варианты прогноза. Проверьте его на канале перед повтором.')
    winning = row.get('winning_outcome_id')
    if winning is not None and (not identifier(winning) or winning not in {item['id'] for item in outcomes}):
        raise UserError('Twitch не вернул победивший вариант этого прогноза')
    return {'id':row['id'], 'title':str(row.get('title', 'Прогноз'))[:100], 'status':row['status'],
            'outcomes':[{'id':item['id'], 'title':item['title'][:100]} for item in outcomes],
            'winning_outcome_id':row.get('winning_outcome_id')}


class DeckPredictions:
    def __init__(self, service):
        self.service = service
        self.origin = ContextVar('deck_prediction_origin', default=None)

    @property
    def key(self):
        return 'deck_prediction:' + self.service.channel_name.lstrip('#').casefold()

    @contextmanager
    def launch(self, content):
        parts = content.lstrip().split(maxsplit=1)
        if not parts or not parts[0].startswith('!'):raise InputError('Укажите !команду')
        name = parts[0][1:].casefold()
        if not re.fullmatch(r'[\w-]{1,25}', name):raise InputError('Неверное имя команды')
        name = self.service.store.resolve_alias(name)
        token = self.origin.set(name)
        try:
            yield
        finally:
            self.origin.reset(token)

    def read(self):
        try:
            row = json.loads(self.service.store.setting(self.key, 'null'))
            if row is None:return None
            checked = prediction_state(row)
            if not isinstance(row.get('command'), str) or not re.fullmatch(r'[\w-]{1,25}', row['command']):return None
            return {**checked, 'command':row['command']}
        except (ValueError, TypeError, UserError):
            return None

    def write(self, row):
        self.service.store.set_setting(self.key, json.dumps(row, ensure_ascii=False))

    def created(self, result):
        """Called inside the shared event lock, before another launch can run."""
        command = self.origin.get()
        if command is None:
            # A new prediction outside the deck must not inherit an old tile.
            if self.read() is not None:self.write(None)
            return
        rows = result.get('data', []) if isinstance(result, dict) else []
        try:
            if not isinstance(rows, list) or len(rows) != 1:raise UserError('Twitch не вернул ID созданного прогноза. Проверьте канал перед повтором.')
            row = prediction_state(rows[0])
        except UserError:
            self.write(None)
            raise
        self.write({**row, 'command':command})

    async def refresh(self):
        async with self.service.event_lock:
            tracked = self.read()
            if tracked is None:return None
            if tracked['status'] in {'RESOLVED', 'CANCELED'}:
                return {**tracked, 'verified':True}
            try:
                if self.service.events is None:raise UserError('Twitch API не подключён')
                current = prediction_state(await self.service.events.get_prediction(tracked['id']))
                if current['id'] != tracked['id']:raise UserError('Twitch вернул другой прогноз')
                tracked = {**current, 'command':tracked['command']}
                self.write(tracked)
                return {**tracked, 'verified':True}
            except UserError as exc:
                return {**tracked, 'verified':False, 'sync_error':str(exc)}

    async def act(self, prediction_id, action, outcome_id=None):
        if not identifier(prediction_id) or not isinstance(action, str) or action not in {'lock','resolve','cancel'}:
            raise InputError('Укажите прогноз и действие')
        if action == 'resolve' and not identifier(outcome_id):raise InputError('Выберите победивший вариант')
        async with self.service.event_lock:
            tracked = self.read()
            if tracked is None or tracked['id'] != prediction_id:
                raise InputError('Эта карточка больше не связана с действующим прогнозом. Обновите панель.')
            if tracked['status'] not in {'ACTIVE','LOCKED'}:raise InputError('Этот прогноз уже завершён. Обновите панель.')
            if action == 'resolve' and outcome_id not in {item['id'] for item in tracked['outcomes']}:
                raise InputError('Выберите вариант этого прогноза')
            if self.service.events is None:raise UserError('Twitch API не подключён')
            labels = {'lock':'Закрытие приёма ставок прогноза', 'resolve':'Завершение прогноза', 'cancel':'Отмена прогноза'}
            details = {'Команда':'!'+tracked['command'], 'ID прогноза':prediction_id,
                       'Действие':action, 'Победивший вариант':outcome_id}
            try:
                result = prediction_state(await self.service.events.manage_prediction(prediction_id, action, outcome_id))
                expected = {'lock':'LOCKED','resolve':'RESOLVED','cancel':'CANCELED'}[action]
                if result['id'] != prediction_id or result['status'] != expected:
                    raise UserError('Twitch не подтвердил изменение этого прогноза. Обновите панель перед повтором.')
                if action == 'resolve' and result['winning_outcome_id'] != outcome_id:
                    raise UserError('Twitch не подтвердил победивший вариант. Проверьте прогноз на канале.')
            except UserError as exc:
                self.service.store.record_audit(actor_id='web', actor_name=PANEL_ACTOR, source='panel',
                    action=labels[action], target='!'+tracked['command'], status='failed', details={**details,'Ошибка':str(exc)})
                raise
            tracked = {**result, 'command':tracked['command']}
            self.write(tracked)
            self.service.store.record_audit(actor_id='web', actor_name=PANEL_ACTOR, source='panel',
                action=labels[action], target='!'+tracked['command'], details={**details,'Состояние':result['status']})
            return {**tracked, 'verified':True}
