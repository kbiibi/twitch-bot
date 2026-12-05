"""Both original Starlight models use the companion gallery without silent dialogue."""
import asyncio

import pytest

from test_desktop_pony_browser import desktop_pony, gallery


@pytest.mark.parametrize(('variant', 'behavior'), [
    ('starlight', 'popcorn'),
    ('starlight_season5', 'walk'),
])
async def test_starlight_gallery_animation_and_speech(desktop_pony, variant, behavior):
    page, pet = desktop_pony
    await page.set_viewport_size({'width': 390, 'height': 844})
    pane = await gallery(page, pet)
    await pane.get_by_role('combobox', name='Питомец', exact=True).select_option(label='Старлайт Глиммер')
    assert await pet.get_attribute('data-variant') == 'starlight'
    assert await pane.locator('[data-variant]').count() == 2
    await pane.locator(f'[data-variant="{variant}"]').click()
    assert await pane.locator('#companion-phrase option').count() == 0
    assert await pane.get_by_role('button', name='Прослушать реплику').is_hidden()
    assert await pane.locator('#companion-phrase-help').is_visible()
    await pane.get_by_role('combobox', name='Анимация', exact=True).select_option(behavior)
    await pane.get_by_role('button', name='Показать анимацию').click()

    image = pet.locator('.companion-handle img')
    await image.evaluate('image => image.decode()')
    assert f'/{variant}/' in await image.get_attribute('src')
    assert await pet.get_attribute('data-behavior') == behavior
    assert await image.evaluate('image => image.width === image.naturalWidth')
    assert await pet.locator('.companion-speech').is_hidden()

    # Cross the ordinary two-minute affection threshold without waiting in real time.
    await page.clock.install()
    for _ in range(102):
        await pet.locator('.companion-handle').dispatch_event('click')
        await page.clock.fast_forward(1200)
    assert await pet.locator('.pet-dialogue').count() == 0
    assert await pet.locator('.companion-speech').is_hidden()
    await pet.get_by_role('button', name='Действия питомца', exact=True).click()
    assert await pet.get_by_role('button', name='Сказать фразу').is_disabled()

    # A saved model should also render while the shared catalogue is still loading.
    release = asyncio.Event()
    async def delayed_catalogue(route):
        await release.wait()
        await route.continue_()

    await page.route('**/companion/desktop-ponies/catalogue.json', delayed_catalogue)
    try:
        await page.reload(wait_until='domcontentloaded')
        fallback = page.locator('#pixel-companion .companion-handle img')
        await fallback.wait_for(state='visible')
        assert f'/{variant}/starlightglimmer-idle-right.gif' in await fallback.get_attribute('src')
        await fallback.evaluate('image => image.decode()')
        assert await fallback.evaluate('image => image.width === image.naturalWidth')
    finally:
        release.set()
    await pet.wait_for(state='visible')
    assert await pet.get_attribute('data-character') == 'starlight'
    assert await pet.get_attribute('data-variant') == variant
    assert await pet.get_attribute('data-group') == '0'
    assert f'/{variant}/' in await image.get_attribute('src')
    handle = pet.locator('.companion-handle')
    for key, direction in [('ArrowLeft', 'left'), ('ArrowRight', 'right')]:
        await handle.press(key)
        assert f'/{variant}/starlightglimmer-trot-{direction}.gif' in await image.get_attribute('src')


@pytest.mark.parametrize(('behavior', 'outfit'), [
    ('friendship1', 'sunburst-cape-idle'),
    ('friendship2', 'sunburst-idle'),
])
async def test_friendship_partner_in_gallery_and_on_panel(desktop_pony, behavior, outfit):
    page, pet = desktop_pony
    await page.set_viewport_size({'width': 390, 'height': 844})
    if behavior == 'friendship2':
        await pet.locator('.companion-handle').press('ArrowLeft')
    pane = await gallery(page, pet)
    await pane.locator('#companion-character').select_option('starlight')
    await pane.locator('#companion-behavior').select_option(behavior)
    preview = pane.locator('.companion-preview-partner')
    await preview.wait_for(state='visible')
    await preview.evaluate('im => im.decode()')
    assert (await preview.get_attribute('src')).endswith(outfit + '-left.gif')

    await pane.get_by_role('button', name='Показать анимацию').click()
    partner = pet.locator('.companion-partner')
    await partner.wait_for(state='visible')
    await partner.evaluate('im => im.decode()')
    facing = 'right' if behavior == 'friendship2' else 'left'
    assert (await partner.get_attribute('src')).endswith(f'{outfit}-{facing}.gif')
    sprite = await pet.locator('.companion-handle img').bounding_box()
    rect = await partner.bounding_box()
    assert 0 <= rect['x'] <= 390 - rect['width']
    assert 0 <= rect['y'] <= 844 - rect['height']
    assert rect['x'] >= sprite['x'] + sprite['width'] or sprite['x'] >= rect['x'] + rect['width']
    assert await pet.locator('.companion-speech').is_hidden()
    await pet.locator('.companion-handle').press('ArrowLeft')
    await partner.wait_for(state='hidden')
