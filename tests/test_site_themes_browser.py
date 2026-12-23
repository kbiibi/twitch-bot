"""Character themes use the local panel; no Twitch connection or browser login."""
from pathlib import Path

from test_panel_extras_browser import extras_page


async def choose_theme(page, theme):
    await page.locator('#theme-toggle').click()
    await page.locator('#theme-options').wait_for(state='visible')
    await page.locator(f'[data-site-theme-choice="{theme}"]').click()
    await page.wait_for_function('(theme)=>document.documentElement.dataset.siteTheme===theme', arg=theme)


async def test_theme_click_choice_updates_images_and_survives_state_refresh(extras_page):
    page=extras_page
    assert await page.locator('html').get_attribute('data-site-theme')=='fluttershy'
    await page.evaluate("window.themeEvents=[];window.addEventListener('site-theme-change',event=>window.themeEvents.push(event.detail.theme))")
    flutter_accent=await page.locator('html').evaluate("root=>getComputedStyle(root).getPropertyValue('--accent')")
    toggle=page.locator('#theme-toggle')
    await toggle.hover()
    assert await page.locator('#theme-options').is_hidden()
    await toggle.click()
    await page.locator('#theme-options').wait_for(state='visible')
    assert await toggle.get_attribute('aria-expanded')=='true'
    assert await toggle.get_attribute('aria-controls')=='theme-options'
    await page.locator('[data-site-theme-choice="twilight"]').click()
    assert await page.locator('html').get_attribute('data-site-theme')=='twilight'
    assert await page.evaluate("localStorage.getItem('site-theme:v1')")=='twilight'
    assert await page.locator('html').evaluate("root=>getComputedStyle(root).getPropertyValue('--accent')")!=flutter_accent
    assert 'twilight' in await page.evaluate('window.themeEvents')
    assert (await page.locator('.login-companions').get_attribute('src')).endswith('/twilight-login-cutout.png')
    assert (await page.locator('.sleeping-fluttershy').get_attribute('src')).endswith('/twilight-rest-cutout.png')
    assert await page.locator('.login-companions').evaluate('image=>getComputedStyle(image).clipPath')=='none'
    before=await page.locator('#hero-title').inner_text()
    assert 'Твайлайт' in before
    await page.evaluate('refresh()')
    assert await page.locator('#hero-title').inner_text()==before
    assert await page.locator('html').get_attribute('data-site-theme')=='twilight'


async def test_theme_persists_through_logout_login_and_page_reload(extras_page):
    page=extras_page
    await choose_theme(page,'twilight')
    await page.locator('#logout').click()
    await page.locator('#login').wait_for(state='visible')
    await page.reload()
    await page.locator('#login').wait_for(state='visible')
    assert await page.locator('html').get_attribute('data-site-theme')=='twilight'
    assert (await page.locator('.login-companions').get_attribute('src')).endswith('/twilight-login-cutout.png')
    await page.locator('#password').fill('preview-password')
    await page.locator('#login-form button').click()
    await page.locator('#panel').wait_for(state='visible')
    assert await page.locator('html').get_attribute('data-site-theme')=='twilight'
    await choose_theme(page,'fluttershy')
    assert (await page.locator('.login-companions').get_attribute('src')).endswith('/fluttershy-angel-login.png')
    assert (await page.locator('.sleeping-fluttershy').get_attribute('src')).endswith('/fluttershy-sleeping-cutout.png')
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    assert await page.locator('html').get_attribute('data-site-theme')=='fluttershy'


async def test_theme_switcher_works_on_touch_phone_without_overflow(extras_page):
    browser=extras_page.context.browser
    context=await browser.new_context(viewport={'width':390,'height':844},has_touch=True,is_mobile=True)
    errors=[]
    try:
        await context.add_cookies(await extras_page.context.cookies())
        page=await context.new_page()
        page.on('pageerror',lambda error:errors.append(str(error)))
        await page.emulate_media(reduced_motion='reduce')
        await page.goto(extras_page.url)
        await page.locator('#panel').wait_for(state='visible')
        await page.locator('#theme-toggle').tap()
        await page.locator('#theme-options').wait_for(state='visible')
        await page.locator('[data-site-theme-choice="twilight"]').tap()
        assert await page.locator('html').get_attribute('data-site-theme')=='twilight'
        rect=await page.locator('#theme-switcher').bounding_box()
        assert rect['x']>=0 and rect['x']+rect['width']<=390
        assert rect['y']>=0 and rect['y']+rect['height']<=845  # document scroll rounding
        assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        await page.locator('#theme-toggle').tap()
        await page.locator('#theme-options').wait_for(state='visible')
        rect=await page.locator('#theme-options').bounding_box()
        assert rect['x']>=0 and rect['x']+rect['width']<=390
        await page.set_viewport_size({'width':320,'height':240})
        await page.locator('#theme-toggle').scroll_into_view_if_needed()
        rect=await page.locator('#theme-options').bounding_box()
        assert rect['x']>=0 and rect['y']>=0
        assert rect['x']+rect['width']<=320 and rect['y']+rect['height']<=240
        await page.locator('[data-site-theme-choice="fluttershy"]').tap()
        assert await page.locator('html').get_attribute('data-site-theme')=='fluttershy'
        assert not errors,errors
    finally:
        await context.close()


async def test_theme_drawer_keyboard_toggle_escape_and_outside_click(extras_page):
    page=extras_page
    toggle=page.locator('#theme-toggle')
    options=page.locator('#theme-options')
    await toggle.focus()
    assert await options.is_hidden()
    await toggle.press('Enter')
    await options.wait_for(state='visible')
    assert await toggle.get_attribute('aria-expanded')=='true'
    await page.keyboard.press('Tab')
    assert await options.evaluate('node=>node.contains(document.activeElement)')
    await toggle.focus()
    await toggle.press('ArrowUp')
    assert await page.evaluate("document.activeElement.dataset.siteThemeChoice")=='starlight'
    await page.keyboard.press('ArrowDown')
    assert await page.evaluate("document.activeElement.dataset.siteThemeChoice")=='fluttershy'
    await page.keyboard.press('Escape')
    await options.wait_for(state='hidden')
    assert await toggle.get_attribute('aria-expanded')=='false'
    assert await toggle.evaluate('button=>document.activeElement===button')
    # A click opens the drawer even when its trigger was previously unfocused.
    await page.locator('#hero-title').click()
    await toggle.click()
    await options.wait_for(state='visible')
    await toggle.click()
    await options.wait_for(state='hidden')
    await toggle.press('Enter')
    await options.wait_for(state='visible')
    await page.locator('#hero-title').click()
    await options.wait_for(state='hidden')


async def test_theme_cutouts_have_transparency_and_twilight_stamp_retains_its_frame(extras_page):
    import hashlib
    import struct
    page=extras_page
    for name in ('twilight-login-cutout.png','twilight-rest-cutout.png',
                 'starlight-sleep.webp','starlight-trixie.webp','starlight-sketch.webp','starlight-logo.png'):
        alpha=await page.evaluate('''async name=>{
            const image=new Image();image.src='/assets/'+name;await image.decode();
            const canvas=document.createElement('canvas');canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
            const context=canvas.getContext('2d');context.drawImage(image,0,0);
            const pixels=context.getImageData(0,0,canvas.width,canvas.height).data;
            let min=255,max=0;for(let index=3;index<pixels.length;index+=4){min=Math.min(min,pixels[index]);max=Math.max(max,pixels[index]);}
            return {min,max,corner:pixels[(canvas.width-1)*4+3]};
        }''',name)
        assert alpha=={'min':0,'max':255,'corner':0}
    assets=Path(__file__).resolve().parents[1]/'twitch_bot'/'static'
    stamp=(assets/'twilight-stamp.gif').read_bytes()
    assert stamp[:6] in (b'GIF87a',b'GIF89a')
    assert struct.unpack('<HH',stamp[6:10])==(101,57)
    # Keep the supplied stamp's complete artwork, frame and background intact.
    assert hashlib.sha256(stamp).hexdigest()=='9a96f5c035a8941202d9a094a5bd10184d0bf147ccdc1dd501d64dd03d0e2e17'


async def test_twilight_dashboard_keeps_compact_card_with_larger_illustration(extras_page):
    page=extras_page
    for width in (1440,1000,390):
        await page.set_viewport_size({'width':width,'height':1000})
        await page.evaluate("SiteTheme.apply('fluttershy')")
        flut=await page.locator('.fluttershy-pet').bounding_box()
        flut_card=await page.locator('#dashboard .hero').bounding_box()
        await page.evaluate("SiteTheme.apply('twilight')")
        await page.locator('.sleeping-fluttershy').evaluate('image=>image.decode()')
        twi=await page.locator('.fluttershy-pet').bounding_box()
        twi_card=await page.locator('#dashboard .hero').bounding_box()
        assert flut['height']*1.2<=twi['height']<=flut['height']*1.4,(width,flut,twi)
        assert abs(twi['width']-flut['width'])<=1,(width,flut,twi)
        # The pony is larger while the card stays close to Fluttershy in height.
        assert twi_card['height']<=flut_card['height']+24,(width,flut_card,twi_card)
        assert await page.locator('.sleeping-fluttershy').evaluate('image=>getComputedStyle(image).objectFit')=='contain'
        assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')


async def test_theme_switcher_stays_at_document_bottom_when_scrolling(extras_page):
    page=extras_page
    for width in (1440,390):
        await page.set_viewport_size({'width':width,'height':844})
        await page.evaluate('scrollTo(0,0)')
        switcher=page.locator('#theme-switcher')
        box=await switcher.bounding_box()
        assert box['y']>=844,'The switcher must not overlay the dashboard at the top'
        document_top=box['y']+await page.evaluate('scrollY')
        footer=await page.locator('#panel main>footer').bounding_box()
        assert box['y']>=footer['y']+footer['height']-1
        await page.evaluate('scrollTo(0,document.documentElement.scrollHeight)')
        end=await switcher.bounding_box()
        assert end['y']>=0 and end['y']+end['height']<=845
        assert abs(end['y']+await page.evaluate('scrollY')-document_top)<=1
        await page.locator('#theme-toggle').click()
        await page.locator('#theme-options').wait_for(state='visible')
        await page.locator('[data-site-theme-choice="twilight"]').click()
        assert await page.locator('html').get_attribute('data-site-theme')=='twilight'
        await page.locator('#theme-options').wait_for(state='hidden')


async def test_starlight_style_and_summon(extras_page):
    page = extras_page
    await choose_theme(page, 'starlight')
    assert await page.get_by_role('button', name='Призвать Старлайт').count() == 0
    await page.locator('.fluttershy-pet').click(click_count=3, delay=70)
    pet = page.locator('#pixel-companion[data-character="starlight"]')
    await pet.wait_for(state='visible')
    await page.reload()
    await pet.wait_for(state='visible')
    assert await page.locator('#theme-current').inner_text() == 'Старлайт Глиммер'
    await page.locator('.sleeping-fluttershy').evaluate('image => image.decode()')
    await choose_theme(page, 'fluttershy')


async def test_starlight_login_art_transition_and_dashboard(extras_page):
    page = extras_page
    await choose_theme(page, 'starlight')
    await page.locator('#logout').click()
    login = page.locator('.login-companions')
    await login.wait_for(state='visible')
    await login.evaluate('im => im.decode()')
    assert await login.get_attribute('src') == '/assets/starlight-sleep.webp'
    assert await page.locator('#login .masthead .login-companions').count() == 0
    for width, height in [(1440, 920), (320, 568)]:
        await page.set_viewport_size({'width': width, 'height': height})
        box = await login.bounding_box()
        title = await page.locator('#login h1').bounding_box()
        assert abs(box['x'] + box['width'] / 2 - width / 2) < 1
        assert box['height'] >= 80 and box['y'] + box['height'] < title['y']
        button = await page.locator('#login-form button').bounding_box()
        assert button['y'] + button['height'] <= height
    await page.emulate_media(reduced_motion='no-preference')
    await page.locator('#password').fill('preview-password')
    await page.locator('#login-form button').click()
    overlay = page.locator('#login-transition')
    await overlay.wait_for(state='visible')
    assert await overlay.locator('.startup-path').inner_text() == '~/dashboard'
    artwork = overlay.locator('.startup-art')
    first_play = await artwork.get_attribute('src')
    assert first_play.split('?')[0] == '/assets/starlight-trixie.webp'
    await artwork.evaluate('im => im.decode()')
    art_box = await artwork.bounding_box()
    path_box = await overlay.locator('.startup-path').bounding_box()
    assert await artwork.evaluate('im => [im.naturalWidth, im.naturalHeight]') == [458, 280]
    assert 0 <= art_box['x'] and art_box['x'] + art_box['width'] <= width
    assert abs(art_box['x'] + art_box['width'] / 2 - width / 2) < 1
    assert 0 <= art_box['y'] < art_box['y'] + art_box['height'] < path_box['y']
    assert await overlay.evaluate('el => getComputedStyle(el).animationDuration') == '4s'
    await overlay.wait_for(state='hidden', timeout=5000)
    assert await artwork.count() == 0
    # A second login in this tab must not reuse a completed single-play animation.
    await page.evaluate('() => { window.playLoginTransition(); }')
    await artwork.wait_for(state='visible')
    assert await artwork.get_attribute('src') != first_play
    await page.keyboard.press('Escape')
    await page.reload(wait_until='domcontentloaded')
    await artwork.wait_for(state='visible')
    await page.keyboard.press('Escape')
    assert await artwork.count() == 0
    await page.emulate_media(reduced_motion='reduce')
    assert not await page.locator('#panel').evaluate('panel => panel.inert')
    hero = page.locator('.sleeping-fluttershy')
    await hero.evaluate('im => im.decode()')
    assert await hero.get_attribute('src') == '/assets/starlight-sketch.webp'
    for width in (390, 1440):
        await page.set_viewport_size({'width': width, 'height': 900})
        await choose_theme(page, 'twilight')
        reference = await hero.bounding_box()
        await choose_theme(page, 'starlight')
        box = await hero.bounding_box()
        assert abs(box['width'] - reference['width']) <= 1
        assert abs(box['height'] - reference['height']) <= 1


async def test_starlight_startup_skips_motion_and_recovers_from_missing_artwork(extras_page):
    page = extras_page
    await choose_theme(page, 'starlight')
    requests = []

    async def missing_artwork(route):
        requests.append(route.request.url)
        await route.abort()

    await page.route('**/starlight-trixie.webp*', missing_artwork)
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    assert not requests
    await page.emulate_media(reduced_motion='no-preference')
    async with page.expect_event('requestfailed', lambda req: req.url.split('?')[0].endswith('/starlight-trixie.webp')):
        await page.reload(wait_until='domcontentloaded')
    await page.wait_for_function(
        """() => document.querySelector('#login-transition').hidden
            && !document.querySelector('#panel').inert""",
        timeout=1500,
    )
    assert await page.locator('.startup-art').count() == 0


async def test_starlight_transition_waits_for_artwork(extras_page):
    import asyncio

    page = extras_page
    await choose_theme(page, 'starlight')
    await page.emulate_media(reduced_motion='no-preference')
    ready = asyncio.Event()

    async def hold_artwork(route):
        await ready.wait()
        await route.continue_()

    await page.route('**/starlight-trixie.webp*', hold_artwork)
    async with page.expect_request('**/starlight-trixie.webp*'):
        await page.evaluate('() => { window.playLoginTransition(); }')
    try:
        for selector in ('#login-transition', '#panel'):
            assert await page.locator(selector).evaluate('el => getComputedStyle(el).animationPlayState') == 'paused'
    finally:
        ready.set()
    await page.wait_for_function(
        "() => getComputedStyle(document.querySelector('#login-transition')).animationPlayState === 'running'"
    )
    await page.keyboard.press('Escape')
    assert await page.locator('#login-transition').is_hidden()


async def test_starlight_scene_keeps_gif_timing_expressions_and_mane_details(extras_page):
    # Decode frames directly so the checks don't depend on the display refresh rate.
    frames = await extras_page.evaluate("""async () => {
        const response = await fetch('/assets/starlight-trixie.webp');
        const decoder = new ImageDecoder({type: 'image/webp', data: await response.arrayBuffer()});
        await decoder.tracks.ready;
        const canvas = new OffscreenCanvas(458, 280);
        const ctx = canvas.getContext('2d', {willReadFrequently: true});
        const frames = [];
        let pixels, previous;
        function rowCounts(x, y, w, h, match) {
            const rows = [];
            for (let row = y; row < y + h; row++) {
                let hits = 0;
                const start = (row * canvas.width + x) * 4;
                for (let i = start; i < start + w * 4; i += 4) {
                    if (match(pixels[i], pixels[i+1], pixels[i+2])) hits++;
                }
                rows.push(hits);
            }
            return rows;
        }
        const count = (...args) => rowCounts(...args).reduce((sum, n) => sum + n, 0);
        const ink = (r,g,b) => r > 190 && g > 186 && b > 169;
        const pink = (r,g,b) => r > 219 && g < 197 && b > g + 18 && r > b + 22;
        const mint = (r,g,b) => g > 155 && g > r + 44 && b > r + 26;
        const violet = (r,g,b) => b > 99 && b > g + 23 && r > g + 12 && g < 184;
        const blue = (r,g,b) => b > 104 && b > r + 27 && g > r + 14 && b > g + 10;
        // The small eyelid rises above its usual position for a few frames.
        const lidY = [187,187,174,166,165,171,171,175,176,173,164,164,159,157,160,169,169,186];
        for (let frameIndex = 0; frameIndex < decoder.tracks.selectedTrack.frameCount; frameIndex++) {
            const {image} = await decoder.decode({frameIndex});
            ctx.clearRect(0, 0, 458, 280);
            ctx.drawImage(image, 0, 0);
            pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
            const rgba = new Uint32Array(pixels.buffer);
            const y = lidY[frameIndex - 80];
            frames.push({
                duration: image.duration / 1000,
                held: frameIndex > 0 && rgba.every((pixel, i) => pixel === previous[i]),
                singing: count(116, 94, 70, 42, pink) > 0,
                tail: count(15, 155, 32, 42, ink),
                tailShading: count(16, 144, 71, 61, violet),
                mintStripe: count(82, 30, 61, 52, mint),
                mintWidth: Math.min(...rowCounts(82, 38, 61, 34, mint)),
                violetWidth: Math.min(...rowCounts(80, 35, 80, 31, violet)),
                tailWidth: Math.min(...rowCounts(21, 156, 62, 29, violet)),
                blueWidth: Math.min(...rowCounts(330, 123, 80, 75, blue)),
                forelock: count(264, 57, 139, 92, blue),
                curl: count(401, 148, 48, 81, blue),
                neck: count(254, 177, 70, 78, blue),
                farEye: count(254, 168, 25, 37, ink),
                lid: y === undefined || count(264, y - 1, 7, 4, ink) > 4,
                nearEye: count(292, 158, 51, 44, ink),
            });
            previous = rgba;
            image.close();
        }
        decoder.close();
        return frames;
    }""")
    # These intervals and the final 40 ms hold come from the supplied GIF.
    assert [f['duration'] for f in frames] == [30, 40, 30] * 37 + [30, 40, 40]
    # The GIF holds these poses for two frames. Palette noise must not move any strokes.
    assert [i - 1 for i, frame in enumerate(frames) if frame['held']] == [
        1, 6, 11, 16, 21, 26, 31, 36, 41, 46, 51, 56, 61, 65, 70, 76, 80, 85, 90, 95, 100, 105, 110,
    ]
    singing = [(5, 22), (53, 57), (60, 67), (73, 74), (78, 84), (88, 92)]
    for index, frame in enumerate(frames):
        assert frame['singing'] == any(start <= index <= end for start, end in singing), index
        assert frame['tail'] > 85, index
        # Allow motion within each crop, but catch a missing streak or a hollow outline.
        assert frame['tailShading'] > 340 and frame['mintStripe'] > 180, index
        # A local gap can leave the total pixel count almost unchanged.
        assert frame['mintWidth'] >= 2 and frame['violetWidth'] >= 3, index
        assert frame['tailWidth'] >= 5, index
        if 8 <= index < 48:  # Trixie's forelock falls beside the open eye.
            assert frame['blueWidth'] >= 3, index
        if index < 6 or 49 <= index <= 78 or index >= 99:  # Trixie faces right.
            assert frame['forelock'] > 550, index
            assert frame['curl'] > 45 and frame['neck'] > 450, index
        if 80 <= index < 98:  # Trixie turns left during the wave.
            assert frame['lid'], index
            assert frame['farEye'] > 120 and frame['nearEye'] > 175, index
