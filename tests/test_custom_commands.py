import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from twitchio import Message
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.service import CommandService


async def test_save_reopen_and_invoke(tmp_path):
    path = tmp_path / 'commands.sqlite3'
    with CommandStore(path) as store:
        service = CommandService(store=store)
        assert 'сохранена' in (await service.execute('!командадд !Правила Не спамить',actor_id='1',can_manage=True))[0]
    with CommandStore(path) as store:
        service = CommandService(store=store)
        assert await service.execute('!ПРАВИЛА',actor_id='2',can_manage=True) == ['Не спамить']
        assert await service.execute('!правила',actor_id='3') == []


async def test_viewer_cannot_add_and_duplicate_does_not_overwrite(tmp_path):
    with CommandStore(tmp_path / 'commands.sqlite3') as store:
        service = CommandService(store=store)
        assert await service.execute('!командадд !test hello',actor_id='3') == []
        assert store.get('test') is None
        await service.execute('!командадд !test original',actor_id='1',can_manage=True)
        with pytest.raises(UserError):
            await service.execute('!командадд !TEST replace',actor_id='1',can_manage=True)
        assert store.get('test') == 'original'


@pytest.mark.parametrize('definition',['!помощь text','!ам text','!пред text','!командадд text','name text','!bad/name text','!x','!x '+ 'a'*451])
async def test_invalid_definitions_do_not_save(tmp_path,definition):
    with CommandStore(tmp_path / 'commands.sqlite3') as store:
        with pytest.raises(UserError):
            await CommandService(store=store).execute('!командадд '+definition,actor_id='1',can_manage=True)
        assert store.connection.execute('SELECT count(*) FROM custom_commands').fetchone()[0] == 0


@pytest.mark.parametrize('name,is_mod,tags,allowed',[
    ('streamer',False,None,True),('mod',True,None,True),('mod',False,{'mod':'1'},True),('viewer',False,None,False),
])
async def test_real_message_roles_for_creation_and_text_output(tmp_path,name,is_mod,tags,allowed):
    with CommandStore(tmp_path / 'commands.sqlite3') as store:
        channel = SimpleNamespace(name='streamer',send=AsyncMock())
        message = Message(content='!командадд !test /ban somebody',author=SimpleNamespace(id='1',name=name,is_mod=is_mod),channel=channel,tags={})
        message._tags = tags
        bot = SimpleNamespace(config=Config('client','token','streamer'),service=CommandService(store=store))
        await StreamBot.event_message(bot,message)
        assert (store.get('test') is not None) is allowed
        if allowed:
            message.content = '!test'
            await StreamBot.event_message(bot,message)
            assert channel.send.await_args.args[0] == 'Сообщение: /ban somebody'


def test_import_legacy_text_templates_once_and_preserve_old_tables(tmp_path):
    path = tmp_path / 'old.sqlite3'
    conn = sqlite3.connect(path)
    conn.executescript('''CREATE TABLE templates(name TEXT PRIMARY KEY,payload TEXT,created_by TEXT);
        INSERT INTO templates VALUES('rules','{"text":"Keep"}','42');
        INSERT INTO templates VALUES('помощь','{"text":"Do not replace builtin"}','42');''')
    conn.close()
    with CommandStore(path) as store:
        assert store.get('rules') == 'Keep'
        assert store.get('помощь') is None
        assert store.connection.execute('SELECT count(*) FROM templates').fetchone()[0] == 2
        store.connection.execute("UPDATE templates SET payload='{}'")
        store.connection.commit()
    with CommandStore(path) as store:
        assert store.get('rules') == 'Keep'


async def test_delete_text_persists_and_name_can_be_reused(tmp_path):
    from twitch_bot.service import HELP
    path=tmp_path/'commands.sqlite3'
    with CommandStore(path) as store:
        service=CommandService(store=store)
        await service.execute('!командадд !правила Старый текст',actor_id='1',can_manage=True)
        assert await service.execute('!командел !ПРАВИЛА',actor_id='1',can_manage=True)==['Команда !правила удалена']
        assert await service.execute('!правила',actor_id='1',can_manage=True)==[]
    with CommandStore(path) as store:
        assert store.get('правила') is None
        service=CommandService(store=store)
        await service.execute('!командадд !правила Новый текст',actor_id='1',can_manage=True)
        assert await service.execute('!правила',actor_id='1',can_manage=True)==['Новый текст']
    assert '!командел' in HELP


@pytest.mark.parametrize('role',['owner','moderator','viewer'])
async def test_chat_delete_permissions(tmp_path,role):
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        store.add('test','text','1')
        channel=SimpleNamespace(name='streamer',send=AsyncMock())
        author=SimpleNamespace(id='2',name='streamer' if role=='owner' else 'user',is_mod=role=='moderator')
        message=Message(content='!командел !test',author=author,channel=channel,tags={})
        await StreamBot.event_message(SimpleNamespace(config=Config('client','token','streamer'),service=CommandService(store=store)),message)
        if role=='viewer':
            assert store.get('test')=='text'
            channel.send.assert_not_awaited()
        else:
            assert store.get('test') is None
            channel.send.assert_awaited_once_with('Команда !test удалена')


@pytest.mark.parametrize('arguments',['','test','!test extra','!помощь','!missing'])
async def test_bad_delete_does_not_remove_other_commands(tmp_path,arguments):
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        store.add('test','text','1')
        store.add_prediction('prediction','Title',['Yes','No'],'1')
        store.add_category('category','Minecraft','1')
        with pytest.raises(UserError):
            await CommandService(store=store).execute('!командел '+arguments,actor_id='1',can_manage=True)
        assert store.get('test')=='text'
        assert store.get_prediction('prediction') is not None
        assert store.get_category('category')=='Minecraft'


async def test_delete_prediction_template_persists_without_twitch_mutation(tmp_path):
    from twitch_bot.service import HELP
    path=tmp_path/'predictions.sqlite3'
    api=SimpleNamespace(create=AsyncMock(),cancel_prediction=AsyncMock())
    with CommandStore(path) as store:
        service=CommandService(store=store,events=api)
        await service.execute('!предадд !финал Победим? | Да | Нет | 5м',actor_id='1',can_manage=True)
        reply=await service.execute('!преддел !ФИНАЛ',actor_id='1',can_manage=True)
        assert reply==['Шаблон прогноза !финал удалён']
        assert await service.execute('!финал',actor_id='1',can_manage=True)==[]
        api.create.assert_not_awaited()
        api.cancel_prediction.assert_not_awaited()
    with CommandStore(path) as store:
        assert store.get_prediction('финал') is None
        await CommandService(store=store).execute('!предадд !финал Да Нет',actor_id='1',can_manage=True)
        assert store.get_prediction('финал') is not None
    assert '!преддел' in HELP


@pytest.mark.parametrize('role',['owner','moderator','viewer'])
async def test_prediction_delete_chat_roles(tmp_path,role):
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        store.add_prediction('final','Title',['Yes','No'],'1')
        channel=SimpleNamespace(name='streamer',send=AsyncMock())
        author=SimpleNamespace(id='2',name='streamer' if role=='owner' else 'user',is_mod=role=='moderator')
        message=Message(content='!преддел !final',author=author,channel=channel,tags={})
        await StreamBot.event_message(SimpleNamespace(config=Config('client','token','streamer'),service=CommandService(store=store)),message)
        if role=='viewer':
            assert store.get_prediction('final') is not None
            channel.send.assert_not_awaited()
        else:
            assert store.get_prediction('final') is None
            channel.send.assert_awaited_once_with('Шаблон прогноза !final удалён')


@pytest.mark.parametrize('arguments',['','final','!final extra','!помощь','!missing','!text','!category'])
async def test_bad_prediction_delete_preserves_other_templates(tmp_path,arguments):
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        store.add('text','Text','1')
        store.add_prediction('final','Title',['Yes','No'],'1')
        store.add_category('category','Minecraft','1')
        with pytest.raises(UserError):
            await CommandService(store=store).execute('!преддел '+arguments,actor_id='1',can_manage=True)
        assert store.get('text')=='Text'
        assert store.get_prediction('final') is not None
        assert store.get_category('category')=='Minecraft'


@pytest.mark.parametrize('name', ['category', 'poll', 'prediction'])
async def test_common_delete_removes_selected_saved_command(tmp_path, name):
    with CommandStore(tmp_path / 'commands.sqlite3') as store:
        store.add_category('category', 'Minecraft', '1')
        store.add_poll('poll', 'Question', ['Yes', 'No'], '1')
        store.add_prediction('prediction', 'Question', ['Yes', 'No'], '1')
        service = CommandService(store=store)
        assert await service.execute(f'!командел !{name}', actor_id='1', can_manage=True) == [
            f'Команда !{name} удалена'
        ]
        remaining = {row['name'] for row in store.list_commands() if row['kind'] != 'builtin'}
        assert remaining == {'category', 'poll', 'prediction'} - {name}
