"""Native Desktop Ponies Twilight models share the tested companion controller."""
from test_desktop_pony_browser import desktop_pony, gallery, pet_menu


async def test_character_gallery_remembers_each_model_and_costume(desktop_pony):
    page,pet=desktop_pony
    pane=await gallery(page,pet,'flutterbat')
    await pane.locator('#companion-character').select_option('twilight')
    assert await pet.get_attribute('data-character')=='twilight'
    assert await pane.locator('[data-variant]').count()==3
    await pane.locator('[data-variant="twilight_princess"]').click()
    await pane.locator('#companion-group').select_option('2')
    assert 'princess' in await pet.locator('.companion-handle img').get_attribute('src')
    await pane.locator('#companion-character').select_option('fluttershy')
    assert await pet.get_attribute('data-variant')=='flutterbat'
    assert await pet.get_attribute('data-group')=='3'
    await pane.locator('#companion-character').select_option('twilight')
    assert await pet.get_attribute('data-variant')=='twilight_princess'
    assert await pet.get_attribute('data-group')=='2'
    await pane.get_by_role('button',name='Готово',exact=True).click()
    await page.reload()
    await pet.wait_for(state='visible')
    assert await pet.get_attribute('data-character')=='twilight'
    assert await pet.get_attribute('data-variant')=='twilight_princess'
    assert await pet.get_attribute('data-group')=='2'
    assert 'Твайлайт' in await pet.get_attribute('aria-label')


async def test_theme_change_selects_matching_pet_without_changing_position(desktop_pony):
    page,pet=desktop_pony
    await pet_menu(pet,'Остаться здесь')
    # Keep the anchor away from any size-dependent viewport edges.
    await page.evaluate('''() => {
        const key='fluttershy-companion:v1:preview',value=JSON.parse(localStorage.getItem(key));
        Object.assign(value,{x:400,y:400});localStorage.setItem(key,JSON.stringify(value));
    }''')
    await page.reload();await pet.wait_for(state='visible')
    before=await pet.bounding_box()
    await page.evaluate("()=>{document.documentElement.dataset.siteTheme='twilight';window.dispatchEvent(new CustomEvent('site-theme-change',{detail:{theme:'twilight'}}));}")
    assert await pet.get_attribute('data-character')=='twilight'
    assert await pet.get_attribute('data-variant')=='twilight'
    after=await pet.bounding_box()
    assert abs(after['x']-before['x'])<=1 and abs(after['y']-before['y'])<=1
    assert await pet.get_attribute('data-mode')=='stay'
    await page.evaluate("()=>{document.documentElement.dataset.siteTheme='fluttershy';window.dispatchEvent(new CustomEvent('site-theme-change',{detail:{theme:'fluttershy'}}));}")
    assert await pet.get_attribute('data-character')=='fluttershy'
    assert await pet.get_attribute('data-variant')=='adult'


async def test_twilight_filly_uses_original_frames_and_keeps_phone_bounds(desktop_pony):
    page,pet=desktop_pony
    await page.set_viewport_size({'width':390,'height':844})
    pane=await gallery(page,pet)
    await pane.locator('#companion-character').select_option('twilight')
    await pane.locator('[data-variant="twilight_filly"]').click()
    assert await pane.locator('#companion-behavior option').count()==4
    await pane.locator('#companion-behavior').select_option('walk2')
    await pane.get_by_role('button',name='Показать анимацию',exact=True).click()
    image=pet.locator('.companion-handle img');await image.evaluate('im=>im.decode()')
    assert '/twilight_filly/' in await image.get_attribute('src')
    assert await image.evaluate('im=>im.width===im.naturalWidth&&im.height===im.naturalHeight')
    assert await image.evaluate('im=>getComputedStyle(im).imageRendering')=='pixelated'
    rect=await image.bounding_box()
    assert rect['x']>=0 and rect['y']>=0 and rect['x']+rect['width']<=390 and rect['y']+rect['height']<=844


async def test_invalid_saved_twilight_variant_falls_back_within_character(desktop_pony):
    page,pet=desktop_pony
    await page.evaluate('''() => {
        const key='fluttershy-companion:v1:preview',value=JSON.parse(localStorage.getItem(key));
        Object.assign(value,{characterId:'twilight',siteTheme:'fluttershy',characters:{twilight:{variantId:'missing-model',behaviorGroup:999}}});
        localStorage.setItem(key,JSON.stringify(value));
    }''')
    await page.reload();await pet.wait_for(state='visible')
    assert await pet.get_attribute('data-character')=='twilight'
    assert await pet.get_attribute('data-variant')=='twilight'
    assert await pet.get_attribute('data-group')=='0'


async def test_twilight_is_visible_with_native_anchor_while_catalogue_loads(desktop_pony):
    import asyncio
    page,pet=desktop_pony
    pane=await gallery(page,pet)
    await pane.locator('#companion-character').select_option('twilight')
    await pane.get_by_role('button',name='Готово',exact=True).click()
    release=asyncio.Event()
    async def delay(route):
        await release.wait()
        await route.continue_()
    await page.route('**/assets/companion/desktop-ponies/catalogue.json',delay)
    try:
        await page.reload(wait_until='domcontentloaded')
        pending=page.locator('#pixel-companion');await pending.wait_for(state='visible')
        assert await pending.get_attribute('data-catalogue') is None
        image=pending.locator('.companion-handle img');await image.evaluate('im=>im.decode()')
        assert '/twilight/stand_twilight_right.gif' in await image.get_attribute('src')
        before=await image.bounding_box()
        assert before['width']==98 and before['height']==80
        release.set();await pet.wait_for(state='visible')
        after=await image.bounding_box()
        assert abs(before['x']-after['x'])<=1 and abs(before['y']-after['y'])<=1
    finally:release.set()
