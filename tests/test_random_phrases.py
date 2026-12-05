"""Source-only phrase lists preserve quoted punctuation and never evaluate choices."""
import pytest
from twitch_bot.command_templates import random_phrases, validate_template
from twitch_bot.custom_commands import CommandStore
from twitch_bot.service import CommandService


@pytest.mark.parametrize('source,expected',[
    ('$(random) -- "Рарити, ЭпплДжек", "Твайлайт"',['Рарити, ЭпплДжек','Твайлайт']),
    ('''$(random) -- 'Пинки Пай', "Fluttershy's friend"''',['Пинки Пай',"Fluttershy's friend"]),
    (r'$(random) -- "Она сказала: \"Привет!\"", "C:\\pony"',['Она сказала: "Привет!"',r'C:\pony']),
    ('$(random) -- "A | B", "-- вариант (с пояснением)"',['A | B','-- вариант (с пояснением)']),
])
def test_quoted_choices(source,expected):
    base,choices=random_phrases(source)
    assert base=='$(random)' and choices==expected
    validate_template(source)


async def test_choices_are_literal_and_do_not_create_games_or_counters(tmp_path,monkeypatch):
    monkeypatch.setattr('twitch_bot.command_templates.random.choice',lambda values:values[0])
    with CommandStore(tmp_path/'commands.sqlite') as store:
        service=CommandService(store=store)
        for index,phrase in enumerate(('$(count)','$(numbergame 1 100)','$(unclosed')):
            name='literal'+str(index)
            store.add(name,'$(user): $(random) -- "'+phrase+'"','mod',options={'user_level':'everyone'})
            assert store.game_state(name) is None
            assert await service.execute('!'+name,actor_id='v',actor_name='-- "injected"')==['-- "injected": '+phrase]
            assert store.counter(name)==0


async def test_existing_random_syntax_and_literal_separators_unchanged(tmp_path,monkeypatch):
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda lower,upper:7)
    monkeypatch.setattr('twitch_bot.command_templates.random.choice',lambda values:values[-1])
    with CommandStore(tmp_path/'commands.sqlite') as store:
        service=CommandService(store=store)
        for index,body in enumerate(('$(random 1 10)','$(random.number 1 10)','$(random 1-10)',
                                     '$(random.pick Рарити | Твайлайт)','Текст -- "один", "два"',
                                     '$$(random) -- "один", "два"')):
            name='old'+str(index);store.add(name,body,'mod')
            expected=['7','7','7','Твайлайт','Текст -- "один", "два"','$(random) -- "один", "два"'][index]
            assert await service.execute('!'+name,actor_id='m',can_manage=True)==[expected]


async def test_conditional_marker_ignores_separator_inside_expression(tmp_path,monkeypatch):
    monkeypatch.setattr('twitch_bot.command_templates.random.choice',lambda values:values[-1])
    with CommandStore(tmp_path/'commands.sqlite') as store:
        store.add('conditional','$(if "$(1)" == "да" "$(random)" "не -- сейчас") -- "раз", "два"','mod')
        service=CommandService(store=store)
        assert await service.execute('!conditional да',actor_id='m',can_manage=True)==['два']
        assert await service.execute('!conditional нет',actor_id='m',can_manage=True)==['не -- сейчас']
        store.add('mixed','$(random) $(random.pick A -- B | C) -- "фраза"','mod')
        assert await service.execute('!mixed',actor_id='m',can_manage=True)==['фраза C']


async def test_phrase_source_survives_reopen(tmp_path):
    path=tmp_path/'commands.sqlite'
    body='$(user), $(random) -- "Флаттершай"'
    with CommandStore(path) as store:store.add('pony',body,'mod',options={'user_level':'everyone'})
    with CommandStore(path) as store:
        assert store.get('pony')==body
        assert await CommandService(store=store).execute('!pony',actor_id='v',actor_name='viewer')==['viewer, Флаттершай']
