from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.service import CommandService


async def test_save_reopen_and_invoke_category_command(tmp_path):
    path=tmp_path/'categories.sqlite3'
    api=SimpleNamespace(set_category=AsyncMock(return_value='Just Chatting'))
    with CommandStore(path) as store:
        reply=await CommandService(store=store,events=api).execute('!gamen !Общение Just Chatting',actor_id='42',can_manage=True)
        assert 'сохранена' in reply[0]
        api.set_category.assert_not_awaited()
    with CommandStore(path) as store:
        service=CommandService(store=store,events=api)
        result=await service.execute('!ОБЩЕНИЕ',actor_id='42',can_manage=True)
        api.set_category.assert_awaited_once_with('Just Chatting')
        assert result==['Категория стрима изменена: Just Chatting']
        assert await service.execute('!общение',actor_id='9') == []
        with pytest.raises(UserError):await service.execute('!общение Other game',actor_id='42',can_manage=True)
        assert api.set_category.await_count==1


@pytest.mark.parametrize('definition',['!val VALORANT','!mc Minecraft','!gamen Minecraft','val Minecraft','!x','!x '+'a'*101])
async def test_creation_permissions_and_validation(tmp_path,definition):
    with CommandStore(tmp_path/'db.sqlite3') as store:
        service=CommandService(store=store)
        assert await service.execute('!gamen '+definition,actor_id='9') == []
        if definition!='!val VALORANT':
            with pytest.raises(UserError):await service.execute('!gamen '+definition,actor_id='42',can_manage=True)
        assert store.connection.execute('SELECT count(*) FROM category_commands').fetchone()[0]==0


@pytest.mark.parametrize('other_kind',['text','prediction','category'])
@pytest.mark.parametrize('category_first',[False,True])
def test_common_namespace_prevents_overwrites(tmp_path,other_kind,category_first):
    with CommandStore(tmp_path/'db.sqlite3') as store:
        def category():store.add_category('x','Minecraft','42')
        def other():
            if other_kind=='text':store.add('x','Text','42')
            elif other_kind=='prediction':store.add_prediction('x','Title',['Y','N'],'42')
            else:category()
        first,second=(category,other) if category_first else (other,category)
        first()
        with pytest.raises(UserError):second()


async def test_category_error_preserves_template_and_no_false_success(tmp_path):
    with CommandStore(tmp_path/'db.sqlite3') as store:
        store.add_category('x','Unknown game','42')
        api=SimpleNamespace(set_category=AsyncMock(side_effect=UserError('Not found')))
        with pytest.raises(UserError,match='Категория не изменена'):
            await CommandService(store=store,events=api).execute('!x',actor_id='42',can_manage=True)
        assert store.get_category('x')=='Unknown game'


async def test_gamen_delete_only_removes_saved_category_for_moderator(tmp_path):
    path = tmp_path / 'categories.sqlite3'
    with CommandStore(path) as store:
        service = CommandService(store=store)
        store.add_category('gta6', 'Grand Theft Auto VI', '42')
        store.add('hello', 'Hello', '42')
        store.set_command_enabled('gta6', False)
        assert await service.execute('!gamen удалить !gta6', actor_id='viewer') == []
        assert store.get_category('gta6') == 'Grand Theft Auto VI'
        with pytest.raises(UserError):
            await service.execute('!gamen удалить !hello', actor_id='42', can_manage=True)
        assert await service.execute('!gamen удалить !GTA6', actor_id='42', can_manage=True) == [
            'Команда смены категории !gta6 удалена'
        ]
    with CommandStore(path) as store:
        assert store.get('hello') == 'Hello'
        assert store.get_category('gta6') is None
        store.add_category('gta6', 'Grand Theft Auto VI', '42')
        assert store.command_enabled('gta6')
