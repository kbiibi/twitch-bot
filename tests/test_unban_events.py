import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from aiohttp.test_utils import TestClient, TestServer
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.service import CommandService
from twitch_bot.unban_events import UnbanEvents,ENDPOINT
from twitch_bot.web import create_app


def event():
    return {'metadata':{'message_type':'notification','message_id':'event-1','message_timestamp':'2026-11-12T10:00:00Z'},
            'payload':{'subscription':{'type':'channel.unban'},'event':{'broadcaster_user_id':'42',
              'user_id':'7','user_login':'viewer','moderator_user_id':'8','moderator_user_login':'moderator'}}}


def welcome(id='session-1'):
    return {'metadata':{'message_type':'session_welcome'},'payload':{'session':{'id':id,'keepalive_timeout_seconds':10}}}


def api():
    return SimpleNamespace(config=SimpleNamespace(channel='streamer', bot_token='bot-token'),
        channel_token='owner-token',bot_scopes=set(),bot_id='8',channel=AsyncMock(return_value='42'),
        owner_access=AsyncMock(return_value=('42','owner-token')),
        request=AsyncMock(return_value={'data':[{'status':'enabled','type':'channel.unban'}]}),
        session=SimpleNamespace(ws_connect=AsyncMock()))


def socket(messages):
    return SimpleNamespace(receive_json=AsyncMock(side_effect=messages),close=AsyncMock())


def test_unbans_record_actor_and_target_in_correct_channel_once(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        store.bind_audit_channel('streamer')
        monitor=UnbanEvents(api(),store);monitor.channel_id='42'
        monitor.record(event());monitor.record(event())
        foreign=deepcopy(event());foreign['metadata']['message_id']='foreign';foreign['payload']['event']['broadcaster_user_id']='99';monitor.record(foreign)
        rows=store.audit_entries()['entries']
        assert len(rows)==1
        assert rows[0]['action']=='Разбан зрителя' and rows[0]['target']=='viewer'
        assert rows[0]['actor_name']=='moderator' and rows[0]['actor_id']=='8'
        store.bind_audit_channel('other')
        assert store.audit_entries()['total']==0


async def test_missing_optional_permission_never_opens_socket(caplog):
    client=api();client.channel_token=''
    await UnbanEvents(client,None).run()
    client.session.ws_connect.assert_not_awaited();client.owner_access.assert_not_awaited()
    assert 'channel:moderate' in caplog.text


async def test_welcome_creates_one_confirmed_subscription():
    client=api();ws=socket([welcome()]);client.session.ws_connect.return_value=ws
    monitor=UnbanEvents(client,None);monitor.channel_id='42';monitor.token='owner-token'
    result,timeout=await monitor.connect(ENDPOINT,True)
    assert result is ws and timeout==20
    client.request.assert_awaited_once_with('POST','/eventsub/subscriptions',token='owner-token',body={
        'type':'channel.unban','version':'1','condition':{'broadcaster_user_id':'42'},
        'transport':{'method':'websocket','session_id':'session-1'}})


async def test_rejected_moderator_subscription_falls_back_and_logs_chat_unban_on_site(tmp_path):
    client = api()
    client.bot_scopes = {'moderator:read:' + name for name in (
        'blocked_terms', 'chat_settings', 'unban_requests', 'banned_users',
        'chat_messages', 'warnings', 'moderators', 'vips',
    )}
    rejected = socket([welcome()])
    owner = socket([welcome('owner-session'), event(), event(), asyncio.CancelledError()])
    client.session.ws_connect.side_effect = [rejected, owner]
    client.request.side_effect = [
        UserError('Twitch запретил действие'),
        {'data': [{'type': 'channel.unban', 'status': 'enabled'}]},
    ]
    with CommandStore(tmp_path/'db') as store:
        monitor = UnbanEvents(client, store)
        console = SimpleNamespace(unban_events=monitor)
        app = create_app(CommandService(store=store), 'streamer', 'secret', chat_console=console)
        async with TestClient(TestServer(app)) as panel:
            with pytest.raises(asyncio.CancelledError):
                await monitor.run()
            assert (await panel.post('/api/login', json={'password': 'secret'})).status == 200
            response = await panel.get('/api/audit', params={'source': 'twitch'})
            assert response.status == 200
            data = await response.json()
            assert data['total'] == 1
            row = data['entries'][0]
            assert (row['action'], row['actor_name'], row['target']) == ('Разбан зрителя', 'moderator', 'viewer')
    calls = [call.kwargs for call in client.request.await_args_list]
    assert [(call['token'], call['body']['type']) for call in calls] == [
        ('bot-token', 'channel.moderate'), ('owner-token', 'channel.unban'),
    ]
    assert calls[0]['body']['condition'] == {'broadcaster_user_id': '42', 'moderator_user_id': '8'}
    rejected.close.assert_awaited_once()
    owner.close.assert_awaited_once()


async def test_owner_scope_error_is_visible_in_status():
    client = api()
    client.owner_access.side_effect = UserError('Недостаточно прав', hint='Требуется channel:moderate')
    monitor = UnbanEvents(client, None)
    assert await monitor.subscribe([False]) is None
    assert 'Требуется channel:moderate' in monitor.status_message
    client.session.ws_connect.assert_not_awaited()


async def test_reconnect_transfers_session_before_closing_old_and_deduplicates(tmp_path):
    client=api()
    reconnect={'metadata':{'message_type':'session_reconnect'},'payload':{'session':{'reconnect_url':ENDPOINT+'?session=transfer'}}}
    queued=deepcopy(event());queued['metadata']['message_id']='event-queued';queued['payload']['event']['user_login']='second_viewer'
    first=socket([welcome(),event(),reconnect,queued]);second=socket([welcome('session-2'),event(),asyncio.CancelledError()])
    async def open_ws(url,**kwargs):
        if url==ENDPOINT:return first
        first.close.assert_not_awaited()
        return second
    client.session.ws_connect.side_effect=open_ws
    with CommandStore(tmp_path/'db') as store:
        monitor=UnbanEvents(client,store)
        with pytest.raises(asyncio.CancelledError):await monitor.run()
        client.request.assert_awaited_once()
        first.close.assert_awaited_once();second.close.assert_awaited_once()
        assert store.audit_entries()['total']==2
        assert not monitor.connected


@pytest.mark.parametrize('url',['wss://evil.test/ws','http://eventsub.wss.twitch.tv/ws','wss://user:secret@eventsub.wss.twitch.tv/ws'])
async def test_untrusted_reconnect_address_is_not_opened(url):
    client=api()
    with pytest.raises(UserError):await UnbanEvents(client,None).connect(url,False)
    client.session.ws_connect.assert_not_awaited()


async def test_unconfirmed_subscription_closes_socket():
    client=api();ws=socket([welcome()]);client.session.ws_connect.return_value=ws;client.request.return_value={'data':[]}
    monitor=UnbanEvents(client,None)
    with pytest.raises(UserError,match='не подтвердил'):await monitor.connect(ENDPOINT,True)
    ws.close.assert_awaited_once()


async def test_revocation_stops_only_optional_listener():
    client=api();ws=socket([welcome(),{'metadata':{'message_type':'revocation'}}]);client.session.ws_connect.return_value=ws
    monitor=UnbanEvents(client,None)
    await monitor.run()
    assert not monitor.connected
    assert 'отозвана' in monitor.status_message
    ws.close.assert_awaited_once()


@pytest.mark.parametrize('command,action',[('/unban viewer','Разбан зрителя'),('/untimeout viewer','Снятие таймаута')])
async def test_confirmed_console_release_is_logged_without_eventsub(tmp_path,command,action):
    from twitch_bot.chat_console import ChatConsole
    from twitch_bot.config import Config
    client=api();client.execute_slash=AsyncMock(return_value='Готово');client.bot_id='8';client.channel_id='42'
    with CommandStore(tmp_path/'db') as store:
        console=ChatConsole(Config('client','token','streamer'),client,{'login':'bot'},store=store)
        await console.send(command,'bot')
        rows=store.audit_entries()['entries']
        assert len(rows)==1 and rows[0]['action']==action and rows[0]['target']=='viewer'
        assert rows[0]['actor_name']=='bot'


async def test_console_does_not_duplicate_live_subscription_or_log_failed_release(tmp_path):
    from twitch_bot.chat_console import ChatConsole
    from twitch_bot.config import Config
    client=api();client.execute_slash=AsyncMock(return_value='Готово')
    with CommandStore(tmp_path/'db') as store:
        console=ChatConsole(Config('client','token','streamer'),client,{'login':'bot'},store=store,unban_events=SimpleNamespace(connected=True))
        await console.send('/unban viewer','bot')
        assert store.audit_entries()['total']==0
        console.unban_events.connected=False;console.next_send=0;client.execute_slash.side_effect=UserError('Нет прав')
        with pytest.raises(UserError):await console.send('/unban viewer','bot')
        assert store.audit_entries()['total']==0


@pytest.mark.parametrize(('action', 'label'), [
    ('unban', 'Разбан зрителя'),
    ('untimeout', 'Снятие таймаута'),
    ('shared_chat_unban', 'Разбан зрителя'),
    ('shared_chat_untimeout', 'Снятие таймаута'),
])
def test_moderator_event_records_chat_unban_and_untimeout(tmp_path, action, label):
    with CommandStore(tmp_path/'db') as store:
        monitor=UnbanEvents(api(),store);monitor.channel_id='42'
        message=event()
        payload=message['payload'];payload['subscription']['type']='channel.moderate'
        target={key:payload['event'].pop(key) for key in ('user_id','user_login')}
        payload['event'].update(action=action,**{action:target})
        if action.startswith('shared_chat_'):
            payload['event']['source_broadcaster_user_id'] = '99'
        monitor.record(message)
        rows=store.audit_entries()['entries']
        assert [(row['action'], row['target'], row['actor_name']) for row in rows] == [(label, 'viewer', 'moderator')]
