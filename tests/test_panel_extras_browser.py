"""Local panel interactions; no Twitch connection, browser profile or credentials."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
pytest.importorskip('playwright.async_api')
from playwright.async_api import async_playwright
from aiohttp.test_utils import TestServer
from twitch_bot.custom_commands import CommandStore
from twitch_bot.service import CommandService
from twitch_bot.web import create_app
from twitch_bot.streaks import StreamStreaks


@pytest.fixture
async def extras_page(tmp_path):
    with CommandStore(tmp_path/'panel.sqlite') as store:
        async def users(method, path, *, params):
            assert (method, path) == ("GET", "/users")
            login = params["login"]
            accounts = {"luna":"11", "twilight":"12", "x" * 25:"13"}
            return {"data": [{"id": accounts[login], "login":login}] if login in accounts else []}

        api = SimpleNamespace(channel=AsyncMock(return_value="42"), request=users)
        tracker = StreamStreaks(api, store)
        service = CommandService(store=store, streaks=tracker)
        async with TestServer(create_app(service,'preview','preview-password')) as server:
            async with async_playwright() as runtime:
                options={'headless':True}
                if Path('/usr/bin/chromium').exists():
                    options.update(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
                browser=await runtime.chromium.launch(**options)
                page=await browser.new_page(viewport={'width':1440,'height':1000})
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                await page.emulate_media(reduced_motion='reduce')
                await page.goto(str(server.make_url('/')))
                await page.locator('#password').fill('preview-password')
                await page.locator('#login-form button').click()
                await page.locator('#panel').wait_for(state='visible')
                try:
                    yield page
                    assert not errors,errors
                finally:
                    await browser.close()


async def test_sidebar_animates_and_remembers_closed_state(extras_page):
    page=extras_page
    await page.set_viewport_size({'width': 1024, 'height': 640})
    sidebar=page.locator('#sections')
    group=page.locator('[data-nav-group="chatbot"]')
    nav=group.locator('nav')
    height=await nav.evaluate('node=>node.getBoundingClientRect().height')
    await page.emulate_media(reduced_motion='no-preference')
    # Seek the actual animation instead of depending on wall time on a busy runner.
    await group.locator('summary').evaluate("""summary=>{
        summary.click();
        const animation=summary.parentElement.querySelector('nav').getAnimations()[0];
        animation.pause();animation.currentTime=90;
        const rotation=summary.querySelector('.nav-chevron').getAnimations()[0];
        rotation.pause();rotation.currentTime=40;
    }""")
    during=await nav.evaluate('node=>node.getBoundingClientRect().height')
    assert 0<during<height
    assert await sidebar.evaluate('el => el.scrollWidth === el.clientWidth')
    await group.locator('.nav-chevron').evaluate('el=>el.getAnimations()[0].finish()')
    await nav.evaluate('node=>node.getAnimations()[0].finish()')
    await page.wait_for_function("()=>!document.querySelector('[data-nav-group=chatbot]').open")
    assert not await group.evaluate('node=>node.open')
    assert await sidebar.evaluate('el => el.offsetHeight === el.clientHeight')
    await page.emulate_media(reduced_motion='reduce')
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    assert not await group.evaluate('node=>node.open')
    await group.locator('summary').click()
    assert await nav.is_visible()


async def test_sidebar_scrolls_vertically_on_short_screens_and_swipes_on_mobile(extras_page):
    page=extras_page
    sidebar=page.locator('#sections')
    await page.set_viewport_size({'width': 1440, 'height': 360})
    assert await sidebar.evaluate('''el => {
        el.scrollTop = 100;
        return el.scrollTop > 0 && el.scrollWidth === el.clientWidth;
    }''')
    await page.set_viewport_size({'width': 390, 'height': 844})
    assert await sidebar.evaluate('''el => {
        el.scrollLeft = 100;
        const style = getComputedStyle(el);
        return style.overflowX === 'auto' && style.scrollbarWidth === 'none' && el.scrollLeft > 0;
    }''')
    await page.locator('#sections-toggle').click()
    assert await sidebar.evaluate('el => el.scrollWidth === el.clientWidth')


async def test_quick_notebook_selection_preserves_latest_choice_and_content(extras_page):
    page=extras_page
    await page.locator('a[data-page="notebook"]').click()
    await page.locator('#note-title').fill('Первая')
    await page.locator('#note-text').fill('Сохранённый первый текст')
    await page.locator('#note-add').click()
    await page.locator('#note-title').fill('Вторая')
    await page.locator('#note-text').fill('Сохранённый второй текст')
    await page.emulate_media(reduced_motion='no-preference')
    await page.get_by_role('button',name='▤ Первая',exact=True).click()
    await page.wait_for_timeout(350)
    # Select another page and immediately change our mind during its transition.
    await page.locator('.note-tab-title').evaluate_all('buttons=>{buttons[1].click();buttons[0].click()}')
    await page.wait_for_timeout(350)
    assert await page.locator('#note-title').input_value()=='Первая'
    assert await page.locator('#note-text').input_value()=='Сохранённый первый текст'
    await page.emulate_media(reduced_motion='reduce')
    await page.reload()
    await page.locator('#note-text').wait_for(state='visible')
    assert await page.locator('#note-text').input_value()=='Сохранённый первый текст'
    await page.get_by_role('button',name='▤ Вторая',exact=True).click()
    assert await page.locator('#note-text').input_value()=='Сохранённый второй текст'


async def test_pixel_pet_can_be_unlocked_dragged_and_hidden(extras_page):
    page=extras_page
    pet=page.locator('#pixel-companion')
    assert await pet.is_hidden()
    await page.locator('.fluttershy-pet').click(click_count=3,delay=80)
    await pet.wait_for(state='visible')
    sprite=pet.locator('.companion-handle img')
    await sprite.evaluate('image=>image.decode()')
    assert '/assets/companion/' in await sprite.get_attribute('src')
    assert await sprite.evaluate('image=>getComputedStyle(image).imageRendering')=='pixelated'
    assert await sprite.evaluate('image=>{const r=image.getBoundingClientRect();return Number.isInteger(r.width/image.naturalWidth)&&r.width/image.naturalWidth>=1&&r.width/image.naturalWidth===r.height/image.naturalHeight;}')
    handle=pet.locator('.companion-handle')
    box=await handle.bounding_box()
    await page.mouse.move(box['x']+51,box['y']+57)
    await page.mouse.down()
    await page.mouse.move(750,600,steps=8)
    await page.mouse.up()
    box=await pet.bounding_box()
    assert abs(box['x']-699)<3 and abs(box['y']-543)<3
    await page.locator('a[data-page="commands"]').click()
    assert await pet.is_visible()
    await page.set_viewport_size({'width':390,'height':844})
    box=await pet.bounding_box()
    assert 0<=box['x']<=390-box['width']
    assert 0<=box['y']<=844-box['height']
    await handle.hover()
    await pet.get_by_role('button',name='Действия питомца',exact=True).click()
    await pet.get_by_role('button',name='Спрятать',exact=True).click()
    assert await pet.is_hidden()
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    assert await pet.is_hidden()


async def test_command_name_cell_edits_response_without_renaming(extras_page):
    page=extras_page
    result=await page.request.put(page.url.split('#',1)[0].rstrip('/')+'/api/commands/cs',data={'value':'Старый ответ'})
    assert result.status==200
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    await page.locator('a[data-page="commands"]').click()
    row=page.locator('#command-rows tr').filter(has=page.get_by_role('button',name='Изменить текст !cs',exact=True))
    cell=row.locator('td').nth(1)
    box=await cell.bounding_box()
    # Click the padding at the edge of the command cell, not its name glyphs.
    await cell.click(position={'x':box['width']-3,'y':box['height']/2})
    await page.locator('#edit-dialog').wait_for(state='visible')
    assert await page.locator('#edit-value').input_value()=='Старый ответ'
    await page.locator('#edit-value').fill('Новый ответ категории')
    await page.locator('#edit-form button.primary').click()
    await page.locator('#edit-dialog').wait_for(state='hidden')
    state=await (await page.request.get(page.url.split('#',1)[0].rstrip('/')+'/api/state')).json()
    command=next(command for command in state['commands'] if command['name']=='cs')
    assert command['response']=='Новый ответ категории'
    await row.locator('td').nth(2).click()
    assert await page.locator('#edit-dialog').is_hidden()


async def test_extended_editor_creates_previews_and_persists_settings(extras_page):
    page=extras_page
    await page.locator('a[data-page="commands"]').click()
    await page.locator('#open-create').click()
    await page.locator('#create-name').fill('!dice')
    await page.locator('#create-preset').select_option('random')
    assert await page.locator('#create-user-level').input_value()=='everyone'
    await page.locator('#create-value').fill('$(user): $(math $(1) + 1)')
    await page.locator('#create-dialog .command-preview summary').click()
    await page.locator('#create-preview-args').fill('41')
    await page.locator('#create-preview-button').click()
    await page.get_by_text('preview: 42',exact=True).wait_for()
    await page.locator('#create-dialog [data-editor-tab="advanced"]').click()
    await page.locator('#create-global-cooldown').fill('2')
    await page.locator('#create-user-cooldown').fill('10')
    await page.locator('#create-aliases').fill('!d')
    await page.locator('#create-form button.primary').click()
    await page.locator('#create-dialog').wait_for(state='hidden')
    await page.get_by_role('button',name='Изменить текст !dice',exact=True).click()
    assert await page.locator('#edit-value').input_value()=='$(user): $(math $(1) + 1)'
    assert await page.locator('#edit-user-level').input_value()=='everyone'
    await page.locator('#edit-user-level').select_option('vip')
    await page.locator('#edit-dialog [data-editor-tab="advanced"]').click()
    assert await page.locator('#edit-aliases').input_value()=='d'
    assert await page.locator('#edit-user-cooldown').input_value()=='10'
    await page.locator('#edit-form button.primary').click()
    await page.locator('#edit-dialog').wait_for(state='hidden')
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    await page.get_by_role('button',name='Изменить текст !dice',exact=True).click()
    assert await page.locator('#edit-user-level').input_value()=='vip'
    await page.locator('#edit-dialog [data-editor-tab="advanced"]').click()
    assert await page.locator('#edit-global-cooldown').input_value()=='2'


async def test_editor_variable_picker_and_moderation_preset_on_mobile(extras_page):
    page=extras_page
    await page.set_viewport_size({'width':390,'height':844})
    await page.locator('a[data-page="commands"]').click()
    await page.locator('#open-create').click()
    await page.locator('#create-value').fill('Число: ')
    await page.locator('#create-dialog .variable-picker summary').click()
    await page.locator('#create-variables button').filter(has_text='$(random.number 1 100)').click()
    assert '$(random.number 1 100)' in await page.locator('#create-value').input_value()
    await page.locator('#create-preset').select_option('timeout')
    assert await page.locator('#create-response-type').input_value()=='moderation'
    assert await page.locator('#create-user-level').input_value()=='moderator'
    assert await page.locator('#create-user-level option[value="everyone"]').evaluate('node=>node.disabled')
    assert await page.locator('#create-success-response').is_visible()
    await page.locator('#create-dialog [data-editor-tab="advanced"]').click()
    assert await page.locator('#create-message-triggers').is_hidden()
    box=await page.locator('#create-dialog').bounding_box()
    assert box['width']<=390
    assert await page.locator('#create-dialog').evaluate('node=>node.scrollWidth<=node.clientWidth')


async def test_initial_navigation_waits_for_delayed_notebook_script(extras_page):
    page=extras_page
    await page.locator('a[data-page="notebook"]').click()
    await page.locator('#note-text').fill('Заметка остаётся после загрузки')
    async def delayed(route):
        await asyncio.sleep(0.3)
        await route.continue_()
    await page.route('**/assets/notebook.js',delayed)
    await page.reload()
    await page.locator('#note-text').wait_for(state='visible')
    assert await page.locator('#note-text').input_value()=='Заметка остаётся после загрузки'


async def test_dashboard_art_has_no_stroking_feedback(extras_page):
    page = extras_page
    await page.emulate_media(reduced_motion='no-preference')
    art = page.locator('.fluttershy-pet')
    await art.hover()
    box = await art.bounding_box()
    await page.mouse.move(box['x'] + 12, box['y'] + 12, steps=6)
    await art.click()
    assert await page.locator('.pet-heart, .pet-caption, .pet-dialogue, .is-petted').count() == 0
    assert await page.locator('#pixel-companion').is_hidden()
    assert await page.evaluate("typeof window.FluttershyAffection") == 'undefined'


async def test_random_phrase_preset_previews_and_saves_in_panel(extras_page):
    page=extras_page
    await page.locator('a[data-page="commands"]').click()
    await page.locator('#open-create').click()
    await page.locator('#create-name').fill('!pony')
    await page.locator('#create-preset').select_option('phrases')
    body=await page.locator('#create-value').input_value()
    assert '$(random) -- "Рарити", "ЭпплДжек", "Твайлайт"' in body
    assert await page.locator('#create-user-level').input_value()=='everyone'
    await page.locator('#create-dialog .command-preview summary').click()
    await page.locator('#create-preview-button').click()
    await page.wait_for_function("()=>document.querySelector('#create-preview-output').textContent.includes('ты из пони')")
    preview=await page.locator('#create-preview-output').inner_text()
    assert preview in ['preview, ты из пони '+pony for pony in ['Рарити','ЭпплДжек','Твайлайт']]
    await page.locator('#create-form button.primary').click()
    await page.locator('#create-dialog').wait_for(state='hidden')
    await page.get_by_role('button',name='Изменить текст !pony',exact=True).click()
    assert await page.locator('#edit-value').input_value()==body


async def summon_companion(page):
    await page.locator('.fluttershy-pet').click(click_count=3,delay=70)
    pet=page.locator('#pixel-companion')
    await pet.wait_for(state='visible')
    return pet


async def companion_action(pet,label,role='button'):
    await pet.get_by_role('button',name='Действия питомца',exact=True).click()
    await pet.get_by_role(role,name=label,exact=True).click()


async def test_companion_approaches_then_taps_before_opening_tab(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    await page.emulate_media(reduced_motion='no-preference')
    await page.clock.install()
    await page.clock.pause_at(await page.evaluate('Date.now()')+100)
    mutations=[]
    page.on('request',lambda request:mutations.append(request.url) if '/api/' in request.url and request.method not in {'GET','HEAD'} else None)
    original=await page.evaluate('location.hash')
    await companion_action(pet,'Исследовать вкладку')
    await page.clock.run_for(250)
    target=await pet.get_attribute('data-target-page')
    assert target in {'dashboard','commands','launcher','library','notebook'}
    assert await page.evaluate('location.hash')==original
    assert await pet.get_attribute('data-pose') in {'fly','walk'}
    await pet.locator('.companion-handle img').evaluate('image=>image.decode()')
    assert ('fly_fluttershy' in await pet.locator('.companion-handle img').get_attribute('src') or
            'trotcycle' in await pet.locator('.companion-handle img').get_attribute('src'))
    for _ in range(80):
        await page.clock.run_for(250)
        if await pet.get_attribute('data-pose')=='poke':break
    assert await pet.get_attribute('data-pose')=='poke',await pet.evaluate("node=>({pose:node.dataset.pose,target:node.dataset.targetPage,hover:node.matches(':hover'),hash:location.hash,position:node.style.transform,focus:document.activeElement?.outerHTML.slice(0,180)})")
    assert 'congafluttershy' in await pet.locator('.companion-handle img').get_attribute('src')
    assert await page.evaluate('location.hash')==original
    await page.clock.run_for(100)
    assert await page.evaluate('location.hash')==original
    await page.clock.run_for(800)
    assert await page.evaluate('location.hash')=='#'+target
    assert not mutations
    assert await pet.is_visible()
    await companion_action(pet,'Остаться здесь')
    await page.evaluate("()=>window.addEventListener('resize',()=>window.petTestViewportWidth=innerWidth,{once:true})")
    await page.set_viewport_size({'width':390,'height':844})
    await page.wait_for_function('()=>window.petTestViewportWidth===390')
    # Recovery now waits for settled layout and flies; it must not snap in 500 ms.
    await page.clock.run_for(17000)
    assert await pet.locator('.companion-handle img').evaluate('''image=>{
        const sprite=image.getBoundingClientRect();
        return [...document.querySelectorAll('.page:not([hidden]) h1')].every(title=>{
            const r=title.getBoundingClientRect();
            return sprite.right<=r.left||sprite.left>=r.right||sprite.bottom<=r.top||sprite.top>=r.bottom;
        });
    }''')


async def test_typing_cancels_companion_navigation_and_retains_text(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    await page.locator('a[data-page="commands"]').click()
    await page.emulate_media(reduced_motion='no-preference')
    await page.clock.install()
    await companion_action(pet,'Исследовать вкладку')
    await page.clock.run_for(250)
    assert await pet.get_attribute('data-target-page')
    await page.locator('#search').fill('сохранить мой ввод')
    await page.clock.run_for(20000)
    assert await page.evaluate('location.hash')=='#commands'
    assert await page.locator('#search').input_value()=='сохранить мой ввод'
    assert not await pet.get_attribute('data-target-page')


async def test_open_dialog_cancels_companion_approach(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    await page.emulate_media(reduced_motion='no-preference')
    await page.clock.install()
    await companion_action(pet,'Исследовать вкладку')
    await page.clock.run_for(250)
    assert await pet.get_attribute('data-target-page')
    await page.locator('#create-dialog').evaluate('dialog=>dialog.showModal()')
    await page.clock.run_for(20000)
    assert await page.evaluate('location.hash')==''
    assert await page.locator('#create-dialog').is_visible()
    assert not await pet.get_attribute('data-target-page')


async def test_companion_options_persist_and_reduced_motion_stays_put(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    assert await pet.get_attribute('data-pose') in {'stand','sit'}
    assert await pet.get_attribute('data-mode')=='auto'
    await companion_action(pet,'Открывать вкладки самостоятельно',role='checkbox')
    assert await pet.get_attribute('data-navigation')=='false'
    await companion_action(pet,'Изменить размер')
    image=pet.locator('.companion-handle img')
    await image.evaluate('image=>image.decode()')
    assert await image.evaluate('image=>image.width===image.naturalWidth*2&&image.height===image.naturalHeight*2')
    await page.reload()
    await pet.wait_for(state='visible')
    assert await pet.get_attribute('data-navigation')=='false'
    assert await pet.get_attribute('data-size')=='2'
    position=await pet.evaluate('node=>node.style.transform')
    await page.clock.install()
    await page.clock.run_for(120000)
    assert await pet.evaluate('node=>node.style.transform')==position
    assert await page.evaluate('location.hash')==''


async def test_companion_walks_with_leg_animation_and_sits_on_a_panel(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    await page.emulate_media(reduced_motion='no-preference')
    await page.clock.install()
    await companion_action(pet,'Прогуляться')
    await page.clock.run_for(500)
    assert await pet.get_attribute('data-pose')=='walk'
    assert 'trotcycle' in await pet.locator('.companion-handle img').get_attribute('src')
    before=await pet.evaluate('node=>node.style.transform')
    await page.clock.run_for(1000)
    assert await pet.evaluate('node=>node.style.transform')!=before
    await page.clock.run_for(17000)
    assert await pet.get_attribute('data-pose') in {'stand','sit'}
    await companion_action(pet,'Сесть на панель')
    await page.clock.run_for(17000)
    assert await pet.get_attribute('data-pose')=='sit'
    assert 'flutter_mouseover' in await pet.locator('.companion-handle img').get_attribute('src')


async def test_companion_menu_stays_inside_phone_landscape_view(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    await page.set_viewport_size({'width':844,'height':390})
    await pet.get_by_role('button',name='Действия питомца',exact=True).click()
    menu=await pet.locator('.companion-menu').bounding_box()
    assert menu['x']>=0 and menu['x']+menu['width']<=844
    assert menu['y']>=0 and menu['y']+menu['height']<=390


async def test_companion_can_explore_automatically_after_idle_time(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    await page.emulate_media(reduced_motion='no-preference')
    await page.clock.install()
    await page.evaluate('Math.random=()=>0.1')
    await companion_action(pet,'Гулять самостоятельно')
    await page.mouse.move(1200,800)
    await page.clock.run_for(20000)
    assert await page.evaluate('location.hash')==''
    await page.mouse.move(1201,800)
    await page.clock.run_for(20000)
    assert await page.evaluate('location.hash')==''
    await page.clock.run_for(35000)
    assert await page.evaluate('location.hash') in {'#commands','#launcher','#library','#notebook'}


async def test_fast_cursor_approach_startles_then_retreats_with_original_sprites(extras_page):
    page=extras_page
    pet=await summon_companion(page)
    await page.wait_for_function("()=>document.querySelector('#pixel-companion').dataset.catalogue==='ready'")
    await page.emulate_media(reduced_motion='no-preference')
    await page.clock.install()
    await page.clock.pause_at(await page.evaluate('Date.now()')+100)
    point=await pet.evaluate('node=>{const r=node.getBoundingClientRect();return {x:r.x+54,y:r.y+57}}')
    await page.evaluate('''p=>document.dispatchEvent(new PointerEvent('pointermove',{
        clientX:p.x-300,clientY:p.y,pointerType:'mouse',bubbles:true}))''',point)
    await page.clock.run_for(16)
    await page.evaluate('''p=>document.dispatchEvent(new PointerEvent('pointermove',{
        clientX:p.x-30,clientY:p.y,pointerType:'mouse',bubbles:true}))''',point)
    assert await pet.get_attribute('data-reaction')=='startled'
    assert 'flutter_mouseover' in await pet.locator('.companion-handle img').get_attribute('src')
    assert 'Oh, my.' in await pet.locator('.companion-speech').inner_text()
    await page.clock.run_for(1000)
    assert await pet.get_attribute('data-behavior')=='gallop'
    assert 'flutters_gallop' in await pet.locator('.companion-handle img').get_attribute('src')


async def test_pin_preset_persists_without_allowing_viewers(extras_page):
    page = extras_page
    await page.locator('a[data-page="commands"]').click()
    await page.locator('#open-create').click()
    await page.locator('#create-name').fill('!анонс')
    await page.locator('#create-user-level').select_option('everyone')
    await page.locator('#create-preset').select_option('pin')
    assert await page.locator('#create-response-type').input_value() == 'pin'
    assert await page.locator('#create-user-level').input_value() == 'moderator'
    assert await page.locator('#create-user-level option[value="everyone"]').evaluate("option => option.disabled")
    assert await page.locator('#create-message-triggers').is_hidden()
    await page.locator('#create-form button.primary').click()
    await page.locator('#create-dialog').wait_for(state='hidden')
    await page.get_by_role('button', name='Изменить текст !анонс', exact=True).click()
    assert await page.locator('#edit-response-type').input_value() == 'pin'
    assert '$(1:)' in await page.locator('#edit-value').input_value()
    assert await page.locator('#edit-user-level option[value="vip"]').evaluate("option => option.disabled")


async def test_streak_command_retains_public_role_when_editing(extras_page):
    page = extras_page
    await page.locator('a[data-page="commands"]').click()
    await page.locator('[data-filter="builtin"]').click()
    await page.get_by_role('button', name='Изменить текст !стрик', exact=True).click()
    await page.locator("#edit-dialog").wait_for(state="visible")
    assert await page.locator("#edit-user-level").input_value() == "everyone"
    assert await page.locator("#edit-response-type").is_disabled()
    assert await page.locator("#edit-message-triggers").is_hidden()
    await page.locator("#edit-form button.primary").click()
    await page.locator("#edit-dialog").wait_for(state="hidden")
    state = await (await page.request.get(page.url.split("#", 1)[0].rstrip("/") + "/api/state")).json()
    command = next(row for row in state["commands"] if row["name"] == "стрик")
    assert command["options"]["user_level"] == "everyone"
    assert command["options"]["user_cooldown"] == 10


async def test_streak_panel_add_sort_edit_search_and_delete(extras_page):
    page = extras_page
    page.set_default_timeout(5000)
    await page.locator('[data-page="chat"] + [data-page="streaks"]').click()
    await page.get_by_text("Пока нет отметок.", exact=False).wait_for()
    names = page.locator(".streak-person strong")
    for login, count in [("@Luna", "9"), ("twilight", "21")]:
        await page.locator("#streak-login").fill(login)
        await page.locator("#streak-count").fill(count)
        await page.locator("#streak-save").click()
        await page.locator(".streak-person strong").filter(has_text=login.lower().lstrip("@")).wait_for()
    assert await names.all_text_contents() == ["@twilight", "@luna"]
    await page.get_by_role("button", name="Изменить · @luna").click()
    assert not await page.locator("#streak-login").is_editable()
    await page.locator("#streak-count").fill("100")
    await page.locator("#streak-save").click()
    await page.get_by_text("100", exact=True).wait_for()
    await page.reload()
    await names.first.wait_for()
    assert await names.all_text_contents() == ["@luna", "@twilight"]
    await page.set_viewport_size({"width":390, "height":844})
    assert await page.locator("#streaks").evaluate("el=>el.scrollWidth <= el.clientWidth")
    await page.locator("#streak-search").fill("@TwI")
    assert await names.all_text_contents() == ["@twilight"]
    assert await page.locator(".streak-rank").inner_text() == "02"
    page.once("dialog", lambda dialog: dialog.accept())
    await page.get_by_role("button", name="Убрать · @twilight").click()
    await page.get_by_text("@luna", exact=True).wait_for()
    assert await names.all_text_contents() == ["@luna"]


async def test_streak_mobile_extremes_and_duplicate(extras_page):
    page = extras_page
    page.set_default_timeout(5000)
    await page.set_viewport_size({"width":320, "height":640})
    await page.locator("#sections-toggle").click()
    await page.locator('[data-page="streaks"]').click()
    await page.locator("#streak-login").fill("unknown")
    await page.locator("#streak-count").fill("2147483647")
    await page.locator("#streak-save").click()
    await page.get_by_text("Такой логин не найден на Twitch.").wait_for()
    name = "x" * 25
    await page.locator("#streak-login").fill(name)
    await page.locator("#streak-save").click()
    await page.locator(".streak-person").wait_for()
    assert await page.locator("#streaks").evaluate("el=>el.scrollWidth <= el.clientWidth")
    await page.locator("#streak-login").fill("@" + name.upper())
    await page.locator("#streak-count").fill("2")
    await page.locator("#streak-save").click()
    await page.get_by_text("Зритель уже в рейтинге.", exact=False).wait_for()
    assert await page.locator(".streak-person").count() == 1
    assert await page.locator("#streak-count").input_value() == "2"
    assert "".join((await page.locator(".streak-value").inner_text()).split()) == "2147483647"
