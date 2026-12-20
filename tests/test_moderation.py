from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import aiohttp
from aiohttp import web
import pytest
from twitchio import Message
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.moderation import TwitchModeration, definition, matches, SCOPE
from twitch_bot.service import CommandService


@pytest.fixture
def store(tmp_path):
    with CommandStore(tmp_path / 'rules.sqlite3') as store:
        yield store


@pytest.mark.parametrize('text,expected',[
    ('bad',('bad',600)),('"BAD  phrase"',('bad phrase',600)),
    ('bad 30',('bad',30)),('bad 10m',('bad',600)),('bad 2h',('bad',7200)),
    ('bad 14d',('bad',1209600)),('bad бан',('bad',None)),('"bad phrase" навсегда',('bad phrase',None)),
])
def test_rule_parsing(text,expected):
    assert definition(text) == expected


@pytest.mark.parametrize('text',['','bad 0','bad 15d','bad -1','bad 2.5h','"unfinished','"'+ 'x'*201+'"'])
def test_invalid_rule_definition(text):
    with pytest.raises(UserError): definition(text)


def test_literal_matching_and_boundaries():
    assert matches('bad phrase','BAD   PHRASE!')
    assert matches('bad','ｂａｄ!')
    assert not matches('bad','badminton')
    assert not matches('a.b','axb')
    assert matches('a.b','a.b!')


async def test_rules_admin_only_and_no_scope_does_not_claim_working_timeout(store):
    moderator = SimpleNamespace(enabled=False,punish=AsyncMock())
    service = CommandService(store=store,moderator=moderator)
    assert await service.execute('!банс bad',actor_id='9') == []
    assert not store.rules()
    reply = await service.execute('!банс bad',actor_id='1',can_manage=True)
    assert 'таймаут 600' in reply[0] and 'наказания бота отключены' in reply[0]
    moderator.punish.assert_not_awaited()


async def test_rule_lifecycle_persistence_and_update(tmp_path):
    path = tmp_path / 'saved.sqlite3'
    with CommandStore(path) as store:
        service = CommandService(store=store)
        await service.execute('!банс "bad phrase" 10m',actor_id='1',can_manage=True)
        await service.execute('!банс "bad phrase" бан',actor_id='1',can_manage=True)
    with CommandStore(path) as store:
        assert store.rules() == [('bad phrase',None)]
        await CommandService(store=store).execute("!банс удалить 'bad phrase'",actor_id='1',can_manage=True)
        assert not store.rules()


async def test_moderation_chooses_strongest_and_deduplicates(store):
    store.set_rule('bad',600,'1')
    store.set_rule('bad phrase',None,'1')
    moderator = SimpleNamespace(enabled=True,punish=AsyncMock())
    service = CommandService(store=store,moderator=moderator,clock=lambda:100)
    assert not await service.moderate('bad phrase',actor_id='1',protected=True)
    assert not await service.moderate('badminton',actor_id='9',protected=False)
    assert await service.moderate('BAD PHRASE!',actor_id='9',protected=False)
    moderator.punish.assert_awaited_once_with('9',None)
    assert await service.moderate('bad phrase',actor_id='9',protected=False)
    assert moderator.punish.await_count == 1


async def test_failed_api_propagates_not_success(store):
    store.set_rule('bad',600,'1')
    moderator = SimpleNamespace(enabled=True,punish=AsyncMock(side_effect=UserError('Forbidden')))
    with pytest.raises(UserError):
        await CommandService(store=store,moderator=moderator).moderate('bad',actor_id='9',protected=False)


@pytest.mark.parametrize('protected',[False,True])
async def test_real_chat_moderation_before_other_commands(store,protected):
    store.set_rule('bad',600,'1')
    moderator = SimpleNamespace(enabled=True,punish=AsyncMock())
    service = CommandService(store=store,moderator=moderator)
    service.execute = AsyncMock(return_value=[])
    channel = SimpleNamespace(name='streamer',send=AsyncMock())
    message = Message(content='bad',author=SimpleNamespace(id='9',name='viewer',is_mod=protected),channel=channel,tags={})
    bot = SimpleNamespace(config=Config('client','token','streamer'),service=service)
    await StreamBot.event_message(bot,message)
    moderator.punish.assert_not_awaited()
    service.execute.assert_awaited_once()



@pytest.fixture
async def server():
    requests, state = [], {'status':200}
    async def handle(request):
        requests.append((request.method,request.path,dict(request.query),await request.json() if request.can_read_body else None))
        if request.path == '/users': return web.json_response({'data':[{'id':'42'}]})
        return web.json_response({'data':[]},status=state['status'])
    app=web.Application()
    app.router.add_route('*','/{tail:.*}',handle)
    runner=web.AppRunner(app)
    await runner.setup()
    import socket
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    await web.SockSite(runner,sock).start()
    try: yield f'http://127.0.0.1:{sock.getsockname()[1]}',requests,state
    finally: await runner.cleanup()


@pytest.mark.parametrize('duration',[None,600])
async def test_official_http_payload_for_ban_or_timeout(server,duration):
    url,requests,_=server
    async with aiohttp.ClientSession() as session:
        api=TwitchModeration(Config('client','test-token','streamer'),session,{'user_id':'7','scopes':[SCOPE]})
        api.base_url=url
        await api.punish('9',duration)
        assert requests[0][:3] == ('GET','/users',{'login':'streamer'})
        method,path,params,body=requests[1]
        assert (method,path)==('POST','/moderation/bans')
        assert params=={'broadcaster_id':'42','moderator_id':'7'}
        assert body['data']['user_id']=='9'
        if duration is None: assert 'duration' not in body['data']
        else: assert body['data']['duration']==600


@pytest.mark.parametrize('status',[400,401,403,429,503])
async def test_failed_mutation_no_automatic_retry(server,status):
    url,requests,state=server
    state['status']=status
    async with aiohttp.ClientSession() as session:
        api=TwitchModeration(Config('client','test-token','streamer'),session,{'user_id':'7','scopes':[SCOPE]})
        api.base_url=url
        with pytest.raises(UserError): await api.punish('9',600)
        assert sum(row[0]=='POST' for row in requests)==1


async def test_missing_scope_never_calls_http():
    api=TwitchModeration(Config('client','test-token','streamer'),None,{'user_id':'7','scopes':['chat:read','chat:edit']})
    with pytest.raises(UserError,match=SCOPE): await api.punish('9',600)


@pytest.mark.parametrize('user_id',['login:viewer','7','42'])
async def test_bot_owner_and_missing_user_id_are_protected(user_id):
    api=TwitchModeration(Config('client','test-token','streamer'),None,{'user_id':'7','scopes':[SCOPE]})
    api.channel_id='42'
    api.request=AsyncMock()
    with pytest.raises(UserError): await api.punish(user_id,600)
    api.request.assert_not_awaited()


def test_legacy_rules_import_only_once(tmp_path):
    import sqlite3
    path=tmp_path/'legacy-rules.sqlite3'
    conn=sqlite3.connect(path)
    conn.executescript("CREATE TABLE blocked_rules(phrase TEXT,duration INTEGER,created_by TEXT); INSERT INTO blocked_rules VALUES('BAD',600,'1');")
    conn.close()
    with CommandStore(path) as store:
        assert store.rules()==[('bad',600)]
        store.delete_rule('bad')
    with CommandStore(path) as store:
        assert store.rules()==[]
        assert store.connection.execute('SELECT count(*) FROM blocked_rules').fetchone()[0]==1


async def test_delete_only_rule_persists_and_never_punishes(store):
    api = SimpleNamespace(execute_slash=AsyncMock())
    service = CommandService(store=store, events=api)
    await service.execute('!банс "bad phrase" DEL', actor_id='1', can_manage=True)
    with CommandStore(store.connection.execute('PRAGMA database_list').fetchone()[2]) as reopened:
        assert reopened.deletion_phrases() == ['bad phrase']
    for text, protected, mid in [('bad phrases', False, 'a'), ('bad phrase', True, 'b'), ('bad phrase', False, '')]:
        await service.execute(text, actor_id='2', can_manage=protected, message_id=mid)
    api.execute_slash.assert_not_awaited()
    assert await service.execute('Hi BAD phrase!', actor_id='2', message_id='msg-1') == []
    api.execute_slash.assert_awaited_once_with('/delete msg-1', 'bot')
    await service.execute('!банс удалить bad phrase', actor_id='1', can_manage=True)
    assert not store.deletion_phrases()


def test_delete_rule_replaces_ban_and_reverse(store):
    store.set_rule('word', None, '1')
    store.set_rule('word', 'del', '1')
    assert not store.rules()
    store.set_rule('word', 600, '1')
    assert not store.deletion_phrases()
