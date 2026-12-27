"""Prediction controls target the exact deck launch; no real Twitch mutations."""
import asyncio
import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import InputError, UserError
from twitch_bot.helix import Helix
from twitch_bot.service import CommandService
from twitch_bot.web import create_app


def row(identifier='prediction-1', status='ACTIVE', title='Победим?'):
    return {'id':identifier, 'status':status, 'title':title,
            'outcomes':[{'id':'yes', 'title':'Да'}, {'id':'no', 'title':'Нет'}],
            'winning_outcome_id':'yes' if status == 'RESOLVED' else None}


class FakePredictions:
    def __init__(self):
        self.rows={}
        self.create=AsyncMock(side_effect=self._create)
        self.get_prediction=AsyncMock(side_effect=lambda identifier:copy.deepcopy(self.rows[identifier]))
        self.manage_prediction=AsyncMock(side_effect=self._manage)

    async def _create(self, kind, title, outcomes, *, duration):
        await asyncio.sleep(0)
        identifier='prediction-'+str(len(self.rows)+1)
        created=row(identifier,title=title)
        created['outcomes']=[{'id':str(i),'title':value} for i,value in enumerate(outcomes)]
        self.rows[identifier]=created
        return {'data':[copy.deepcopy(created)]}

    async def _manage(self, identifier, action, outcome_id):
        current=self.rows[identifier]
        current['status']={'lock':'LOCKED','resolve':'RESOLVED','cancel':'CANCELED'}[action]
        if action=='resolve':current['winning_outcome_id']=outcome_id
        return copy.deepcopy(current)


def configured(store,api):
    service=CommandService(store=store,events=api)
    service.channel_name='streamer'
    store.bind_audit_channel('streamer')
    store.add_prediction('first','Победим?',['Да','Нет'],'mod')
    store.add_prediction('second','Другой прогноз',['Да','Нет'],'mod')
    return service


async def test_saved_alias_and_nested_command_bind_to_launching_tile(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api)
        store.set_options('first',{'aliases':['alias']})
        await service.execute_from_deck('!alias')
        assert service.deck_predictions.read()['command']=='first'
        store.add('wrapper','!пред Вопрос | Да | Нет','mod',options={'response_type':'command'})
        await service.execute_from_deck('!wrapper')
        tracked=service.deck_predictions.read()
        assert tracked['id']=='prediction-2' and tracked['command']=='wrapper'
        assert service.deck_predictions.origin.get() is None
        assert (await service.deck_predictions.refresh())['verified']


async def test_binding_survives_restart_and_is_scoped_to_channel(tmp_path):
    path=tmp_path/'db';api=FakePredictions()
    with CommandStore(path) as store:
        service=configured(store,api)
        await service.execute_from_deck('!first')
    with CommandStore(path) as store:
        service=CommandService(store=store,events=api);service.channel_name='streamer'
        tracked=await service.deck_predictions.refresh()
        assert tracked['id']=='prediction-1' and tracked['command']=='first'
        service.channel_name='other'
        assert await service.deck_predictions.refresh() is None


async def test_concurrent_launches_do_not_mix_card_and_prediction_ids(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api)
        await asyncio.gather(service.execute_from_deck('!first'),service.execute_from_deck('!second'))
        tracked=service.deck_predictions.read()
        assert tracked['title']==api.rows[tracked['id']]['title']
        assert tracked['title']=={'first':'Победим?','second':'Другой прогноз'}[tracked['command']]
        assert service.deck_predictions.origin.get() is None


@pytest.mark.parametrize('result',[None,{}, {'data':[]}, {'data':[{'id':'bad'}]}])
async def test_unconfirmed_creation_has_no_actionable_binding(tmp_path,result):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();api.create.return_value=result;api.create.side_effect=None
        service=configured(store,api)
        with pytest.raises(UserError):await service.execute_from_deck('!first')
        assert service.deck_predictions.read() is None
        assert service.deck_predictions.origin.get() is None


async def test_chat_launch_invalidates_previous_deck_binding(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api)
        await service.execute_from_deck('!first')
        await service.execute('!second',actor_id='mod',can_manage=True)
        assert service.deck_predictions.read() is None
        with pytest.raises(InputError):await service.deck_predictions.act('prediction-1','cancel')
        api.manage_prediction.assert_not_awaited()


async def test_stale_card_cannot_stop_new_launch_and_paused_bot_can_stop_its_prediction(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api)
        await service.execute_from_deck('!first');await service.execute_from_deck('!second')
        with pytest.raises(InputError):await service.deck_predictions.act('prediction-1','lock')
        api.manage_prediction.assert_not_awaited()
        service.enabled=False;store.set_command_enabled('second',False)
        result=await service.deck_predictions.act('prediction-2','lock')
        assert result['status']=='LOCKED'
        api.manage_prediction.assert_awaited_once_with('prediction-2','lock',None)
        assert store.audit_entries()['entries'][0]['action']=='Закрытие приёма ставок прогноза'


async def test_external_completion_updates_status_and_transient_errors_disable_controls(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api);await service.execute_from_deck('!first')
        api.get_prediction.side_effect=UserError('Нет ответа')
        assert not (await service.deck_predictions.refresh())['verified']
        api.get_prediction.side_effect=lambda identifier:copy.deepcopy(api.rows[identifier])
        api.rows['prediction-1'].update(status='RESOLVED',winning_outcome_id='0')
        assert (await service.deck_predictions.refresh())['status']=='RESOLVED'
        api.manage_prediction.assert_not_awaited()


@pytest.mark.parametrize('response',[row('other','LOCKED'),row('prediction-1','ACTIVE')])
async def test_unconfirmed_action_is_not_audited_as_success(tmp_path,response):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api);await service.execute_from_deck('!first')
        api.manage_prediction.side_effect=None;api.manage_prediction.return_value=response
        with pytest.raises(UserError):await service.deck_predictions.act('prediction-1','lock')
        assert service.deck_predictions.read()['status']=='ACTIVE'
        assert store.audit_entries()['entries'][0]['status']=='failed'


@pytest.mark.parametrize('action,state,patches',[
    ('lock','ACTIVE',['LOCKED']),('lock','LOCKED',[]),
    ('cancel','ACTIVE',['CANCELED']),('cancel','LOCKED',['CANCELED']),
    ('resolve','ACTIVE',['LOCKED','RESOLVED']),('resolve','LOCKED',['RESOLVED']),
])
async def test_helix_uses_exact_id_and_confirms_transitions(action,state,patches):
    api=Helix(Config('client','token','streamer'),None,{'user_id':'owner'})
    api.owner_access=AsyncMock(return_value=('owner','token'))
    api.current=AsyncMock(side_effect=AssertionError('Must not select latest prediction'))
    async def request(method,path,**kwargs):
        if method=='GET':return {'data':[row(status=state)]}
        result=row(status=kwargs['body']['status']);return {'data':[result]}
    api.request=AsyncMock(side_effect=request)
    await api.manage_prediction('prediction-1',action,'yes' if action=='resolve' else None)
    assert api.request.await_args_list[0].kwargs['params']=={'broadcaster_id':'owner','id':'prediction-1'}
    updates=[call.kwargs['body'] for call in api.request.await_args_list if call.args[0]=='PATCH']
    assert [body['status'] for body in updates]==patches
    assert all(body['id']=='prediction-1' for body in updates)
    if action=='resolve':assert updates[-1]['winning_outcome_id']=='yes'


@pytest.mark.parametrize('case',['ended','wrong-id','unknown-outcome','no-access','unconfirmed-lock'])
async def test_helix_never_retargets_or_resolves_after_unconfirmed_lock(case):
    api=Helix(Config('client','token','streamer'),None,{'user_id':'owner'})
    api.owner_access=AsyncMock(return_value=('owner','token'))
    if case=='no-access':api.owner_access.side_effect=UserError('Нет прав')
    async def request(method,path,**kwargs):
        if method=='GET':return {'data':[row('other' if case=='wrong-id' else 'prediction-1','CANCELED' if case=='ended' else 'ACTIVE')]}
        return {'data':[]}
    api.request=AsyncMock(side_effect=request)
    with pytest.raises(UserError):await api.manage_prediction('prediction-1','resolve','missing' if case=='unknown-outcome' else 'yes')
    updates=[call for call in api.request.await_args_list if call.args[0]=='PATCH']
    assert len(updates)==(1 if case=='unconfirmed-lock' else 0)
    assert not any(call.kwargs['body']['status']=='RESOLVED' for call in updates)


@pytest.fixture
async def panel(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api)
        console=SimpleNamespace(send=AsyncMock(side_effect=UserError('Chat offline')))
        async with TestClient(TestServer(create_app(service,'streamer','secret',connected=lambda:True,chat_console=console))) as client:
            yield client,service,api


async def test_http_auth_launch_delivery_failure_and_exact_actions(panel):
    client,service,api=panel
    assert (await client.post('/api/deck/prediction',json={'id':'prediction-1','action':'cancel'})).status==401
    await client.post('/api/login',json={'password':'secret'})
    response=await client.post('/api/execute',json={'command':'!first','send_reply':True,'from_deck':True})
    result=await response.json()
    assert result['executed'] and result['delivery_error']
    api.create.assert_awaited_once()
    data=await (await client.get('/api/state')).json()
    assert data['deck_prediction']['id']=='prediction-1' and data['deck_prediction']['verified']
    assert (await client.post('/api/deck/prediction',json={'id':'other','action':'cancel'})).status==400
    assert (await client.post('/api/deck/prediction',headers={'Origin':'https://evil.example'},json={'id':'prediction-1','action':'cancel'})).status==403
    response=await client.post('/api/deck/prediction',json={'id':'prediction-1','action':'lock'})
    assert (await response.json())['prediction']['status']=='LOCKED'
    response=await client.post('/api/deck/prediction',json={'id':'prediction-1','action':'resolve','outcome_id':'0'})
    assert (await response.json())['prediction']['status']=='RESOLVED'


async def test_http_plain_execute_does_not_claim_deck_origin(panel):
    client,service,api=panel;await client.post('/api/login',json={'password':'secret'})
    assert (await client.post('/api/execute',json={'command':'!first'})).status==200
    assert service.deck_predictions.read() is None
    assert (await client.post('/api/execute',json={'command':'!first','from_deck':'yes'})).status==400
    assert (await client.post('/api/execute',json={'command':' ','from_deck':True})).status==400


@pytest.mark.parametrize('rows',[[],[row('other')],[row(status='RESOLVED')],[row(status='CANCELED')]])
async def test_no_patch_for_missing_different_or_ended_prediction(rows):
    api=Helix(Config('client','token','streamer'),None,{'user_id':'owner'})
    api.owner_access=AsyncMock(return_value=('owner','token'))
    api.request=AsyncMock(return_value={'data':rows})
    with pytest.raises(InputError):await api.manage_prediction('prediction-1','cancel')
    assert all(call.args[0]=='GET' for call in api.request.await_args_list)


async def test_no_patch_without_owner_permission_or_for_other_outcome():
    api=Helix(Config('client','token','streamer'),None,{'user_id':'owner'})
    api.owner_access=AsyncMock(side_effect=UserError('Нет разрешения'))
    api.request=AsyncMock()
    with pytest.raises(UserError):await api.manage_prediction('prediction-1','lock')
    api.request.assert_not_awaited()
    api.owner_access=AsyncMock(return_value=('owner','token'))
    api.request.return_value={'data':[row()]}
    with pytest.raises(InputError):await api.manage_prediction('prediction-1','resolve','foreign')
    api.request.assert_awaited_once()


async def test_unconfirmed_lock_prevents_resolution():
    api=Helix(Config('client','token','streamer'),None,{'user_id':'owner'})
    api.owner_access=AsyncMock(return_value=('owner','token'))
    api.request=AsyncMock(side_effect=[{'data':[row()]},{'data':[row('other','LOCKED')]}])
    with pytest.raises(UserError):await api.manage_prediction('prediction-1','resolve','yes')
    assert [call.args[0] for call in api.request.await_args_list]==['GET','PATCH']
    assert api.request.await_args_list[1].kwargs['body']['status']=='LOCKED'


async def test_final_status_and_unknown_choice_never_reach_mutation(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api);await service.execute_from_deck('!first')
        with pytest.raises(InputError):await service.deck_predictions.act('prediction-1','resolve','foreign')
        api.manage_prediction.assert_not_awaited()
        await service.deck_predictions.act('prediction-1','cancel')
        with pytest.raises(InputError):await service.deck_predictions.act('prediction-1','cancel')
        assert api.manage_prediction.await_count==1


@pytest.mark.parametrize('payload',[
    {'id':[],'action':'lock'}, {'id':'prediction-1','action':{}},
    {'id':'prediction-1','action':'unknown'}, {'id':'prediction-1','action':'resolve','outcome_id':[]},
])
async def test_new_endpoint_requires_auth_and_valid_payload(tmp_path,payload):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api)
        async with TestClient(TestServer(create_app(service,'streamer','secret'))) as client:
            assert (await client.post('/api/deck/prediction',json=payload)).status==401
            await client.post('/api/login',json={'password':'secret'})
            assert (await client.post('/api/deck/prediction',json=payload)).status==400
            api.manage_prediction.assert_not_awaited()
