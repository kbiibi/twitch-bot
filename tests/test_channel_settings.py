from types import SimpleNamespace
from unittest.mock import AsyncMock
import aiohttp
from aiohttp import web
import pytest
from twitchio import Message
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore, command_name
from twitch_bot.errors import InputError, UserError
from twitch_bot.helix import Helix
from twitch_bot.service import CommandService


@pytest.mark.parametrize('command,method,value',[
    ('!t Новый стрим','set_title','Новый стрим'),('!g Just Chatting','set_category','Just Chatting'),
])
async def test_dispatch_and_viewer_denial(command,method,value):
    api=SimpleNamespace(set_title=AsyncMock(return_value='Новый стрим'),set_category=AsyncMock(return_value='Just Chatting'))
    service=CommandService(events=api)
    assert await service.execute(command,actor_id='9') == []
    getattr(api,method).assert_not_awaited()
    reply=await service.execute(command,actor_id='42',can_manage=True)
    getattr(api,method).assert_awaited_once_with(value)
    assert 'изменен' in reply[0] or 'изменена' in reply[0]


@pytest.mark.parametrize('command',['!t','!g'])
async def test_missing_arguments_and_scope_failure(command):
    api=SimpleNamespace(set_title=AsyncMock(side_effect=UserError('Missing scope',hint='channel:manage:broadcast')),
                        set_category=AsyncMock(side_effect=UserError('Missing scope',hint='channel:manage:broadcast')))
    service=CommandService(events=api)
    if command=='!g':
        with pytest.raises(UserError,match='Формат'):await service.execute(command,actor_id='1',can_manage=True)
    with pytest.raises(UserError,match='не изменен') as exc:
        await service.execute(command+' Test',actor_id='1',can_manage=True)
    assert exc.value.hint=='channel:manage:broadcast'


@pytest.fixture
async def server():
    received,state=[],{'categories':[{'id':'509658','name':'Just Chatting'}],'cursor':None,'patch_status':204}
    async def handle(request):
        received.append((request.method,request.path,dict(request.query),await request.json() if request.can_read_body else None))
        if request.path == '/games':
            return web.json_response({'data': state.get('games', [])})
        if request.path=='/search/categories':
            return web.json_response({'data':state['categories'],'pagination':{'cursor':state['cursor']} if state['cursor'] else {}})
        if state['patch_status']==204:return web.Response(status=204)
        return web.json_response({'error':'Forbidden'},status=state['patch_status'])
    app=web.Application()
    app.router.add_route('*','/{tail:.*}',handle)
    runner=web.AppRunner(app)
    await runner.setup()
    import socket
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    await web.SockSite(runner,sock).start()
    try:yield f'http://127.0.0.1:{sock.getsockname()[1]}',received,state
    finally:await runner.cleanup()


def client(session,url,scope=True):
    api=Helix(Config('client','test-token','streamer'),session,
              {'user_id':'42','scopes':['channel:manage:broadcast'] if scope else []})
    api.base_url,api.channel_id=url,'42'
    return api


async def test_real_http_partial_updates_do_not_reset_other_fields(server):
    url,received,_=server
    async with aiohttp.ClientSession() as session:
        api=client(session,url)
        assert await api.set_title('Новый стрим')=='Новый стрим'
        assert received[-1]==('PATCH','/channels',{'broadcaster_id':'42'},{'title':'Новый стрим'})
        assert await api.set_category('Just Chatting')=='Just Chatting'
        assert received[-3] == ('GET', '/games', {'name': 'Just Chatting'}, None)
        assert received[-2]==('GET','/search/categories',{'query':'Just Chatting','first':'100'},None)
        assert received[-1][3]=={'game_id':'509658'}


@pytest.mark.parametrize('categories,cursor',[
    ([],None),([{'id':'1','name':'Game A'},{'id':'2','name':'Game B'}],None),
    ([{'id':'1','name':'Game A'}],'next-page'),
])
async def test_missing_or_ambiguous_category_never_changes_channel(server,categories,cursor):
    url,received,state=server
    state['categories'],state['cursor']=categories,cursor
    async with aiohttp.ClientSession() as session:
        with pytest.raises(UserError):await client(session,url).set_category('Game')
    assert not any(row[0]=='PATCH' for row in received)


async def test_exact_match_beats_other_search_results(server):
    url,received,state=server
    state['categories']=[{'id':'1','name':'Game A'},{'id':'2','name':'Game B'}]
    async with aiohttp.ClientSession() as session:
        assert await client(session,url).set_category('game b')=='Game B'
    assert received[-1][3]=={'game_id':'2'}


@pytest.mark.parametrize('title',['','x'*141,'bad\nname'])
async def test_invalid_title_no_http(server,title):
    url,received,_=server
    async with aiohttp.ClientSession() as session:
        with pytest.raises(UserError):await client(session,url).set_title(title)
    assert not received


async def test_missing_broadcast_scope_never_sends_http(server):
    url,received,_=server
    async with aiohttp.ClientSession() as session:
        api=client(session,url,scope=False)
        with pytest.raises(UserError) as error:await api.set_title('New title')
        assert 'channel:manage:broadcast' in error.value.hint
    assert not received


async def test_rejected_update_no_retry(server):
    url,received,state=server
    state['patch_status']=403
    async with aiohttp.ClientSession() as session:
        with pytest.raises(UserError):await client(session,url).set_title('New title')
    assert len(received)==1


@pytest.mark.parametrize('name',['!t','!g'])
def test_channel_commands_reserved(name):
    with pytest.raises(UserError):command_name(name)


@pytest.mark.parametrize('login,is_mod,tags,allowed',[
    ('streamer',False,None,True),('moderator',True,None,True),
    ('moderator',False,{'mod':'1'},True),('viewer',False,None,False),
])
async def test_actual_chat_role_handling(login,is_mod,tags,allowed):
    api=SimpleNamespace(set_title=AsyncMock(return_value='Hello'))
    service=CommandService(events=api)
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    message=Message(content='!t Hello',author=SimpleNamespace(id='42',name=login,is_mod=is_mod),channel=channel,tags={})
    message._tags=tags
    await StreamBot.event_message(SimpleNamespace(config=Config('client','token','streamer'),service=service),message)
    assert api.set_title.await_count==int(allowed)


@pytest.mark.parametrize('command,category',[
    ('!mc','Minecraft'),('!rb','ROBLOX'),('!cs','Counter-Strike'),('!j','Just Chatting'),('!MC','Minecraft'),
])
async def test_fixed_category_shortcuts(command,category):
    api=SimpleNamespace(set_category=AsyncMock(return_value=category),set_title=AsyncMock())
    service=CommandService(events=api)
    assert await service.execute(command,actor_id='9') == []
    api.set_category.assert_not_awaited()
    replies=await service.execute(command,actor_id='42',can_manage=True)
    api.set_category.assert_awaited_once_with(category)
    api.set_title.assert_not_awaited()
    assert replies==['Категория стрима изменена: '+category]


@pytest.mark.parametrize('name',['mc','rb','cs','j'])
async def test_shortcuts_reserved_and_do_not_accept_overrides(name):
    with pytest.raises(UserError):command_name('!'+name)
    api=SimpleNamespace(set_category=AsyncMock())
    with pytest.raises(UserError,match='без аргументов'):
        await CommandService(events=api).execute('!'+name+' Other game',actor_id='42',can_manage=True)
    api.set_category.assert_not_awaited()


async def test_bare_title_reads_live_title_without_changing_or_auditing(tmp_path):
    from twitch_bot.custom_commands import CommandStore
    api=SimpleNamespace(get_title=AsyncMock(side_effect=['Текущий стрим','Новое название']),set_title=AsyncMock())
    with CommandStore(tmp_path/'db') as store:
        store.edit_command('t','Название изменено!')
        service=CommandService(events=api,store=store)
        assert await service.execute('!t',actor_id='viewer')==[]
        api.get_title.assert_not_awaited()
        assert await service.execute('!t',actor_id='mod',can_manage=True)==['Название стрима: Текущий стрим']
        assert await service.execute('!t   ',actor_id='mod',can_manage=True)==['Название стрима: Новое название']
        api.set_title.assert_not_awaited()
        assert store.audit_entries()['entries']==[]


async def test_title_read_uses_bot_token_without_owner_permissions():
    api=Helix(Config('client','token','streamer'),None,{'user_id':'9','scopes':[]})
    api.channel_id='42'
    api.request=AsyncMock(return_value={'data':[{'title':'Актуальное название'}]})
    assert await api.get_title()=='Актуальное название'
    api.request.assert_awaited_once_with('GET','/channels',params={'broadcaster_id':'42'})


async def test_game_by_name_skips_search(server):
    url, received, state = server
    state["games"] = [{"id": "42", "name": "Game B"}]
    async with aiohttp.ClientSession() as session:
        assert await client(session, url).set_category("game b") == "Game B"
    assert received == [
        ("GET", "/games", {"name": "game b"}, None),
        ("PATCH", "/channels", {"broadcaster_id": "42"}, {"game_id": "42"}),
    ]


@pytest.mark.parametrize("fallback", [False, True])
async def test_among_us_prefers_original_release(server, fallback):
    url, received, state = server
    original = {"id": "510218", "name": "Among Us"}
    state["games"] = [] if fallback else [original]
    state["categories"] = [{"id": "999", "name": "Among Us"}, original]
    async with aiohttp.ClientSession() as session:
        assert await client(session, url).set_category("among  us") == "Among Us"
    assert received[0] == ("GET", "/games", {"id": "510218"}, None)
    assert received[-1][3] == {"game_id": "510218"}


async def test_among_us_never_substitutes_another_release(server):
    url, received, state = server
    state["categories"] = [{"id": "999", "name": "Among Us"}]
    async with aiohttp.ClientSession() as session:
        with pytest.raises(UserError):
            await client(session, url).set_category("Among Us")
    assert all(row[0] == "GET" for row in received)


async def test_saved_title_only_patches_title_on_invocation(server, tmp_path):
    url, received, state = server
    path = tmp_path / "commands.db"
    mod = dict(actor_id="42", can_manage=True)
    title = 'Вечер | "Among Us" — $(user) 🎮'
    async with aiohttp.ClientSession() as session:
        api = client(session, url)
        with CommandStore(path) as store:
            service = CommandService(store=store, events=api)
            assert "!titlen" in (await service.execute("!помощь", **mod))[0]
            assert await service.execute("!titlen !ночь " + title, actor_id="viewer") == []
            assert store.get_title("ночь") is None
            assert "сохранена" in (await service.execute("!TITLEN !Ночь " + title, **mod))[0]
            assert not received
        with CommandStore(path) as store:
            service = CommandService(store=store, events=api)
            assert await service.execute("!ночь", actor_id="viewer") == []
            with pytest.raises(InputError):
                await service.execute("!ночь Подмена", **mod)
            assert not received
            assert await service.execute("!НОЧЬ", **mod) == ["Название стрима изменено: " + title]
            assert received == [("PATCH", "/channels", {"broadcaster_id": "42"}, {"title": title})]
            await service.execute("!командаизм !ночь Ночной эфир", **mod)
            assert len(received) == 1
            state["patch_status"] = 403
            with pytest.raises(UserError, match="Название не изменено"):
                await service.execute("!ночь", **mod)
            assert received[-1][-1] == {"title": "Ночной эфир"}
            assert store.get_title("ночь") == "Ночной эфир"


async def test_title_namespace_validation_and_deletion(tmp_path):
    mod = dict(actor_id="42", can_manage=True)
    with CommandStore(tmp_path / "commands.db") as store:
        service = CommandService(store=store)
        store.add_category("game", "Minecraft", "42")
        store.set_options("game", {"aliases": ["play"]})
        for definition in ["!game Other", "!play Other", "!titlen Test", "!t Test", "x Test",
                           "!x", "!x One\nTwo", "!x " + "x" * 141, "удалить !game"]:
            with pytest.raises(InputError):
                await service.execute("!titlen " + definition, **mod)
        assert store.get_category("game") == "Minecraft"
        await service.execute("!titlen !x " + "я" * 140, **mod)
        for command in ["!gamen !x Minecraft", "!командадд !x Ответ", "!titlen !x другое",
                        "!пулладд !x Вопрос | Да | Нет", "!предадд !x Тест | Да | Нет",
                        "!gamen удалить !x", "!команданастр !x доступ=все"]:
            with pytest.raises(InputError):
                await service.execute(command, **mod)
        assert await service.execute("!titlen удалить !x", actor_id="viewer") == []
        assert store.get_title("x") == "я" * 140
        store.set_command_enabled("x", False)
        await service.execute("!titlen удалить !X", **mod)
        assert store.get_title("x") is None and store.command_enabled("x")
        await service.execute("!titlen !x Новый эфир", **mod)
        await service.execute("!командел !x", **mod)
        assert store.get_title("x") is None
