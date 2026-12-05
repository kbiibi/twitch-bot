"""Original Desktop Ponies models, gallery, speech and anchored pixel rendering."""
from pathlib import Path
import pytest
pytest.importorskip('playwright.async_api')
from playwright.async_api import async_playwright
from aiohttp.test_utils import TestServer
from twitch_bot.custom_commands import CommandStore
from twitch_bot.service import CommandService
from twitch_bot.web import create_app


@pytest.fixture
async def desktop_pony(tmp_path):
    with CommandStore(tmp_path/'panel.sqlite') as store:
        async with TestServer(create_app(CommandService(store=store),'preview','preview-password')) as server:
            async with async_playwright() as runtime:
                options={'headless':True}
                if Path('/usr/bin/chromium').exists():options.update(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
                browser=await runtime.chromium.launch(**options)
                page=await browser.new_page(viewport={'width':1440,'height':1000})
                errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                await page.emulate_media(reduced_motion='reduce')
                await page.goto(str(server.make_url('/')))
                await page.locator('#password').fill('preview-password')
                await page.locator('#login-form button').click()
                await page.locator('#panel').wait_for(state='visible')
                pet=page.locator('#pixel-companion[data-catalogue="ready"]')
                await pet.wait_for(state='attached')
                await page.locator('.fluttershy-pet').click(click_count=3,delay=70)
                await pet.wait_for(state='visible')
                try:
                    yield page,pet
                    assert not errors,errors
                finally:await browser.close()


async def pet_menu(pet,label,role='button'):
    await pet.get_by_role('button',name='Действия питомца',exact=True).click()
    await pet.get_by_role(role,name=label,exact=True).click()


async def gallery(page,pet,variant=None):
    await pet_menu(pet,'Образы и анимации')
    pane=page.locator('#companion-gallery')
    await pane.wait_for(state='visible')
    if variant:await pane.locator('[data-variant="'+variant+'"]').click()
    return pane


async def test_filly_original_sitting_sprite_and_variant_persist(desktop_pony):
    page,pet=desktop_pony
    pane=await gallery(page,pet,'filly')
    assert await pane.locator('[data-variant]').count()==3
    assert await pane.locator('#companion-behavior option').count()==6
    await pane.locator('#companion-behavior').select_option('Sit')
    await pane.get_by_role('button',name='Показать анимацию',exact=True).click()
    await pane.wait_for(state='hidden')
    assert await pet.get_attribute('data-variant')=='filly'
    assert await pet.get_attribute('data-behavior')=='Sit'
    assert await pet.get_attribute('data-mode')=='stay'
    image=pet.locator('.companion-handle img');await image.evaluate('im=>im.decode()')
    assert 'fillyshy_sitting_' in await image.get_attribute('src')
    assert await image.evaluate('im=>im.width===im.naturalWidth&&im.height===im.naturalHeight')
    assert await image.evaluate('im=>getComputedStyle(im).imageRendering')=='pixelated'
    await page.reload()
    await pet.wait_for(state='visible')
    assert await pet.get_attribute('data-variant')=='filly'
    assert await pet.get_attribute('data-group')=='0'
    assert 'fillyshy_' in await pet.locator('.companion-handle img').get_attribute('src')


async def test_adult_gala_group_and_crystal_effect_use_original_assets(desktop_pony):
    page,pet=desktop_pony
    pane=await gallery(page,pet,'adult')
    assert await pane.locator('#companion-behavior option').count()==37
    await pane.locator('#companion-group').select_option('2')
    await pane.get_by_role('button',name='Готово',exact=True).click()
    assert await pet.get_attribute('data-group')=='2'
    assert 'gala_fluttershy_stand_' in await pet.locator('.companion-handle img').get_attribute('src')
    pane=await gallery(page,pet)
    await pane.locator('#companion-group').select_option('1')
    await pane.locator('#companion-behavior').select_option('crystallized')
    await pane.get_by_role('button',name='Показать анимацию',exact=True).click()
    assert await pet.get_attribute('data-behavior')=='crystallized'
    await pet.locator('.companion-effect').wait_for(state='visible')
    assert 'sparkle.gif' in await pet.locator('.companion-effect').get_attribute('src')
    assert 'crystal-fluttershy-' in await pet.locator('.companion-handle img').get_attribute('src')


async def test_flutterbat_dragged_sprite_fits_viewport(desktop_pony):
    page,pet=desktop_pony
    pane=await gallery(page,pet,'flutterbat')
    assert await pane.locator('#companion-behavior option').count()==4
    await pane.get_by_role('button',name='Готово',exact=True).click()
    assert await pet.get_attribute('data-group')=='3'
    handle=pet.locator('.companion-handle');box=await handle.bounding_box()
    await page.mouse.move(box['x']+54,box['y']+57)
    await page.mouse.down()
    await page.mouse.move(1430,990,steps=6)
    try:
        assert await pet.get_attribute('data-pose')=='drag'
        image=handle.locator('img');await image.evaluate('im=>im.decode()')
        assert 'flutterbat-dragged.gif' in await image.get_attribute('src')
        rect=await image.bounding_box()
        assert rect['x']>=0 and rect['y']>=0
        assert rect['x']+rect['width']<=1440 and rect['y']+rect['height']<=1000
    finally:await page.mouse.up()


async def test_original_english_speech_is_visible_and_audio_is_opt_in(desktop_pony):
    page,pet=desktop_pony
    await pet.get_by_role('button',name='Действия питомца',exact=True).click()
    audio=pet.get_by_role('checkbox',name='Озвучивать реплики',exact=True)
    assert await audio.get_attribute('aria-checked')=='false'
    await pet.get_by_role('button',name='Сказать фразу',exact=True).click()
    speech=pet.locator('.companion-speech');await speech.wait_for(state='visible')
    assert (await speech.inner_text()).startswith('Fluttershy:')
    assert await speech.get_attribute('data-speech')
    await page.locator('#logout').click()
    await pet.wait_for(state='hidden')
    assert await pet.is_hidden()
    assert await speech.is_hidden()


async def test_phone_gallery_fits_and_does_not_stretch_original_preview(desktop_pony):
    page,pet=desktop_pony
    await page.set_viewport_size({'width':390,'height':844})
    pane=await gallery(page,pet,'filly')
    await pane.locator('#companion-behavior').select_option('Sit')
    await pane.locator('.companion-preview').evaluate('im=>im.decode()')
    assert await pane.evaluate('node=>node.scrollWidth<=node.clientWidth')
    rect=await pane.bounding_box();assert rect['x']>=0 and rect['x']+rect['width']<=390
    assert await pane.locator('.companion-preview').evaluate('im=>{const r=im.getBoundingClientRect();return r.width===im.naturalWidth&&r.height===im.naturalHeight;}')
    for thumbnail in await pane.locator('.companion-variants img').all():
        await thumbnail.evaluate('im=>im.decode()')
        assert await thumbnail.evaluate('im=>{const r=im.getBoundingClientRect();return r.width===im.naturalWidth&&r.height===im.naturalHeight;}')
