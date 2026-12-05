"""Configured commands use actual runtime roles and never evaluate chat as code."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from twitch_bot.bot import StreamBot, send_replies
from twitch_bot.command_templates import calculate, matches_message
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import InputError, UserError
from twitch_bot.service import CommandService


@pytest.fixture
def configured(tmp_path):
    with CommandStore(tmp_path/'commands.sqlite') as store:
        api=SimpleNamespace(config=SimpleNamespace(channel='streamer'),channel=AsyncMock(return_value='42'),
                            request=AsyncMock(return_value={'data':[{'title':'Minecraft вечером','game_name':'Minecraft'}]}),
                            execute_slash=AsyncMock(return_value='/timeout — выполнено'),set_title=AsyncMock(return_value='Новое'))
        service=CommandService(store=store,events=api)
        yield service,store,api


def add(configured, name, text, **options):
    service,store,_=configured
    store.add(name,text,'web')
    store.set_options(name,{'user_level':'everyone',**options})
    return service


async def test_nested_variables_arguments_and_literal_chat_data(configured):
    service=add(configured,'calc','$(user)@$(channel): $(math $(1) * (2 + 3)); $(2=нет); $(3:); $(provider); $(msgid)')
    assert await service.execute('!calc 4 yes a b',actor_id='12',actor_name='viewer',message_id='message')==[
        'viewer@streamer: 20; yes; a b; Twitch; message']
    service.store.edit_command('calc','$(1:)')
    assert await service.execute('!calc $(count) $(math 1/0)',actor_id='12')==['$(count) $(math 1/0)']
    assert service.store.counter('calc')==0


async def test_if_is_lazy_and_random_math_are_composable(configured,monkeypatch):
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda lower,upper:7)
    service=add(configured,'chance','$(if "$(1)" == "да" "$(math $(random.number 1 10) * 2)" "$(math 1/0)")')
    assert await service.execute('!chance да',actor_id='1')==['14']
    with pytest.raises(InputError):await service.execute('!chance нет',actor_id='1')


@pytest.mark.parametrize('expression',["__import__('os').system('id')",'2**1000000','(1).__class__','[1][0]','1/0','1e999','True','9**9**9'])
def test_math_rejects_code_and_unbounded_work(expression):
    with pytest.raises(InputError):calculate(expression)


async def test_counter_persistence_and_failure_does_not_commit(configured):
    service,store,_=configured
    add(configured,'hits','$(count)/$(count)')
    assert await service.execute('!hits',actor_id='1')==['1/1']
    assert await service.execute('!hits',actor_id='1')==['2/2']
    store.edit_command('hits','$(count) $(math 1/0)')
    with pytest.raises(InputError):await service.execute('!hits',actor_id='1')
    assert store.counter('hits')==2
    with CommandStore(store.connection.execute('PRAGMA database_list').fetchone()[2]) as reopened:
        assert reopened.counter('hits')==2
    store.edit_command('hits','$(getcount hits)')
    assert await service.execute('!hits',actor_id='1')==['2']


@pytest.mark.parametrize('required,roles,manage,name,allowed',[
    ('everyone',(),False,'viewer',True),('subscriber',(),False,'viewer',False),
    ('subscriber',('subscriber',),False,'sub',True),('subscriber',('vip',),False,'vip',True),
    ('vip',('subscriber',),False,'sub',False),('vip',('vip',),False,'vip',True),
    ('moderator',('vip',),False,'vip',False),('moderator',(),True,'mod',True),
    ('broadcaster',(),True,'mod',False),('broadcaster',(),True,'streamer',True),
    ('broadcaster',('broadcaster',),False,'viewer',False),
])
async def test_roles_are_checked_before_rendering(configured,required,roles,manage,name,allowed):
    service=add(configured,'roles','$(count)',user_level=required)
    assert await service.execute('!roles',actor_id='1',actor_name=name,roles=roles,can_manage=manage)==(['1'] if allowed else [])
    assert service.store.counter('roles')==int(allowed)


async def test_real_chat_badges_reach_command_permissions(configured):
    from twitchio import Message
    service=add(configured,'club','Привет, $(user)!',user_level='vip')
    bot=SimpleNamespace(config=SimpleNamespace(channel='streamer'),service=service)
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    author=SimpleNamespace(id='1',name='visitor',is_mod=False,badges={})
    message=Message(content='!club',author=author,channel=channel,tags={})
    await StreamBot.event_message(bot,message)
    channel.send.assert_not_awaited()
    author.badges={'vip':'1'}
    await StreamBot.event_message(bot,message)
    channel.send.assert_awaited_once_with('Привет, visitor!')


async def test_aliases_share_global_and_user_cooldowns(configured):
    service,store,_=configured
    clock=[100.0];service.clock=lambda:clock[0]
    add(configured,'hello','Привет',aliases=['!hi'],global_cooldown=5,user_cooldown=15)
    assert await service.execute('!HI',actor_id='1')==['Привет']
    assert await service.execute('!hello',actor_id='2')==[]
    clock[0]+=6
    assert await service.execute('!hi',actor_id='1')==[]
    assert await service.execute('!hello',actor_id='2')==['Привет']
    clock[0]+=10
    assert await service.execute('!hi',actor_id='1')==['Привет']
    store.set_command_enabled('hello',False)
    clock[0]+=100
    assert await service.execute('!hi',actor_id='3')==[]


async def test_alias_collisions_and_deleted_command_settings(configured):
    service,store,_=configured
    add(configured,'hello','text',aliases=['hi'])
    with pytest.raises(InputError):store.add('hi','collision','web')
    store.add('other','other','web')
    with pytest.raises(InputError):store.set_options('other',{'aliases':['HI']})
    with pytest.raises(InputError):store.set_options('other',{'aliases':['cs']})
    with pytest.raises(InputError):store.set_options('other',{'aliases':['hello']})
    await service.execute('!командел !hello',actor_id='1',can_manage=True)
    store.add('hello','new command','web')
    assert store.options('hello')['user_level']=='moderator'
    assert store.resolve_alias('hi')=='hi'
    assert await service.execute('!hello',actor_id='viewer')==[]


async def test_stream_and_title_conditions(configured):
    service,store,api=configured
    add(configured,'online','$(game) / $(title)',stream_status='online',title_keywords='Minecraft | GTA')
    async def request(method,path,**kwargs):
        return {'data':[{'id':'live'}]} if path=='/streams' else {'data':[{'title':'Minecraft вечером','game_name':'Minecraft'}]}
    api.request.side_effect=request
    assert await service.execute('!online',actor_id='1')==['Minecraft / Minecraft вечером']
    api.request.side_effect=None;api.request.return_value={'data':[]}
    assert await service.execute('!online',actor_id='1')==[]
    store.set_options('online',{'user_level':'everyone','stream_status':'offline'})
    store.edit_command('online','Стрим выключен')
    assert await service.execute('!online',actor_id='1')==['Стрим выключен']


async def test_delegation_preserves_caller_permissions_and_aliases(configured):
    service,store,api=configured
    add(configured,'rename','!t $(1:)',response_type='command')
    assert await service.execute('!rename Новое',actor_id='v',actor_name='viewer')==[]
    api.set_title.assert_not_awaited()
    assert await service.execute('!rename Новое',actor_id='m',actor_name='mod',can_manage=True)==['Название стрима изменено: Новое']
    api.set_title.assert_awaited_once_with('Новое')
    store.set_options('rename',{'user_level':'everyone','response_type':'command','success_response':'$(user): {result}'})
    assert (await service.execute('!rename Новое',actor_id='m',actor_name='mod',can_manage=True))[0].startswith('mod: ')
    store.set_options('t',{'user_level':'broadcaster'})
    assert await service.execute('!rename Новое',actor_id='m',actor_name='mod',can_manage=True)==[]


async def test_circular_delegation_terminates_without_deadlock(configured):
    service=add(configured,'a','!b',response_type='command')
    add(configured,'b','!a',response_type='command')
    with pytest.raises(InputError):await asyncio.wait_for(service.execute('!a',actor_id='1'),timeout=1)
    for index in range(7):add(configured,'chain'+str(index),'!chain'+str(index+1),response_type='command')
    with pytest.raises(InputError):await service.execute('!chain0',actor_id='1')


async def test_moderation_is_explicit_confirmed_and_audited(configured):
    service,store,api=configured
    add(configured,'mute','/timeout $(1) 600 $(2:)',response_type='moderation',user_level='moderator',success_response='Таймаут для $(1).')
    assert await service.execute('!mute target причина',actor_id='viewer')==[]
    api.execute_slash.assert_not_awaited()
    assert await service.execute('!mute target причина',actor_id='mod',can_manage=True)==['Таймаут для target.']
    api.execute_slash.assert_awaited_once_with('/timeout target 600 причина','bot')
    assert store.audit_entries()['entries'][0]['status']=='success'
    api.execute_slash.side_effect=UserError('Twitch отказал')
    with pytest.raises(UserError):await service.execute('!mute target причина',actor_id='mod',can_manage=True)
    assert store.audit_entries()['entries'][0]['status']=='failed'
    with pytest.raises(InputError):store.set_options('mute',{'user_level':'everyone','response_type':'moderation'})
    with pytest.raises(InputError):store.set_options('mute',{'response_type':'moderation','keywords':['плохо']})


async def test_command_can_acknowledge_silent_confirmed_action(configured):
    service=add(configured,'release','/unban $(1)',user_level='moderator',response_type='moderation')
    add(configured,'free','!release $(1)',user_level='moderator',response_type='command',success_response='$(1) разбанен.')
    assert await service.execute('!free viewer',actor_id='mod',can_manage=True)==['viewer разбанен.']


async def test_plain_slash_text_cannot_become_moderation(configured):
    service=add(configured,'text','/ban $(1)')
    channel=SimpleNamespace(send=AsyncMock())
    await send_replies(channel,await service.execute('!text target',actor_id='viewer'))
    channel.send.assert_awaited_once_with('Сообщение: /ban target')
    service.store.set_options('text',{'user_level':'everyone','response_type':'action'})
    await send_replies(channel,await service.execute('!text target',actor_id='viewer'))
    assert channel.send.await_args.args==('/me /ban target',)
    service.events.execute_slash.assert_not_awaited()


async def test_number_game_persists_winner_without_reset(configured,monkeypatch):
    service,store,_=configured
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda lower,upper:42)
    add(configured,'guess','$(user), $(numbergame 1 100)')
    assert 'от 1 до 100' in (await service.execute('!guess',actor_id='1'))[0]
    assert 'больше' in (await service.execute('!guess 40',actor_id='1'))[0]
    assert 'меньше' in (await service.execute('!guess 44',actor_id='2'))[0]
    assert store.game_state('guess')['attempts']==2
    with CommandStore(store.connection.execute('PRAGMA database_list').fetchone()[2]) as reopened:
        other=CommandService(store=reopened)
        assert 'Попыток: 3' in (await other.execute('!guess 42',actor_id='3'))[0]
        assert reopened.game_state('guess')['attempts']==3
        assert reopened.game_state('guess')['finished']
        assert reopened.game_state('guess')['winner']=='3'
    store.edit_command('guess','$(numbergame 1 100) $(math 1/0)')
    with pytest.raises(InputError):await service.execute('!guess 40',actor_id='1')
    assert store.game_state('guess')['attempts']==3


async def test_keywords_and_regex_obey_role_pause_and_cooldown(configured):
    service,store,_=configured
    add(configured,'greet','Привет, $(user)!',keywords=['добрый вечер'],regex=r'^привет[!?]*$',user_level='vip',global_cooldown=10)
    assert await service.execute('ПРИВЕТ!',actor_id='v')==[]
    assert await service.execute('ПРИВЕТ!',actor_id='v',roles=('vip',))==['Привет, v!']
    assert await service.execute('добрый вечер всем',actor_id='m',can_manage=True)==[]
    store.set_command_enabled('greet',False)
    assert await service.execute('добрый вечер',actor_id='m',can_manage=True)==[]
    assert not matches_message({'keywords':[],'regex':'(a+)+$'},'a'*2000+'!')


async def test_concurrent_invocations_cannot_bypass_cooldown_or_duplicate_count(configured):
    service,store,api=configured
    now=[100.0];service.clock=lambda:now[0]
    add(configured,'hits','$(count): $(title)')
    async def channel_info(*args,**kwargs):
        await asyncio.sleep(0)
        return {'data':[{'title':'Live'}]}
    api.request.side_effect=channel_info
    replies=await asyncio.gather(*(service.execute('!hits',actor_id=str(i)) for i in range(5)))
    assert [r[0] for r in replies]==[f'{i}: Live' for i in range(1,6)]
    store.set_options('hits',{'user_level':'everyone','global_cooldown':10})
    now[0]+=11
    replies=await asyncio.gather(*(service.execute('!hits',actor_id=str(i)) for i in range(5)))
    assert sum(bool(r) for r in replies)==1


async def test_parentheses_in_conditions_escaping_and_staged_counter_reads(configured):
    service=add(configured,'syntax','$(if "(" == "(" "ok" "no") / $$(count) / $(count) / $(getcount)')
    assert await service.execute('!syntax',actor_id='1')==['ok / $(count) / 1 / 1']
    for invalid in ('$(unknown)','$(math 2 + 3','$(if yes no)'):
        with pytest.raises(InputError):service.store.edit_command('syntax',invalid)
    assert service.store.counter('syntax')==1


async def test_subscriber_tags_and_founder_metadata(configured):
    from twitchio import Message
    service=add(configured,'subclub','Привет, $(user)!',user_level='subscriber')
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    bot=SimpleNamespace(config=SimpleNamespace(channel='streamer'),service=service)
    author=SimpleNamespace(id='1',name='founder',badges={'founder':'1'},is_subscriber=True)
    message=Message(content='!subclub',author=author,channel=channel,tags={})
    await StreamBot.event_message(bot,message)
    assert channel.send.await_count==1
    author.is_subscriber=False;author.badges={};message._tags={'subscriber':'1'}
    await StreamBot.event_message(bot,message)
    assert channel.send.await_count==2
    message._tags={}
    await StreamBot.event_message(bot,message)
    assert channel.send.await_count==2


async def test_cooldown_edits_take_effect_immediately(configured):
    service,store,_=configured
    clock=[100.0];service.clock=lambda:clock[0]
    add(configured,'hello','Привет',global_cooldown=60,user_cooldown=60)
    assert await service.execute('!hello',actor_id='1')==['Привет']
    clock[0]+=10
    assert await service.execute('!hello',actor_id='1')==[]
    store.set_options('hello',{'user_level':'everyone','global_cooldown':5,'user_cooldown':5})
    assert await service.execute('!hello',actor_id='1')==['Привет']
    store.set_options('hello',{'user_level':'everyone'})
    assert await service.execute('!hello',actor_id='1')==['Привет']


async def test_empty_conditional_response_is_silent(configured):
    service=add(configured,'quiet','$(if "$(1)" == "да" "Принято" "")')
    channel=SimpleNamespace(send=AsyncMock())
    await send_replies(channel,await service.execute('!quiet нет',actor_id='viewer'))
    channel.send.assert_not_awaited()
    await send_replies(channel,['','   '])
    channel.send.assert_not_awaited()
