"""Actual chat command creation, configuration and execution share the editor engine."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from twitchio import Message
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore, RESERVED
from twitch_bot.errors import InputError
from twitch_bot.service import CommandService,HELP


@pytest.fixture
def chat(tmp_path):
    with CommandStore(tmp_path/'commands.sqlite') as store:
        api=SimpleNamespace(config=Config('client','token','streamer'),execute_slash=AsyncMock(return_value='/timeout — выполнено'),set_title=AsyncMock(return_value='заголовок'))
        service=CommandService(store=store,events=api)
        channel=SimpleNamespace(name='streamer',send=AsyncMock())
        bot=SimpleNamespace(config=api.config,service=service)
        yield store,service,api,bot,channel


async def send(chat,content,*,mod=True,vip=False,login=None):
    _,_,_,bot,channel=chat
    channel.send.reset_mock()
    author=SimpleNamespace(id='12' if mod else '34',name=login or ('moderator' if mod else 'viewer'),is_mod=mod,badges={'vip':'1'} if vip else {})
    await StreamBot.event_message(bot,Message(content=content,author=author,channel=channel,tags={}))
    return [call.args[0] for call in channel.send.await_args_list]


async def test_game_is_created_and_played_from_actual_chat(chat,monkeypatch):
    store,service,_,_,_=chat
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda a,b:42)
    body='$(user), $(numbergame 1 100)'
    assert await send(chat,'!командадд !Угадай --доступ=все --задержка=0 -- '+body)==['Команда !угадай сохранена']
    assert store.get('угадай')==body
    assert 'больше' in (await send(chat,'40',mod=False))[0]
    assert 'Победитель — viewer!' in (await send(chat,'42',mod=False))[0]
    assert store.audit_entries()['total']==0
    path=store.connection.execute('PRAGMA database_list').fetchone()[2]
    with CommandStore(path) as reopened:
        other=CommandService(store=reopened)
        assert reopened.options('угадай')['user_level']=='everyone'
        assert await other.execute('60',actor_id='viewer')==[]
        assert reopened.game_state('угадай')['winner']=='viewer'


async def test_if_quotes_are_not_consumed_by_admin_parser(chat):
    store,_,_,_,_=chat
    body='$(if "$(1)" == "да" "Привет, $(user)!" "$(math $(2) * 2)")'
    await send(chat,'!командадд !ответ --доступ=все -- '+body)
    assert store.get('ответ')==body
    assert await send(chat,'!ответ да',mod=False)==['Привет, viewer!']
    assert await send(chat,'!ответ нет 21',mod=False)==['42']
    assert await send(chat,'$(math 2 + 2)',mod=False)==[]


async def test_random_phrase_example_is_created_edited_and_used_in_chat(chat,monkeypatch):
    store,service,_,_,_=chat
    choices=[]
    def choose(values):
        choices.append(values)
        return values[0] if len(choices)==1 else values[-1]
    monkeypatch.setattr('twitch_bot.command_templates.random.choice',choose)
    clock=[100.0];service.clock=lambda:clock[0]
    body='$(user), Ты из пони $(random) -- "Рарити, ЭпплДжек", "Твайлайт"'
    assert await send(chat,'!командадд !пони --доступ=все --задержка=5 -- '+body)==['Команда !пони сохранена']
    assert store.get('пони')==body
    assert await send(chat,'!пони',mod=False)==['viewer, Ты из пони Рарити, ЭпплДжек']
    assert await send(chat,'!пони',mod=False)==[]
    clock[0]+=5
    assert await send(chat,'!пони',mod=False)==['viewer, Ты из пони Твайлайт']
    assert choices==[['Рарити, ЭпплДжек','Твайлайт']]*2
    assert await send(chat,'!командаизм !пони $(user): $(random) -- "Флаттершай", "Пинки Пай"')==['Текст !пони изменён']
    clock[0]+=5
    assert await send(chat,'!пони',mod=False)==['viewer: Пинки Пай']
    assert await send(chat,'!командадд !hack $(random) -- "фраза"',mod=False)==[]
    assert store.get('hack') is None


@pytest.mark.parametrize('body',[
    '$(random)', '$(random) --', '$(random) -- "незакрытая',
    '$(random) -- ""', '$(random) -- без кавычек',
    '$(random) -- "раз" "два"', '$(random) -- "раз",',
])
async def test_invalid_random_phrase_definitions_are_silent_and_atomic(chat,body):
    store,_,_,_,_=chat
    assert await send(chat,'!командадд !bad --доступ=все -- '+body)==[]
    assert store.get('bad') is None
    store.add('old','unchanged','web')
    assert await send(chat,'!командаизм !old '+body)==[]
    assert store.get('old')=='unchanged'


async def test_edit_preserves_flags_counter_name_and_disabled_state(chat):
    store,_,_,_,_=chat
    await send(chat,'!командадд !счёт --доступ=все --алиасы=hits -- $(count)')
    assert await send(chat,'!hits',mod=False)==['1']
    store.set_command_enabled('счёт',False)
    assert await send(chat,'!командаизм !hits Вызовов: $(count)')==['Текст !счёт изменён']
    assert not store.command_enabled('счёт')
    assert store.options('счёт')['aliases']==['hits']
    store.set_command_enabled('счёт',True)
    assert await send(chat,'!hits',mod=False)==['Вызовов: 2']
    assert store.get('hits') is None


async def test_settings_from_chat_merge_and_apply_cooldowns(chat):
    store,service,_,_,_=chat
    clock=[100.0];service.clock=lambda:clock[0]
    await send(chat,'!командадд !кубик $(random.number 1 100)')
    assert await send(chat,'!кубик',mod=False)==[]
    assert await send(chat,'!команданастр !кубик доступ=все задержка=3 зритель=10 алиасы=dice')==['Настройки !кубик сохранены']
    assert len(await send(chat,'!dice',mod=False))==1
    assert await send(chat,'!кубик',mod=False)==[]
    clock[0]+=4
    assert await send(chat,'!dice',mod=False)==[]
    clock[0]+=7
    assert len(await send(chat,'!dice',mod=False))==1
    await send(chat,'!команданастр !dice доступ=вип')
    assert store.options('кубик')['global_cooldown']==3
    clock[0]+=11
    assert await send(chat,'!dice',mod=False)==[]
    assert len(await send(chat,'!dice',mod=False,vip=True))==1


@pytest.mark.parametrize('content',[
    '!командадд !bad --доступ=everyone --тип=moderation -- /ban $(1)',
    '!командадд !bad --задержка=-1 -- текст',
    '!командадд !bad --доступ=все $(math 1 + 1)',
    '!командадд !bad --unknown=x -- текст',
    '!командадд !bad --доступ=все --user_level=vip -- текст',
    '!командадд !bad --доступ=все -- $(unknown)',
    '!командадд !bad --доступ=все --',
])
async def test_invalid_create_is_silent_and_has_no_partial_data(chat,content):
    store,_,_,_,_=chat
    assert await send(chat,content)==[]
    assert store.get('bad') is None
    assert store.connection.execute('SELECT count(*) FROM command_options WHERE name="bad"').fetchone()[0]==0


@pytest.mark.parametrize('content',[
    '!командадд !public --доступ=все -- hi',
    '!командаизм !original new $(count)',
    '!команданастр !original доступ=все',
])
@pytest.mark.parametrize('vip',[False,True])
async def test_viewer_and_vip_cannot_manage_commands(chat,content,vip):
    store,_,_,_,_=chat
    store.add('original','old','web')
    assert await send(chat,content,mod=False,vip=vip)==[]
    assert store.get('original')=='old' and store.get('public') is None
    assert store.options('original')['user_level']=='moderator'
    assert store.audit_entries()['total']==0


async def test_invalid_edit_is_atomic_and_builtin_access_cannot_be_lowered(chat):
    store,_,_,_,_=chat
    await send(chat,'!командадд !original --доступ=все -- old')
    before=store.options('original')
    assert await send(chat,'!командаизм !original --задержка=99999 -- new')==[]
    assert store.get('original')=='old' and store.options('original')==before
    assert await send(chat,'!команданастр !t доступ=все')==[]
    assert store.options('t')['user_level']=='moderator'
    assert await send(chat,'!командаизм !помощь сломать')==[]


async def test_moderation_template_requires_explicit_mode_and_real_role(chat):
    store,_,api,_,_=chat
    text='/timeout $(1) 60 $(2:)'
    await send(chat,'!командадд !mute --тип=модерация --ответ="Таймаут для $(1) -- выдан" -- '+text)
    assert store.get('mute')==text
    assert store.options('mute')['success_response']=='Таймаут для $(1) -- выдан'
    assert await send(chat,'!mute target причина',mod=False,vip=True)==[]
    api.execute_slash.assert_not_awaited()
    assert await send(chat,'!mute target причина')==['Таймаут для target -- выдан']
    api.execute_slash.assert_awaited_once_with('/timeout target 60 причина','bot')
    assert any(row['action']=='Таймаут зрителя' for row in store.audit_entries()['entries'])


async def test_nested_command_keeps_original_callers_permissions(chat):
    _,_,api,_,_=chat
    await send(chat,'!командадд !rename --доступ=все --тип=команда -- !t $(1:)')
    assert await send(chat,'!rename заголовок',mod=False)==[]
    api.set_title.assert_not_awaited()
    assert await send(chat,'!rename заголовок')==['Название стрима изменено: заголовок']
    api.set_title.assert_awaited_once_with('заголовок')
    assert await send(chat,'!командадд !alias --доступ=все --тип=команда -- !командадд !hack hi')
    assert await send(chat,'!alias',mod=False)==[]
    assert chat[0].get('hack') is None


def test_help_names_are_synchronized():
    assert {'командаизм','команданастр'}<=RESERVED
    assert set(HELP.removeprefix('Команды: ').split(' | '))=={'!'+name for name in RESERVED}


async def test_secret_is_logged_at_creation_but_not_after_winning(chat,caplog,monkeypatch):
    store,_,_,_,_=chat
    caplog.set_level('INFO',logger='twitch_bot.games')
    numbers=iter([42,73]);monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda a,b:next(numbers))
    assert await send(chat,'!командадд !угадай --доступ=все -- $(user), $(numbergame 1 100)')==['Команда !угадай сохранена']
    assert store.game_state('угадай')['secret']==42
    assert 'загаданное число 42' in caplog.text
    assert len([r for r in caplog.records if r.name=='twitch_bot.games'])==1
    assert 'больше' in (await send(chat,'40',mod=False))[0]
    assert len([r for r in caplog.records if r.name=='twitch_bot.games'])==1
    replies=await send(chat,'42',mod=False)
    assert 'Победитель — viewer!' in replies[0] and '73' not in replies[0]
    assert 'загаданное число 73' not in caplog.text
    assert store.game_state('угадай')['secret']==42
    assert store.game_state('угадай')['finished']
    assert len([r for r in caplog.records if r.name=='twitch_bot.games'])==1
    assert 'secret' not in str(store.list_commands())
    assert 'загаданное число' not in str(store.audit_entries())


async def test_failed_creation_and_preview_do_not_log_or_save_secret(chat,caplog,monkeypatch):
    from twitch_bot.command_templates import Template
    store,service,_,_,_=chat
    caplog.set_level('INFO',logger='twitch_bot.games')
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda a,b:42)
    assert await send(chat,'!командадд !bad --доступ=все --тип=модерация -- $(numbergame 1 100)')==[]
    assert store.get('bad') is None and store.game_state('bad') is None
    await Template(service,'preview','','viewer','id').render('$(numbergame 1 100)')
    assert store.game_state('preview') is None
    assert not [r for r in caplog.records if r.name=='twitch_bot.games']


async def test_conditional_game_logs_only_after_branch_really_runs(chat,caplog,monkeypatch):
    store,_,_,_,_=chat
    caplog.set_level('INFO',logger='twitch_bot.games')
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda a,b:42)
    await send(chat,'!командадд !условие --доступ=все -- $(if "$(1)" == "40" "$(numbergame 1 100)" "Жду")')
    assert store.game_state('условие') is None
    assert not [r for r in caplog.records if r.name=='twitch_bot.games']
    assert await send(chat,'!условие нет',mod=False)==['Жду']
    assert not [r for r in caplog.records if r.name=='twitch_bot.games']

    assert 'больше' in (await send(chat,'!условие 40',mod=False))[0]
    assert store.game_state('условие')['secret']==42
    assert len([r for r in caplog.records if r.name=='twitch_bot.games'])==1


async def test_winning_stops_plain_guesses_without_drawing_a_new_number(chat,caplog,monkeypatch):
    store,_,_,_,_=chat
    caplog.set_level('INFO',logger='twitch_bot.games')
    monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda a,b:42)
    await send(chat,'!командадд !угадай $(numbergame 1 100)')
    assert 'Победитель — viewer!' in (await send(chat,'42',mod=False))[0]
    assert await send(chat,'42',mod=False)==[]
    assert await send(chat,'40',mod=False)==[]
    assert store.game_state('угадай')['attempts']==1
    assert store.game_state('угадай')['winner']=='viewer'
    assert len([r for r in caplog.records if r.name=='twitch_bot.games'])==1


async def test_edit_keeps_current_round_unless_game_bounds_change(chat,caplog,monkeypatch):
    store,_,_,_,_=chat
    caplog.set_level('INFO',logger='twitch_bot.games')
    numbers=iter([42,73]);monkeypatch.setattr('twitch_bot.command_templates.random.randint',lambda a,b:next(numbers))
    await send(chat,'!командадд !угадай --доступ=все -- $(numbergame 1 100)')
    await send(chat,'!угадай 40',mod=False)
    await send(chat,'!командаизм !угадай $(user): $(numbergame 1 100)')
    assert store.game_state('угадай')['secret']==42 and store.game_state('угадай')['attempts']==1
    assert len([r for r in caplog.records if r.name=='twitch_bot.games'])==1
    await send(chat,'!командаизм !угадай $(numbergame 1 1000)')
    assert store.game_state('угадай')['secret']==73 and store.game_state('угадай')['attempts']==0
    assert len([r for r in caplog.records if r.name=='twitch_bot.games'])==2


async def test_custom_pin_has_own_template_and_no_duplicate_chat_reply(chat):
    store, service, _, _, _ = chat
    service.pinner = SimpleNamespace(send_and_pin=AsyncMock(return_value="pinned-id"))
    original = store.response("закреп")
    assert await send(chat, "!командадд !анонс --тип=закреп --алиасы=новости -- $(user) — $(1:)") == [
        "Команда !анонс сохранена"]
    assert store.options("анонс")["response_type"] == "pin"
    assert await send(chat, "!анонс тест", mod=False, vip=True) == []
    service.pinner.send_and_pin.assert_not_awaited()
    assert await send(chat, "!новости Турнир в 19:00") == []
    service.pinner.send_and_pin.assert_awaited_once_with("moderator — Турнир в 19:00")
    entry = store.audit_entries()["entries"][0]
    assert entry["status"] == "success" and entry["target"] == "!анонс"
    assert store.response("закреп") == original
    await send(chat, "!командаизм !анонс Новый текст")
    assert await send(chat, "!анонс") == []
    service.pinner.send_and_pin.assert_awaited_with("Новый текст")


@pytest.mark.parametrize("flags", ["--доступ=все", "--доступ=вип", "--доступ=подписчики",
                                   "--ключи=тест", "--regex=тест"])
async def test_pin_rejects_viewer_roles_and_message_triggers(chat, flags):
    assert await send(chat, f"!командадд !анонс --тип=закреп {flags} -- Анонс") == []
    assert chat[0].get("анонс") is None


async def test_failed_custom_pin_does_not_confirm_chain_or_count(chat):
    from twitch_bot.errors import UserError
    store, service, _, _, _ = chat
    service.pinner = SimpleNamespace(send_and_pin=AsyncMock(side_effect=UserError("нет подтверждения")))
    await send(chat, "!командадд !анонс --тип=закреп -- Новость $(count)")
    await send(chat, "!командадд !обёртка --тип=команда --доступ=все --ответ=Успех -- !анонс")
    assert await send(chat, "!обёртка", mod=False) == []
    service.pinner.send_and_pin.assert_not_awaited()
    assert await send(chat, "!обёртка") == []
    service.pinner.send_and_pin.assert_awaited_once_with("Новость 1")
    assert store.counter("анонс") == 0
    assert store.audit_entries()["entries"][0]["status"] == "failed"


async def test_staff_access_silently_blocks_all_commands_except_owner(chat):
    store, service, api, _, _ = chat
    owner = "Kbiibiiisi"
    assert await send(chat, "!командадд !счёт --доступ=все --алиасы=hits --ключи=плюс -- $(count)")
    assert await send(chat, "!командадд !смена --тип=команда -- !t другое")
    assert await send(chat, "!командадд !игра --доступ=все -- $(numbergame 1 10)")
    assert await send(chat, "!игра", mod=False)
    game = store.game_state("игра")
    assert await send(chat, "!доступкоманд выкл", login=owner)
    assert not service.staff_chat_enabled
    audit_count = store.audit_entries()["total"]
    for login, mod in [("moderator", True), ("streamer", False)]:
        for message in ("!командадд !test ответ", "!командел !счёт", "!командаизм !счёт другой",
                        "!помощь", "!счёт", "!hits", "плюс", "!игра", "5", "!t новое", "!смена",
                        "!выкл", "!доступкоманд вкл"):
            assert await send(chat, message, login=login, mod=mod) == []
    assert service.enabled and not service.staff_chat_enabled
    assert store.audit_entries()["total"] == audit_count
    assert store.get("test") is None and store.get("счёт") == "$(count)"
    assert store.game_state("игра") == game
    api.set_title.assert_not_awaited()
    assert await send(chat, "!hits", mod=False) == ["1"]
    assert await send(chat, "плюс", mod=False) == ["2"]
    assert await send(chat, "!командадд !test ответ", login=owner)
    assert await send(chat, "!командаизм !test новый", login=owner)
    assert await send(chat, "!test", login=owner) == ["новый"]
    assert await send(chat, "!командел !test", login=owner)
    assert store.get("test") is None
    assert await send(chat, "!доступкоманд вкл", login=owner)
    assert await send(chat, "!помощь") == [HELP]
    assert await send(chat, "!hits", login="streamer", mod=False) == ["3"]


async def test_staff_switch_requires_direct_owner_login(chat):
    store, service, _, _, _ = chat
    for login, mod in [("moderator", True), ("streamer", False), ("viewer", False)]:
        assert await send(chat, "!доступкоманд выкл", login=login, mod=mod) == []
    assert await service.execute("!доступкоманд выкл", actor_id="kbiibiiisi", can_manage=True) == []
    assert await service.execute("!доступкоманд выкл", actor_id="web", actor_name="kbiibiiisi",
                                 source="panel", can_manage=True) == []
    assert await send(chat, "!команданастр !доступкоманд доступ=все") == []
    assert await send(chat, "!командаизм !доступкоманд текст") == []
    assert await send(chat, "!командадд !обёртка --тип=команда -- !доступкоманд выкл")
    assert await send(chat, "!обёртка", login="kbiibiiisi") == []
    assert await send(chat, "!доступкоманд неверно", login="kbiibiiisi") == []
    assert service.staff_chat_enabled
    assert await send(chat, "!ДОСТУПКОМАНД ВЫКЛ", login="kbiibiiisi", mod=False)
    assert not service.staff_chat_enabled
    assert store.audit_entries()["entries"][0]["actor_name"] == "kbiibiiisi"


async def test_category_access_after_restart_with_raw_moderator_badge(tmp_path, caplog):
    path = tmp_path / "restart.sqlite"
    with CommandStore(path) as store:
        store.add_category("au", "Among Us", "1")
        CommandService(store=store).staff_chat_enabled = False
    with CommandStore(path) as store:
        api = SimpleNamespace(set_category=AsyncMock(return_value="Among Us"))
        service = CommandService(store=store, events=api)
        bot = SimpleNamespace(config=Config("client", "token", "streamer"), service=service)
        channel = SimpleNamespace(name="streamer", send=AsyncMock())
        author = SimpleNamespace(name="kbiibiiisi", id="1", is_mod=False, badges={})

        async def receive(content):
            await StreamBot.event_message(bot, Message(content=content, author=author,
                channel=channel, tags={"badges": "moderator/1,subscriber/6"}))

        await receive("!au")
        await receive("!g among us")
        assert [c.args for c in api.set_category.await_args_list] == [("Among Us",), ("among us",)]
        channel.send.reset_mock()
        caplog.set_level("INFO")
        service.enabled = False
        await receive("!g among us")
        assert "бот на паузе" in caplog.text
        service.enabled = True
        store.set_command_enabled("g", False)
        await receive("!g among us")
        assert "команда отключена" in caplog.text
        channel.send.assert_not_awaited()
