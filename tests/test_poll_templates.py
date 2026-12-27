"""Saved poll commands use the same Twitch validation and permissions as !пулл."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from twitch_bot.custom_commands import CommandStore, command_name
from twitch_bot.errors import InputError, UserError
from twitch_bot.events import poll_template
from twitch_bot.service import CommandService, HELP


@pytest.mark.parametrize('text,expected', [
    ('!игра Во что играем? | Minecraft | ROBLOX | 2м', ('игра','Во что играем?',['Minecraft','ROBLOX'],120)),
    ('!игра "Minecraft" "Just Chatting"', ('игра','игра',['Minecraft','Just Chatting'],60)),
    ('!vote Yes No Maybe 1m', ('vote','vote',['Yes','No','Maybe'],60)),
    ('!vote 1 2 3 4 5', ('vote','vote',['1','2','3','4','5'],60)),
    ('!ИГРА Да Нет 15с', ('игра','игра',['Да','Нет'],15)),
    ('!игра Т | 1 | 2 | 3 | 4 | 5 | 30m', ('игра','Т',['1','2','3','4','5'],1800)),
    ('!игра ' + 'Т'*60 + ' | Да | Нет', ('игра','Т'*60,['Да','Нет'],60)),
])
def test_poll_template_formats(text,expected):
    assert poll_template(text)==expected


@pytest.mark.parametrize('text', [
    '', '!x', '!x "bad', '!x Т | Да | да', '!x Т | Да', '!x Т | Да | Нет | 14с',
    '!x Т | Да | Нет | 31м', '!x ' + 'Т'*61 + ' | Да | Нет',
    '!x Т | ' + 'Д'*26 + ' | Нет', '!x Т | 1 | 2 | 3 | 4 | 5 | 6',
    '!пулладд Т | Да | Нет',
])
def test_invalid_poll_templates(text):
    with pytest.raises(InputError):poll_template(text)


async def test_save_reopen_run_and_delete_without_creating_early(tmp_path):
    path=tmp_path/'commands.sqlite3'
    api=SimpleNamespace(create=AsyncMock())
    with CommandStore(path) as store:
        service=CommandService(store=store,events=api)
        reply=await service.execute('!пулладд !игра Во что играем? | Minecraft | ROBLOX | 2м',actor_id='mod',can_manage=True)
        assert 'сохранён' in reply[0]
        api.create.assert_not_awaited()
        assert store.audit_entries()['total']==0
    with CommandStore(path) as store:
        service=CommandService(store=store,events=api)
        assert await service.execute('!игра',actor_id='viewer')==[]
        with pytest.raises(InputError):await service.execute('!игра extra',actor_id='mod',can_manage=True)
        reply=await service.execute('!ИГРА',actor_id='mod',can_manage=True)
        assert 'Опрос «Во что играем?» создан' in reply[0]
        api.create.assert_awaited_once_with('polls','Во что играем?',['Minecraft','ROBLOX'],duration=120)
        assert store.audit_entries()['entries'][0]['action']=='Создание опроса по шаблону'
        assert await service.execute('!пуллдел !игра',actor_id='mod',can_manage=True)==['Шаблон опроса !игра удалён']
        assert await service.execute('!игра',actor_id='mod',can_manage=True)==[]
    with CommandStore(path) as store:assert store.get_poll('игра') is None
    assert '!пулладд' in HELP and '!пуллдел' in HELP


@pytest.mark.parametrize('other_kind', ['text','prediction','category','poll','alias'])
def test_poll_namespace_collisions_in_both_directions(tmp_path,other_kind):
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        def add_other(name):
            if other_kind=='text':store.add(name,'text','mod')
            elif other_kind=='prediction':store.add_prediction(name,'Title',['Yes','No'],'mod')
            elif other_kind=='category':store.add_category(name,'Minecraft','mod')
            elif other_kind=='poll':store.add_poll(name,'Title',['Yes','No'],'mod')
            else:store.add('alias-owner','text','mod',options={'aliases':[name]})
        add_other('occupied')
        with pytest.raises(InputError):store.add_poll('occupied','Poll',['Yes','No'],'mod')
        store.add_poll('saved','Poll',['Yes','No'],'mod')
        with pytest.raises(InputError):add_other('saved')
        for name in ('пулладд','пуллдел'):
            with pytest.raises(InputError):command_name('!'+name)


async def test_poll_settings_edit_and_literal_text(tmp_path):
    api=SimpleNamespace(create=AsyncMock())
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        store.add_poll('poll','$(math 2+2)',['1','2'],'mod',duration=15)
        row=next(row for row in store.list_commands() if row['name']=='poll')
        assert row['kind']=='poll' and row['updated_at'] and row['update_order']
        # An unchanged editor value must not turn the duration into another choice.
        store.edit_command('poll',row['value'])
        assert store.get_poll('poll')=={'title':'$(math 2+2)','outcomes':['1','2'],'duration':15}
        with pytest.raises(InputError):store.set_options('poll',{'user_level':'everyone'})
        store.set_options('poll',{'aliases':['vote'],'global_cooldown':10})
        now=[100]
        service=CommandService(store=store,events=api,clock=lambda:now[0])
        store.set_command_enabled('poll',False)
        assert await service.execute('!vote',actor_id='mod',can_manage=True)==[]
        store.set_command_enabled('poll',True)
        await service.execute('!vote',actor_id='mod',can_manage=True)
        api.create.assert_awaited_once_with('polls','$(math 2+2)',['1','2'],duration=15)
        assert await service.execute('!poll',actor_id='mod',can_manage=True)==[]
        now[0]+=11
        await service.execute('!командаизм !poll Новое название | Да | Нет | 3м',actor_id='mod',can_manage=True)
        assert store.get_poll('poll')['duration']==180
        assert store.delete_command('poll')
        assert store.resolve_alias('vote')=='vote'


async def test_api_failure_is_not_success_and_retains_hint(tmp_path):
    api=SimpleNamespace(create=AsyncMock(side_effect=UserError('Denied',hint='Scope hint')))
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        store.add_poll('poll','Title',['Yes','No'],'mod')
        service=CommandService(store=store,events=api)
        with pytest.raises(UserError,match='Опрос не создан') as error:
            await service.execute('!poll',actor_id='mod',can_manage=True)
        assert error.value.hint=='Scope hint'
        assert store.audit_entries()['entries'][0]['status']=='failed'


@pytest.mark.parametrize('command',['!пулладд !x Т | Да | Нет','!пуллдел !saved','!saved','!public'])
async def test_viewers_cannot_create_run_delete_or_bypass_via_public_wrapper(tmp_path,command):
    api=SimpleNamespace(create=AsyncMock())
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        store.add_poll('saved','Title',['Yes','No'],'mod')
        store.add('public','!saved','mod',options={'user_level':'everyone','response_type':'command'})
        assert await CommandService(store=store,events=api).execute(command,actor_id='viewer')==[]
        assert store.get_poll('x') is None and store.get_poll('saved') is not None
        api.create.assert_not_awaited()
