"""Games accept plain guesses without exposing template actions to viewers."""
import asyncio
from unittest.mock import AsyncMock
from types import SimpleNamespace
import pytest
from twitch_bot.custom_commands import CommandStore
from twitch_bot.service import CommandService


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda a,b:42)
    with CommandStore(tmp_path/'games.sqlite') as store:
        service=CommandService(store=store)
        yield service,store


async def test_default_moderator_game_accepts_numeric_messages_and_saves_winner(game):
    service,store=game
    store.add('guess','$(numbergame 1 100)','mod')
    assert await service.execute('!guess',actor_id='viewer')==[]
    assert 'больше' in (await service.execute('40',actor_id='one',actor_name='alice'))[0]
    reply=await service.execute('42',actor_id='two',actor_name='bob')
    assert 'Победитель — bob!' in reply[0]
    assert store.game_state('guess')['winner_id']=='two'
    assert store.game_state('guess')['attempts']==2
    assert await service.execute('42',actor_id='three')==[]
    assert 'Победитель — bob!' in (await service.execute('!guess',actor_id='mod',can_manage=True))[0]
    assert store.game_state('guess')['secret']==42
    path=store.connection.execute('PRAGMA database_list').fetchone()[2]
    with CommandStore(path) as reopened:
        assert await CommandService(store=reopened).execute('42',actor_id='viewer')==[]
        row=next(row for row in reopened.list_commands() if row['name']=='guess')
        assert row['game_status']=={'active':False,'winner':'bob','attempts':2,'lower':1,'upper':100}
        assert 'secret' not in str(row)


async def test_plain_guesses_never_evaluate_surrounding_templates_or_moderation(game):
    service,store=game
    store.add('guess','$(count) $(math 1/0) $(numbergame 1 100)','mod')
    assert 'больше' in (await service.execute('40',actor_id='viewer'))[0]
    assert store.counter('guess')==0
    service.events=SimpleNamespace(execute_slash=AsyncMock())
    store.add('danger','/ban viewer $(numbergame 1 100)','mod',options={'response_type':'moderation'})
    store.set_command_enabled('guess',False)
    assert await service.execute('42',actor_id='viewer')==[]
    assert store.game_state('danger')['attempts']==0
    service.events.execute_slash.assert_not_awaited()


async def test_pause_disabled_out_of_range_and_non_numeric_messages_do_not_play(game):
    service,store=game
    store.add('guess','$(numbergame 1 100)','mod')
    for content in ('no','42 extra','!unknown 42','101','-1','$(numbergame 1 100)'):
        assert await service.execute(content,actor_id='viewer')==[]
    service.enabled=False
    assert await service.execute('42',actor_id='viewer')==[]
    service.enabled=True
    store.set_command_enabled('guess',False)
    assert await service.execute('42',actor_id='viewer')==[]
    assert store.game_state('guess')['attempts']==0
    store.set_command_enabled('guess',True)
    store.edit_command('guess','ordinary reply')
    assert store.game_state('guess') is None
    assert await service.execute('42',actor_id='viewer')==[]


async def test_guesses_honor_cooldowns_and_have_only_one_winner(game):
    service,store=game
    clock=[100.0];service.clock=lambda:clock[0]
    store.add('guess','$(numbergame 1 100)','mod',options={'global_cooldown':3})
    assert await service.execute('40',actor_id='one')
    assert await service.execute('42',actor_id='two')==[]
    clock[0]+=4
    replies=await asyncio.gather(*(service.execute('42',actor_id=str(i)) for i in range(5)))
    assert sum(bool(reply) for reply in replies)==1
    assert store.game_state('guess')['attempts']==2
