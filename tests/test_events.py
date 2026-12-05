from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock,Mock
import aiohttp
from aiohttp import web
import pytest
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.events import choices,prediction_template
from twitch_bot.helix import Helix
from twitch_bot.service import CommandService


@pytest.fixture
def api():
    return SimpleNamespace(lock_prediction=AsyncMock(),create=AsyncMock(),end_poll=AsyncMock(),winner=AsyncMock(return_value='Нет'),cancel_prediction=AsyncMock())


@pytest.mark.parametrize('text',['Т | Да | Нет','"Т" "Да" "Нет"'])
def test_input_formats(text):
    assert choices(text)==('Т',['Да','Нет'])
    assert len(choices('Т | 1 | 2 | 3 | 4 | 5',prediction=True)[1])==5


@pytest.mark.parametrize('text',['Т | Да','Т | 1 | 2 | 3 | 4 | 5 | 6','Т | Да | да','Т | | Нет','"bad'])
def test_bad_event_input(text):
    with pytest.raises(UserError):choices(text)


def test_short_and_full_templates():
    assert prediction_template('!финал "Да" "Нет"')==('финал','финал',['Да','Нет'],120)
    assert prediction_template('!финал Победим? | Да | Нет')==('финал','Победим?',['Да','Нет'],120)


@pytest.mark.parametrize('command',['!пулл Т | Да | Нет','!эндпулл','!пред Т | Да | Нет','!предвин 1','!предз','!эндпред','!предадд !x Да Нет'])
async def test_viewers_cannot_manage_events(api,command):
    assert await CommandService(events=api).execute(command,actor_id='9') == []
    api.create.assert_not_awaited()
    api.end_poll.assert_not_awaited()
    api.cancel_prediction.assert_not_awaited()
    api.lock_prediction.assert_not_awaited()


async def test_dispatch_success_and_cancel(api):
    service=CommandService(events=api)
    async def execute(text):return await service.execute(text,actor_id='1',can_manage=True)
    assert 'Опрос «Т» создан' in (await execute('!пулл Т | Да | Нет'))[0]
    api.create.assert_awaited_with('polls','Т',['Да','Нет'],duration=60)
    await execute('!эндпулл')
    api.end_poll.assert_awaited_once()
    await execute('!пред Т | Да | Нет')
    api.create.assert_awaited_with('predictions','Т',['Да','Нет'],duration=120)
    assert 'Нет' in (await execute('!предвин 2'))[0]
    assert 'CANCELED' in (await execute('!эндпред'))[0]
    api.cancel_prediction.assert_awaited_once()


async def test_creation_failure_never_says_created(api):
    api.create.side_effect=UserError('Нет разрешения',hint='Setup hint')
    with pytest.raises(UserError,match='Опрос не создан') as error:
        await CommandService(events=api).execute('!пулл Т | Да | Нет',actor_id='1',can_manage=True)
    assert error.value.hint=='Setup hint'


async def test_prediction_template_persists_and_has_shared_namespace(tmp_path,api):
    path=tmp_path/'events.sqlite3'
    with CommandStore(path) as store:
        service=CommandService(store=store,events=api)
        await service.execute('!предадд !финал Победим? | Да | Нет',actor_id='1',can_manage=True)
        with pytest.raises(UserError):
            await service.execute('!командадд !финал collision',actor_id='1',can_manage=True)
        store.add('rules','text','1')
        with pytest.raises(UserError):
            await service.execute('!предадд !rules Да Нет',actor_id='1',can_manage=True)
    with CommandStore(path) as store:
        service=CommandService(store=store,events=api)
        assert await service.execute('!финал',actor_id='9') == []
        with pytest.raises(UserError): await service.execute('!финал extra',actor_id='1',can_manage=True)
        await service.execute('!ФИНАЛ',actor_id='1',can_manage=True)
        api.create.assert_awaited_once_with('predictions','Победим?',['Да','Нет'],duration=120)


@pytest.fixture
async def server():
    received,state=[],{'data':{'data':[]},'status':200}
    async def handle(request):
        received.append((request.method,request.path,dict(request.query),await request.json() if request.can_read_body else None))
        return web.json_response(state['data'],status=state['status'])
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


async def test_real_http_payloads_and_state_transitions(server):
    url,received,state=server
    config=Config('client','test-token','streamer')
    async with aiohttp.ClientSession() as session:
        api=Helix(config,session,{'user_id':'42','scopes':['channel:manage:polls','channel:manage:predictions']})
        api.base_url=url
        api.channel_id='42'
        await api.create('polls','T',['Yes','No'])
        assert received[-1][3]=={'broadcaster_id':'42','title':'T','choices':[{'title':'Yes'},{'title':'No'}],'duration':60}
        await api.create('predictions','T',['Yes','No'])
        assert received[-1][3]['prediction_window']==120
        state['data']={'data':[{'id':'p','status':'ACTIVE','outcomes':[{'id':'a','title':'Yes'},{'id':'b','title':'No'}]}]}
        await api.winner(2)
        assert [row[3]['status'] for row in received if row[0]=='PATCH']==['LOCKED','RESOLVED']
        assert received[-1][3]['winning_outcome_id']=='b'
        await api.cancel_prediction()
        assert received[-1][3]=={'broadcaster_id':'42','id':'p','status':'CANCELED'}
        await api.end_poll()
        assert received[-1][3]['status']=='TERMINATED'


async def test_invalid_winner_and_failed_lock_do_not_resolve():
    api=Helix(Config('client','test-token','streamer'),None,{'user_id':'42'})
    api.owner_access=AsyncMock(return_value=('42','token'))
    api.current=AsyncMock(return_value={'id':'p','status':'ACTIVE','outcomes':[{'id':'a','title':'Yes'}]})
    api.request=AsyncMock(side_effect=UserError('Failed'))
    with pytest.raises(UserError):await api.winner(2)
    api.request.assert_not_awaited()
    with pytest.raises(UserError):await api.winner(1)
    assert api.request.await_count==1


@pytest.mark.parametrize('status',['ACTIVE','LOCKED'])
async def test_cancel_allows_active_and_locked(status):
    api=Helix(Config('client','test-token','streamer'),None,{'user_id':'42'})
    api.owner_access=AsyncMock(return_value=('42','token'))
    api.current=AsyncMock(return_value={'id':'p','status':status})
    api.request=AsyncMock()
    await api.cancel_prediction()
    assert api.request.await_args.kwargs['body']['status']=='CANCELED'


async def test_missing_owner_token_does_not_mutate():
    api=Helix(Config('client','bot-secret','streamer'),None,{'user_id':'9','scopes':['chat:read','chat:edit']})
    api.channel_id='42'
    api.request=AsyncMock()
    with pytest.raises(UserError,match='разрешение владельца'):
        await api.create('polls','T',['Y','N'])
    api.request.assert_not_awaited()


@pytest.mark.parametrize('owner,scope,allowed',[
    ('42','channel:manage:predictions',True),('99','channel:manage:predictions',False),('42','chat:read',False)])
async def test_optional_owner_token_validation(owner,scope,allowed):
    class Response:
        status=200
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return False
        async def json(self):return {'client_id':'client','user_id':owner,'scopes':[scope]}
    config=replace(Config('client','bot-secret','streamer'),channel_token='owner-secret')
    api=Helix(config,SimpleNamespace(get=Mock(return_value=Response())),{'user_id':'9'})
    api.channel_id='42'
    if allowed:assert await api.owner_access('channel:manage:predictions')==('42','owner-secret')
    else:
        with pytest.raises(UserError):await api.owner_access('channel:manage:predictions')
    assert 'owner-secret' not in repr(config)


def test_legacy_prediction_templates_import_once_without_deleting_archive(tmp_path):
    import sqlite3
    path=tmp_path/'legacy.sqlite3'
    conn=sqlite3.connect(path)
    conn.executescript('''CREATE TABLE templates_archive_v2(name TEXT,kind TEXT,payload TEXT,created_by TEXT);
        INSERT INTO templates_archive_v2 VALUES('final','prediction','{"title":"Final","outcomes":["Yes","No"]}','1');''')
    conn.close()
    with CommandStore(path) as store:
        assert store.get_prediction('final')=={'title':'Final','outcomes':['Yes','No']}
        assert store.connection.execute('SELECT count(*) FROM templates_archive_v2').fetchone()[0]==1
    with CommandStore(path) as store:
        assert store.get_prediction('final')['title']=='Final'
        assert store.connection.execute('SELECT count(*) FROM prediction_commands').fetchone()[0]==1


@pytest.mark.parametrize('text,seconds',[
    ('Т | Да | Нет | 5м',300), ('Т | Да | Нет 5м',300),
    ('"Т" "Да" "Нет" 300с',300), ('Т | Да | Нет | 30s',30),
    ('Т | Да | Нет | 2мин',120), ('Т | Да | Нет | 30сек',30),
    ('Т | 1 | 2 | 3 | 4 | 5 | 30m',1800),
])
def test_timed_event_parsing(text,seconds):
    from twitch_bot.events import event_definition
    title,outcomes,duration=event_definition(text,prediction=True)
    assert title=='Т' and len(outcomes) in range(2,6) and duration==seconds


@pytest.mark.parametrize('prediction,text,expected',[
    (False,'Т | Да | Нет',60),(True,'Т | 1 | 2 | 3 | 4 | 5',120),
    (False,'Т | Да | Нет | 15с',15),(True,'Т | Да | Нет | 30с',30),
])
def test_default_durations_and_numeric_choices(prediction,text,expected):
    from twitch_bot.events import event_definition
    assert event_definition(text,prediction=prediction)[2]==expected


@pytest.mark.parametrize('prediction,duration',[(False,'14с'),(True,'29с'),(True,'0м'),(False,'31м')])
async def test_invalid_duration_does_not_call_api(api,prediction,duration):
    command='!пред' if prediction else '!пулл'
    with pytest.raises(UserError,match='Время'):
        await CommandService(events=api).execute(command+' Т | Да | Нет | '+duration,actor_id='1',can_manage=True)
    api.create.assert_not_awaited()


async def test_timed_template_persists_and_invalid_time_not_saved(tmp_path,api):
    path=tmp_path/'timed.sqlite3'
    with CommandStore(path) as store:
        service=CommandService(store=store)
        await service.execute('!предадд !final Финал? | Да | Нет | 5м',actor_id='1',can_manage=True)
        with pytest.raises(UserError):
            await service.execute('!предадд !bad Т | Да | Нет | 31м',actor_id='1',can_manage=True)
        assert store.get_prediction('bad') is None
    with CommandStore(path) as store:
        assert store.get_prediction('final')['duration']==300
        response=await CommandService(store=store,events=api).execute('!final',actor_id='1',can_manage=True)
        api.create.assert_awaited_once_with('predictions','Финал?',['Да','Нет'],duration=300)
        assert '300 сек.' in response[0]
    assert prediction_template('!short Да Нет 2м')==('short','short',['Да','Нет'],120)


async def test_custom_duration_reaches_real_http_payload(server):
    url,received,_=server
    async with aiohttp.ClientSession() as session:
        api=Helix(Config('client','token','streamer'),session,
                  {'user_id':'42','scopes':['channel:manage:polls','channel:manage:predictions']})
        api.base_url=url
        api.channel_id='42'
        service=CommandService(events=api)
        for command in ['!пулл Т | Да | Нет | 5м','!пред Т | Да | Нет | 3м']:
            await service.execute(command,actor_id='1',can_manage=True)
        assert received[0][3]['duration']==300
        assert received[1][3]['prediction_window']==180
        assert received[0][3]['choices']==[{'title':'Да'},{'title':'Нет'}]
        assert received[1][3]['outcomes']==[{'title':'Да'},{'title':'Нет'}]


async def test_old_template_without_duration_uses_default(tmp_path,api):
    import json
    with CommandStore(tmp_path/'legacy.sqlite3') as store:
        with store.connection:
            store.connection.execute('INSERT INTO prediction_commands VALUES(?,?,?)',
                                     ('old',json.dumps({'title':'Т','outcomes':['Да','Нет']}),'1'))
        await CommandService(store=store,events=api).execute('!old',actor_id='1',can_manage=True)
        api.create.assert_awaited_once_with('predictions','Т',['Да','Нет'],duration=120)


@pytest.mark.parametrize('enabled,level',[(False,0),(True,1)])
async def test_twitch_automod_real_http_payload(server,enabled,level):
    from twitch_bot.helix import AUTOMOD_SCOPE
    url,received,state=server
    state['data']={'data':[{'overall_level':level}]}
    async with aiohttp.ClientSession() as session:
        api=Helix(Config('client','bot-token','streamer'),session,{'user_id':'7','scopes':[AUTOMOD_SCOPE]})
        api.channel_id='42'
        api.base_url=url
        assert await api.set_automod(enabled)==level
    assert received==[('PUT','/moderation/automod/settings',{'broadcaster_id':'42','moderator_id':'7'},{'overall_level':level})]


async def test_twitch_automod_missing_scope_makes_no_request():
    api=Helix(Config('client','token','streamer'),Mock(),{'user_id':'7','scopes':[]})
    api.request=AsyncMock()
    with pytest.raises(UserError,match='moderator:manage:automod_settings'):
        await api.set_automod(False)
    api.request.assert_not_awaited()


async def test_twitch_automod_owner_token_fallback():
    from twitch_bot.helix import AUTOMOD_SCOPE
    api=Helix(Config('client','bot-token','streamer',channel_token='owner-token'),Mock(),{'user_id':'7','scopes':[]})
    api.owner_access=AsyncMock(return_value=('42','owner-token'))
    api.request=AsyncMock(return_value={'data':[{'overall_level':0}]})
    await api.set_automod(False)
    api.owner_access.assert_awaited_once_with(AUTOMOD_SCOPE)
    api.request.assert_awaited_once_with('PUT','/moderation/automod/settings',
        params={'broadcaster_id':'42','moderator_id':'42'},body={'overall_level':0},token='owner-token')


@pytest.mark.parametrize('result',[{}, {'data':[]}, {'data':[{'overall_level':4}]}])
async def test_twitch_automod_requires_confirmed_response(result):
    from twitch_bot.helix import AUTOMOD_SCOPE
    api=Helix(Config('client','token','streamer'),Mock(),{'user_id':'7','scopes':[AUTOMOD_SCOPE]})
    api.channel_id='42'
    api.request=AsyncMock(return_value=result)
    with pytest.raises(UserError,match='не подтвердил'):
        await api.set_automod(False)


@pytest.mark.parametrize('status',[401,403,429,500])
async def test_twitch_automod_http_failure_not_retried(server,status):
    from twitch_bot.helix import AUTOMOD_SCOPE
    url,received,state=server
    state['status']=status
    async with aiohttp.ClientSession() as session:
        api=Helix(Config('client','token','streamer'),session,{'user_id':'7','scopes':[AUTOMOD_SCOPE]})
        api.channel_id='42'
        api.base_url=url
        with pytest.raises(UserError):
            await api.set_automod(False)
    assert len(received)==1


async def test_automod_blocked_term_http_payload(server):
    from twitch_bot.helix import BLOCKED_TERMS_SCOPE
    url,received,state=server
    state['data']={'data':[{'id':'term-id','text':'some phrase'}]}
    async with aiohttp.ClientSession() as session:
        api=Helix(Config('client','token','streamer'),session,{'user_id':'7','scopes':[BLOCKED_TERMS_SCOPE]})
        api.channel_id='42'
        api.base_url=url
        reply=await CommandService(events=api).execute('!ам блок some phrase',actor_id='1',can_manage=True)
    assert reply==['В блокируемые слова Twitch добавлено: some phrase']
    assert received==[('POST','/moderation/blocked_terms',{'broadcaster_id':'42','moderator_id':'7'},{'text':'some phrase'})]


@pytest.mark.parametrize('text',['a','x'*501,'line\nbreak','nul\x00text'])
async def test_invalid_blocked_term_no_request(text):
    api=Helix(Config('client','token','streamer'),Mock(),{'user_id':'7','scopes':[]})
    api.request=AsyncMock()
    with pytest.raises(UserError):
        await api.add_blocked_term(text)
    api.request.assert_not_awaited()


async def test_blocked_term_requires_its_own_scope():
    from twitch_bot.helix import AUTOMOD_SCOPE
    api=Helix(Config('client','token','streamer'),Mock(),{'user_id':'7','scopes':[AUTOMOD_SCOPE]})
    api.request=AsyncMock()
    with pytest.raises(UserError,match='moderator:manage:blocked_terms'):
        await api.add_blocked_term('word')
    api.request.assert_not_awaited()


@pytest.mark.parametrize('result',[{}, {'data':[]}, {'data':[{'id':'x','text':'other'}]}])
async def test_blocked_term_not_confirmed_never_says_added(result):
    from twitch_bot.helix import BLOCKED_TERMS_SCOPE
    api=Helix(Config('client','token','streamer'),Mock(),{'user_id':'7','scopes':[BLOCKED_TERMS_SCOPE]})
    api.channel_id='42'
    api.request=AsyncMock(return_value=result)
    with pytest.raises(UserError,match='не подтвердил'):
        await api.add_blocked_term('word')


@pytest.mark.parametrize('command',['!ам блок word','!ам разрешить word','!ам блок','!ам разрешить'])
async def test_viewer_cannot_manage_automod_terms(command):
    api=SimpleNamespace(add_blocked_term=AsyncMock(),set_automod=AsyncMock(),allowed_terms_help=Mock())
    assert await CommandService(events=api).execute(command,actor_id='viewer')==[]
    api.add_blocked_term.assert_not_awaited()
    api.set_automod.assert_not_awaited()
    api.allowed_terms_help.assert_not_called()


async def test_allowed_terms_reports_api_limitation_without_mutation():
    api=Helix(Config('client','token','streamer'),Mock(),{'user_id':'7','scopes':[]})
    api.request=AsyncMock()
    reply=await CommandService(events=api).execute('!ам разрешить word',actor_id='1',can_manage=True)
    assert 'Слово не добавлено' in reply[0]
    assert 'https://dashboard.twitch.tv/u/streamer/settings/moderation' in reply[0]
    api.request.assert_not_awaited()


@pytest.mark.parametrize('command',['!ам блок','!ам разрешить'])
async def test_automod_term_requires_text(command):
    with pytest.raises(UserError,match='Формат'):
        await CommandService().execute(command,actor_id='1',can_manage=True)


@pytest.mark.parametrize('text,title,outcomes,duration',[
    ('Сегодня победим да нет','Сегодня победим',['да','нет'],60),
    ('Сегодня  точно   победим да нет 5м','Сегодня точно победим',['да','нет'],300),
    ('Название вариант1 вариант2','Название',['вариант1','вариант2'],60),
    ('"Сегодня победим" "Конечно да" "Скорее нет" 3м','Сегодня победим',['Конечно да','Скорее нет'],180),
    ('Сегодня победим | Да | Нет | Не знаю | 5м','Сегодня победим',['Да','Нет','Не знаю'],300),
    ('Т | 1 | 2 | 3 | 4 | 5','Т',['1','2','3','4','5'],60),
])
def test_poll_multiword_title_and_explicit_choices(text,title,outcomes,duration):
    from twitch_bot.events import event_definition
    assert event_definition(text)==(title,outcomes,duration)


async def test_space_separated_poll_payload_has_full_title_and_two_choices(server):
    url,received,_=server
    async with aiohttp.ClientSession() as session:
        api=Helix(Config('client','token','streamer'),session,
                  {'user_id':'42','scopes':['channel:manage:polls']})
        api.base_url=url
        api.channel_id='42'
        service=CommandService(events=api)
        reply=await service.execute('!пулл Сегодня победим да нет 5м',actor_id='1',can_manage=True)
    assert received[0][3]=={'broadcaster_id':'42','title':'Сегодня победим',
                           'choices':[{'title':'да'},{'title':'нет'}],'duration':300}
    assert 'Сегодня победим' in reply[0]
    assert '300 сек.' in reply[0]


async def test_removed_ai_command_is_not_in_help_or_dispatch():
    from twitch_bot.service import HELP
    assert '!ai' not in HELP
    assert await CommandService().execute('!ai question',actor_id='1')==[]


async def test_lock_prediction_command_only_locks(api, tmp_path):
    from twitch_bot.service import HELP
    with CommandStore(tmp_path/'lock.sqlite3') as store:
        service = CommandService(events=api, store=store)
        reply = await service.execute('!предз', actor_id='1', can_manage=True)
        assert reply == ['Ставки на прогноз закрыты. Победитель ещё не выбран.']
        api.lock_prediction.assert_awaited_once_with()
        api.winner.assert_not_awaited()
        api.cancel_prediction.assert_not_awaited()
        assert '!предз' in HELP
        assert any(row['name']=='предз' and row['kind']=='builtin' for row in store.list_commands())
        store.set_command_enabled('предз',False)
        assert await service.execute('!предз', actor_id='1', can_manage=True) == []
        assert api.lock_prediction.await_count == 1


async def test_lock_prediction_sends_only_locked_status():
    api = Helix(Config('client','token','streamer'),None,{'user_id':'42'})
    api.owner_access = AsyncMock(return_value=('42','owner-token'))
    api.current = AsyncMock(return_value={'id':'prediction','status':'ACTIVE'})
    api.request = AsyncMock(return_value={'data':[{'id':'prediction','status':'LOCKED'}]})
    await api.lock_prediction()
    api.owner_access.assert_awaited_once_with('channel:manage:predictions')
    api.current.assert_awaited_once_with('predictions','owner-token','42',{'ACTIVE'})
    api.request.assert_awaited_once_with('PATCH','/predictions',token='owner-token',
        body={'broadcaster_id':'42','id':'prediction','status':'LOCKED'})


async def test_lock_prediction_with_no_open_bets_never_mutates():
    api = Helix(Config('client','token','streamer'),None,{'user_id':'42'})
    api.owner_access = AsyncMock(return_value=('42','token'))
    api.current = AsyncMock(return_value=None)
    api.request = AsyncMock()
    with pytest.raises(UserError):
        await api.lock_prediction()
    api.request.assert_not_awaited()


@pytest.mark.parametrize('data',[[],[{'id':'prediction','status':'ACTIVE'}],[{'id':'other','status':'LOCKED'}]])
async def test_lock_prediction_unconfirmed_result_is_not_success(data):
    api = Helix(Config('client','token','streamer'),None,{'user_id':'42'})
    api.owner_access = AsyncMock(return_value=('42','token'))
    api.current = AsyncMock(return_value={'id':'prediction','status':'ACTIVE'})
    api.request = AsyncMock(return_value={'data':data})
    with pytest.raises(UserError,match='не подтвердил'):
        await api.lock_prediction()


async def test_lock_prediction_without_owner_access_does_not_mutate():
    api = Helix(Config('client','token','streamer'),None,{'user_id':'9'})
    api.channel_id = '42'
    api.request = AsyncMock()
    with pytest.raises(UserError):
        await api.lock_prediction()
    api.request.assert_not_awaited()
