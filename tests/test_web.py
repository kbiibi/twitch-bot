"""Exercise the actual HTTP app and its shared chat state without Twitch credentials."""
import pytest
from aiohttp.test_utils import TestClient, TestServer
from twitch_bot.custom_commands import CommandStore, RESERVED
from twitch_bot.service import CommandService
from twitch_bot.web import create_app


@pytest.fixture
async def panel(tmp_path):
    with CommandStore(tmp_path / "bot.sqlite3") as store:
        service = CommandService(store=store)
        async with TestClient(TestServer(create_app(service, "streamer", "secret"))) as client:
            yield client, service, tmp_path / "bot.sqlite3"


async def login(client):
    response = await client.post("/api/login", json={"password": "secret"})
    assert response.status == 200


async def test_login_csrf_and_logout(panel):
    client, _, _ = panel
    assert (await client.get("/api/state")).status == 401
    assert (await client.post("/api/login", json={"password": "wrong"})).status == 401
    assert (await client.post("/api/login", json={"password": "secret"}, headers={"Origin":"https://evil.test"})).status == 403
    await login(client)
    state = await (await client.get("/api/state")).json()
    assert {row["name"] for row in state["commands"]} == RESERVED
    assert "token" not in str(state)
    await client.post("/api/logout", json={})
    assert (await client.get("/api/state")).status == 401


async def test_real_command_switch_and_pause_survive_restart(panel):
    client, service, path = panel
    await login(client)
    assert (await client.patch("/api/commands/помощь", json={"enabled":False})).status == 200
    assert await service.execute("!помощь", actor_id="owner", can_manage=True) == []
    assert (await client.patch("/api/bot", json={"enabled":False})).status == 200
    assert not service.enabled
    with CommandStore(path) as other:
        assert not CommandService(store=other).enabled
        assert not other.command_enabled("помощь")
    # Panel can restore even when every chat control is disabled.
    await client.patch("/api/commands/вкл", json={"enabled":False})
    await client.patch("/api/bot", json={"enabled":True})
    assert service.enabled


@pytest.mark.parametrize("kind,name,value", [
    ("text","!hello","Привет, чат!"),
    ("prediction","!win","Победим? | Да | Нет | 5м"),
    ("poll","!vote","Во что играем? | Minecraft | ROBLOX | 2м"),
    ("category","!val","VALORANT"),
])
async def test_create_list_toggle_delete(panel, kind, name, value):
    client, service, _ = panel
    await login(client)
    response = await client.post("/api/commands", json={"kind":kind,"name":name,"value":value})
    assert response.status == 200
    rows = (await (await client.get("/api/state")).json())["commands"]
    assert any(row["name"] == name[1:] and row["kind"] == kind for row in rows)
    assert await service.execute(name, actor_id="viewer") == []
    if kind == "text":
        assert await service.execute(name, actor_id="owner", can_manage=True) == [value]
    await client.patch("/api/commands/"+name[1:], json={"enabled":False})
    assert await service.execute(name, actor_id="owner", can_manage=True) == []
    assert (await client.delete("/api/commands/"+name[1:], json={})).status == 200
    assert not any(row["name"] == name[1:] for row in service.store.list_commands())


async def test_validation_and_execution(panel):
    client, service, _ = panel
    await login(client)
    assert (await client.post("/api/commands", json={"kind":"text","name":"!t","value":"oops"})).status == 400
    assert (await client.delete("/api/commands/t", json={})).status == 400
    assert (await client.patch("/api/bot", json={"enabled":"false"})).status == 400
    assert (await client.patch("/api/commands/unknown", json={"enabled":True})).status == 404
    response = await client.post("/api/execute", json={"command":"!помощь"})
    assert "!пулл" in (await response.json())["replies"][0]
    response = await client.post("/api/execute", json={"command":"!t"})
    assert response.status == 400
    assert (await client.get("/")).status == 200
    assert (await client.get("/assets/app.js")).status == 200


async def test_panel_creates_and_previews_random_phrase_source(panel,monkeypatch):
    client, service, _ = panel
    await login(client)
    monkeypatch.setattr('twitch_bot.command_templates.random.choice',lambda values:values[-1])
    body='$(user), ты из пони $(random) -- "Рарити, ЭпплДжек", "Твайлайт"'
    response=await client.post('/api/commands',json={'name':'!pony','kind':'text','value':body,'options':{'user_level':'everyone'}})
    assert response.status==200
    assert service.store.get('pony')==body
    response=await client.post('/api/commands/preview',json={'name':'pony','value':body,'arguments':''})
    assert response.status==200
    assert (await response.json())['text']=='streamer, ты из пони Твайлайт'
    response=await client.post('/api/execute',json={'command':'!pony'})
    assert (await response.json())['replies']==['web, ты из пони Твайлайт']
    response=await client.put('/api/commands/pony',json={'value':'$(random) -- "не закрыто'})
    assert response.status==400 and service.store.get('pony')==body


async def test_login_rate_limit(panel):
    client, _, _ = panel
    for _ in range(10):
        assert (await client.post("/api/login", json={"password":"no"})).status == 401
    assert (await client.post("/api/login", json={"password":"no"})).status == 429


async def test_bulk_switch_does_not_disable_custom_commands(panel):
    client, service, _ = panel
    await login(client)
    service.store.add("hello", "Привет", "web")
    response = await client.post("/api/commands/bulk", json={"enabled":False})
    assert response.status == 200
    assert all(not row["enabled"] for row in (await response.json())["commands"] if row["kind"] == "builtin")
    assert service.store.command_enabled("hello")
    assert await service.execute("!помощь", actor_id="web", can_manage=True) == []
    assert (await client.patch("/api/bot", json={"enabled":True})).status == 200
    await client.post("/api/commands/bulk", json={"enabled":True})
    assert await service.execute("!помощь", actor_id="web", can_manage=True)


async def test_web_executes_same_channel_api_handlers(panel):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    client, service, _ = panel
    api = SimpleNamespace(set_title=AsyncMock(return_value="Новый стрим"))
    service.events = api
    await login(client)
    result = await client.post("/api/execute", json={"command":"!t Новый стрим"})
    assert result.status == 200
    assert "Новый стрим" in (await result.json())["replies"][0]
    api.set_title.assert_awaited_once_with("Новый стрим")
    await client.patch("/api/commands/t", json={"enabled":False})
    result = await client.post("/api/execute", json={"command":"!t Не менять"})
    assert (await result.json())["replies"] == []
    assert api.set_title.await_count == 1


async def test_edit_text_is_persistent_and_keeps_disabled_state(panel):
    client, service, path = panel
    await login(client)
    service.store.add("hello", "Старый текст", "web")
    service.store.set_command_enabled("hello", False)
    response = await client.put("/api/commands/hello", json={"value":"Новый текст <b>чат</b>"})
    assert response.status == 200
    assert not service.store.command_enabled("hello")
    service.store.set_command_enabled("hello", True)
    assert await service.execute("!hello", actor_id="owner", can_manage=True) == ["Новый текст <b>чат</b>"]
    assert await service.execute("!hello", actor_id="viewer") == []
    with CommandStore(path) as reopened:
        assert reopened.get("hello") == "Новый текст <b>чат</b>"


async def test_builtin_response_preserves_action_permissions_and_errors(panel):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from twitch_bot.errors import UserError
    client, service, path = panel
    await login(client)
    api = SimpleNamespace(set_title=AsyncMock(return_value="Тест"))
    service.events = api
    response = await client.put("/api/commands/t", json={"value":"Готово! {result}"})
    assert response.status == 200
    assert await service.execute("!t Тест", actor_id="owner", can_manage=True) == ["Готово! Название стрима изменено: Тест"]
    assert await service.execute("!t Тест", actor_id="viewer") == []
    assert api.set_title.await_count == 1
    api.set_title.side_effect = UserError("Twitch отклонил запрос")
    result = await client.post("/api/execute", json={"command":"!t Тест"})
    assert result.status == 400
    assert "Twitch отклонил" in (await result.json())["error"]
    with CommandStore(path) as reopened:
        assert reopened.response("t") == "Готово! {result}"
    await client.put("/api/commands/t", json={"value":""})
    assert service.store.response("t") is None
    api.set_title.side_effect = None
    assert await service.execute("!t Тест", actor_id="owner", can_manage=True) == ["Название стрима изменено: Тест"]


@pytest.mark.parametrize("name,value", [
    ("hello",""), ("hello","x"*451), ("t","x"*451), ("t","строка\nещё"),
    ("t",None), ("помощь","Произвольный текст"),
])
async def test_edit_invalid_values_do_not_replace_old_data(panel, name, value):
    client, service, _ = panel
    service.store.add("hello", "Старый текст", "web")
    await login(client)
    response = await client.put("/api/commands/"+name, json={"value":value})
    assert response.status == 400
    assert service.store.get("hello") == "Старый текст"
    assert service.store.response("t") is None


async def test_edit_templates_and_pause(panel):
    client, service, _ = panel
    await login(client)
    service.store.add_category("game", "Minecraft", "web")
    service.store.add_prediction("win", "Победим?", ["Да","Нет"], "web")
    service.enabled = False
    assert (await client.put("/api/commands/game", json={"value":"ROBLOX"})).status == 200
    assert service.store.get_category("game") == "ROBLOX"
    assert (await client.put("/api/commands/win", json={"value":"Кто? | Мы | Они | 3м"})).status == 200
    assert service.store.get_prediction("win") == {"title":"Кто?","outcomes":["Мы","Они"],"duration":180}
    assert (await client.put("/api/commands/win", json={"value":"неверно"})).status == 400
    assert service.store.get_prediction("win")["duration"] == 180
    assert (await client.put("/api/commands/missing", json={"value":"текст"})).status == 404


async def test_builtin_reply_does_not_bypass_disabled_or_invalid_commands(panel):
    from twitch_bot.errors import InputError
    client, service, _ = panel
    await login(client)
    await client.put("/api/commands/выкл", json={"value":"Бот отдыхает"})
    with pytest.raises(InputError):
        await service.execute("!выкл неверно", actor_id="owner", can_manage=True)
    assert service.enabled
    assert await service.execute("!выкл", actor_id="owner", can_manage=True) == ["Бот отдыхает"]
    assert not service.enabled
    assert await service.execute("!выкл", actor_id="owner", can_manage=True) == []


async def test_rest_and_training_require_panel_login(panel, monkeypatch, tmp_path):
    import json
    client, _, _ = panel
    directory = tmp_path / 'media'
    directory.mkdir()
    (directory / 'S01E01.mp4').write_bytes(b'0123456789')
    manifest = tmp_path / 'media.json'
    manifest.write_text(json.dumps({'episodes': [{'season': 1, 'episode': 1, 'file': 'S01E01.mp4'}]}))
    monkeypatch.setenv('MLP_MEDIA_DIRECTORY', str(directory))
    monkeypatch.setenv('MLP_MEDIA_MANIFEST', str(manifest))
    for path in ['/api/rest', '/api/rest/media/1/1', '/api/training/scenarios']:
        assert (await client.get(path)).status == 401
    await login(client)
    catalogue = await (await client.get('/api/rest')).json()
    assert catalogue['configured'] == 1
    video = await client.get('/api/rest/media/1/1', headers={'Range': 'bytes=2-5'})
    assert video.status == 206
    assert await video.read() == b'2345'
    assert (await client.get('/api/rest/media/3/14')).status == 404
    cases = (await (await client.get('/api/training/scenarios')).json())['cases']
    assert len(cases) == 40
    assert {case['severity'] for case in cases} == {'none', 'delete', 'timeout', 'ban'}
    assert len({case['id'] for case in cases}) == len(cases)


async def test_video_versions_and_audio_are_private_seekable_files(panel, monkeypatch, tmp_path):
    import json
    client, _, _ = panel
    directory = tmp_path/'voices'
    directory.mkdir()
    for name in ('ru.mp4', 'en.mp4', 'dub.m4a'):
        (directory/name).write_bytes(b'0123456789')
    manifest = tmp_path/'voices.json'
    manifest.write_text(json.dumps({'episodes': [{'season': 1, 'episode': 1,
        'sources': [{'id': 'ru-karusel', 'file': 'ru.mp4'}, {'id': 'en-original', 'file': 'en.mp4'}],
        'audio_tracks': [{'id': 'ru-dub', 'file': 'dub.m4a'}]}]}))
    monkeypatch.setenv('MLP_MEDIA_DIRECTORY', str(directory))
    monkeypatch.setenv('MLP_MEDIA_MANIFEST', str(manifest))
    for url in ('/api/rest/media/1/1/ru-karusel', '/api/rest/media/1/1/en-original', '/api/rest/audio/1/1/ru-dub'):
        assert (await client.get(url)).status == 401
    await login(client)
    for url in ('/api/rest/media/1/1/ru-karusel', '/api/rest/media/1/1/en-original', '/api/rest/audio/1/1/ru-dub'):
        response = await client.get(url, headers={'Range':'bytes=4-7'})
        assert response.status == 206
        assert await response.read() == b'4567'
    assert (await client.get('/api/rest/media/1/1/missing')).status == 404
    assert (await client.get('/api/rest/audio/1/1/ru-karusel')).status == 404


async def test_pin_text_is_editable_and_bare_command_uses_it(panel):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from twitch_bot.custom_commands import DEFAULT_PIN_TEXT
    client,service,_=panel
    assert (await client.get('/api/vods')).status==401
    await login(client)
    assert (await client.get('/api/vods')).status==404
    assert (await client.get('/assets/vods.js')).status==404
    pin=next(row for row in (await (await client.get('/api/state')).json())['commands'] if row['name']=='закреп')
    assert pin['response']==DEFAULT_PIN_TEXT
    assert (await client.put('/api/commands/закреп',json={'value':'Другой текст https://example.org'})).status==200
    service.pinner=SimpleNamespace(send_and_pin=AsyncMock(return_value='msg-1'))
    result=await client.post('/api/execute',json={'command':'!закреп'})
    assert result.status==200 and (await result.json())['replies']==[]
    service.pinner.send_and_pin.assert_awaited_once_with('Другой текст https://example.org')


async def test_audit_note_is_authenticated_persistent_and_preserves_details(panel):
    client,service,path=panel
    service.store.record_audit(actor_id='1',actor_name='moderator',source='twitch',action='Таймаут',target='viewer',details={'Текст':'Исходное сообщение'})
    entry=service.store.audit_entries()['entries'][0]
    url='/api/audit/'+str(entry['id'])+'/note'
    assert (await client.patch(url,json={'note':'Пометка'})).status==401
    await login(client)
    note='Таймаут ошибочный. Убрал таймаут, извинился.'
    assert (await client.patch(url,json={'note':note})).status==200
    with CommandStore(path) as other:
        saved=other.audit_entries()['entries'][0]
        assert saved['note']==note
        assert saved['details']==entry['details']
    assert (await client.patch(url,json={'note':'x'*2001})).status==400
    assert (await client.patch(url,json={'note':''})).status==200


async def test_configured_command_creation_editing_and_preview(panel):
    client,service,path=panel
    await login(client)
    options={'user_level':'everyone','aliases':['!hello'],'global_cooldown':3,'user_cooldown':10}
    result=await client.post('/api/commands',json={'kind':'text','name':'!greet','value':'$(user), $(count): $(1=друг)','options':options})
    assert result.status==200
    preview=await client.post('/api/commands/preview',json={'name':'greet','value':service.store.get('greet'),'arguments':'читатель'})
    assert preview.status==200
    assert (await preview.json())['text']=='streamer, 1: читатель'
    assert service.store.counter('greet')==0
    assert await service.execute('!hello гость',actor_id='42',actor_name='viewer')==['viewer, 1: гость']
    changed={**service.store.options('greet'),'user_level':'vip','global_cooldown':0,'user_cooldown':0,'aliases':['hi']}
    result=await client.put('/api/commands/greet',json={'value':'Привет, $(1=друг)!','options':changed})
    assert result.status==200
    assert await service.execute('!hi',actor_id='v')==[]
    assert await service.execute('!hi',actor_id='v',roles=('vip',))==['Привет, друг!']
    with CommandStore(path) as reopened:
        assert reopened.options('greet')['user_level']=='vip'
        assert reopened.resolve_alias('hi')=='greet'
        assert reopened.get('greet')=='Привет, $(1=друг)!'


@pytest.mark.parametrize('options',[
    {'user_level':[]},{'response_type':{}},{'stream_status':[]},{'aliases':'hi'},
    {'global_cooldown':True},{'user_cooldown':-1},{'global_cooldown':86401},
    {'regex':'['},{'keywords':['']},{'success_response':False},{'other':1},
    {'user_level':'everyone','response_type':'moderation'},
    {'response_type':'command','keywords':['hello']},
])
async def test_invalid_command_options_are_rejected_without_partial_edit(panel,options):
    client,service,_=panel
    await login(client)
    service.store.add('hello','original','web')
    result=await client.put('/api/commands/hello',json={'value':'replace','options':options})
    assert result.status==400
    assert service.store.get('hello')=='original'
    assert service.store.options('hello')['user_level']=='moderator'
    result=await client.post('/api/commands',json={'kind':'text','name':'!newone','value':'new','options':options})
    assert result.status==400
    assert service.store.get('newone') is None


async def test_preview_never_updates_game_or_counter_or_executes_actions(panel):
    client,service,_=panel
    await login(client)
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    api=SimpleNamespace(execute_slash=AsyncMock())
    service.events=api
    result=await client.post('/api/commands/preview',json={'name':'guess','value':'$(count): $(numbergame 1 100)','arguments':'50'})
    assert result.status==200
    assert service.store.game_state('guess') is None
    assert service.store.counter('guess')==0
    result=await client.post('/api/commands/preview',json={'name':'mute','value':'/timeout $(1) 600','arguments':'viewer'})
    assert result.status==200
    assert (await result.json())['text']=='/timeout viewer 600'
    api.execute_slash.assert_not_awaited()


async def test_channel_actions_keep_minimum_moderator_permissions(panel):
    client,service,_=panel
    await login(client)
    result=await client.put('/api/commands/t',json={'value':'Готово!','options':{'user_level':'everyone'}})
    assert result.status==400
    assert service.store.response('t') is None
    result=await client.put('/api/commands/t',json={'value':'Готово!','options':{'user_level':'broadcaster'}})
    assert result.status==200
    assert service.store.options('t')['user_level']=='broadcaster'


async def test_panel_text_starting_with_chat_options_stays_literal(panel):
    client,service,_=panel
    await login(client)
    text='--доступ=все -- это текст, а не параметры'
    response=await client.post('/api/commands',json={'kind':'text','name':'!literal','value':text})
    assert response.status==200
    assert service.store.get('literal')==text
    assert service.store.options('literal')['user_level']=='moderator'


async def test_poll_template_http_edit_execute_and_delete(panel):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    client,service,path=panel
    service.events=SimpleNamespace(create=AsyncMock(),end_poll=AsyncMock())
    await login(client)
    bad=await client.post('/api/commands',json={'kind':'poll','name':'!vote','value':'Т | Да | Нет',
        'options':{'user_level':'everyone'}})
    assert bad.status==400 and service.store.get_poll('vote') is None
    response=await client.post('/api/commands',json={'kind':'poll','name':'!vote','value':'Т | Да | Нет | 2м'})
    assert response.status==200
    service.events.create.assert_not_awaited()
    response=await client.put('/api/commands/vote',json={'value':'Другой вопрос | 1 | 2 | 15с'})
    assert response.status==200
    with CommandStore(path) as reopened:
        assert reopened.get_poll('vote')=={'title':'Другой вопрос','outcomes':['1','2'],'duration':15}
    response=await client.post('/api/execute',json={'command':'!vote'})
    assert response.status==200 and 'Опрос «Другой вопрос» создан' in (await response.json())['replies'][0]
    service.events.create.assert_awaited_once_with('polls','Другой вопрос',['1','2'],duration=15)
    assert (await client.delete('/api/commands/vote',json={})).status==200
    assert service.store.get_poll('vote') is None
    service.events.end_poll.assert_not_awaited()


async def test_staff_chat_switch_persists_and_shares_chat_state(panel):
    client, service, path = panel
    assert (await client.patch("/api/staff-chat", json={"enabled": False})).status == 401
    await login(client)
    assert (await (await client.get("/api/state")).json())["staff_chat_enabled"]
    assert (await client.patch("/api/staff-chat", json={"enabled": "false"})).status == 400
    response = await client.patch("/api/staff-chat", json={"enabled": False})
    state = await response.json()
    assert state["enabled"] and not state["staff_chat_enabled"]
    assert service.store.audit_entries(source="panel")["total"] == 1
    assert await service.execute("!помощь", actor_id="mod", can_manage=True) == []
    with CommandStore(path) as other:
        assert not CommandService(store=other).staff_chat_enabled
    assert await service.execute("!командадд !test ответ", source="panel", actor_id="web", can_manage=True)
    assert await service.execute("!доступкоманд вкл", actor_id="1", actor_name="kbiibiiisi", can_manage=True)
    assert (await (await client.get("/api/state")).json())["staff_chat_enabled"]
    assert await service.execute("!test", actor_id="mod", can_manage=True) == ["ответ"]


async def test_staff_chat_switch_is_independent_of_bot_pause(panel):
    client, service, _ = panel
    await login(client)
    await client.patch("/api/staff-chat", json={"enabled": False})
    await client.patch("/api/bot", json={"enabled": False})
    assert await service.execute("!вкл", actor_id="mod", can_manage=True) == []
    assert not service.enabled
    response = await client.patch("/api/staff-chat", json={"enabled": True})
    state = await response.json()
    assert not state["enabled"] and state["staff_chat_enabled"]
    assert await service.execute("!вкл", actor_id="mod", can_manage=True)
