"""The public login page and the authenticated panel share one local theme."""
from test_panel_extras_browser import extras_page


async def test_background_and_local_fonts_survive_theme_changes_and_resize(extras_page):
    page = extras_page
    await page.evaluate("document.fonts.ready")
    assert await page.evaluate("""() => {
        const ready = Array.from(document.fonts).filter(font => font.status === 'loaded');
        return ['Inter','IBM Plex Mono'].every(name => ready.some(font => font.family.includes(name)));
    }""")
    assert await page.locator('.cursor').count() == 0
    assert await page.locator('#dashboard h1').inner_text() == 'Обзор'
    assert all(not title.endswith('_') for title in await page.locator('.page h1').all_text_contents())
    assert await page.locator('#linework').evaluate(
        'canvas => getComputedStyle(canvas).pointerEvents'
    ) == 'none'
    for theme in ('fluttershy', 'twilight', 'starlight'):
        await page.evaluate("theme => SiteTheme.apply(theme)", theme)
        assert await page.evaluate("getComputedStyle(document.body).backgroundColor") == 'rgb(5, 5, 6)'
    await page.set_viewport_size({'width': 390, 'height': 844})
    await page.wait_for_function("""() => {
        const canvas = document.querySelector('#linework');
        return canvas.width === innerWidth && canvas.height === innerHeight;
    }""")


async def test_mobile_menu_and_command_rows_fit_at_320px(extras_page):
    page = extras_page
    await page.set_viewport_size({'width': 320, 'height': 640})
    toggle = page.locator('#sections-toggle')
    await toggle.click()
    assert await toggle.get_attribute('aria-expanded') == 'true'
    await page.keyboard.press('Escape')
    assert await toggle.get_attribute('aria-expanded') == 'false'
    await toggle.click()
    await page.locator('a[data-page="commands"]').click()
    await page.locator('#commands').wait_for(state='visible')
    assert await toggle.get_attribute('aria-expanded') == 'false'
    assert await page.locator('#sections [aria-current="page"]').get_attribute('href') == '#commands'
    await page.locator('[data-filter="all"]').click()
    assert await page.locator('#command-rows tr').count() > 0
    assert await page.locator('#commands .table-wrap').evaluate(
        'box => box.scrollWidth <= box.clientWidth'
    )
    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth && scrollY === 0')


async def test_login_localization_motion_and_favicon(extras_page):
    page = extras_page
    await page.locator('#logout').click()
    await page.locator('#login').wait_for(state='visible')
    for language, label in [('en-US', 'Panel login'), ('uk-UA', 'Вхід до панелі'), ('ru-RU', 'Вход в панель')]:
        await page.evaluate("""language => {
            Object.defineProperty(navigator, 'language', {configurable: true, value: language});
            window.dispatchEvent(new Event('languagechange'));
        }""", language)
        assert await page.locator('#login h1').inner_text() == label
    assert await page.evaluate("getComputedStyle(document.body).backgroundColor") == 'rgb(5, 5, 6)'
    await page.emulate_media(reduced_motion='no-preference')
    icon = '/assets/starlight-logo.png'
    assert await page.locator('link[rel=icon]').get_attribute('href') == icon
    for root in ('#login', '#panel'):
        logo = page.locator(root + ' .brand-mark')
        assert await logo.get_attribute('src') == icon
        await logo.evaluate('img => img.decode()')
        assert await logo.evaluate('img => img.naturalWidth === img.naturalHeight && img.naturalWidth >= 64')
        assert (await page.locator(root + ' .brand').text_content()).strip() == 'KbiibiiisiBot'


async def test_tab_and_header_keep_the_bot_name_when_hidden_or_switching_themes(extras_page):
    page = extras_page
    await page.emulate_media(reduced_motion='no-preference')
    assert await page.title() == 'KbiibiiisiBot'
    await page.evaluate("""() => {
        Object.defineProperty(document, 'hidden', {configurable: true, value: true});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    for theme in ('starlight', 'twilight', 'fluttershy'):
        await page.evaluate('name => SiteTheme.apply(name)', theme)
        assert await page.title() == 'KbiibiiisiBot'
    await page.evaluate("""() => {
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    assert await page.title() == 'KbiibiiisiBot'
    assert await page.locator('#panel .brand').inner_text() == 'KbiibiiisiBot'


async def test_reload_transition_uses_current_route_and_can_be_skipped(extras_page):
    page = extras_page
    await page.locator('a[data-page="commands"]').click()
    await page.locator('#commands').wait_for(state='visible')
    overlay = page.locator('#login-transition')
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    assert await overlay.is_hidden()
    await page.emulate_media(reduced_motion='no-preference')
    await page.reload(wait_until='domcontentloaded')
    await overlay.wait_for(state='visible')
    assert (await overlay.inner_text()).strip() == '~/commands'
    await page.keyboard.press('Escape')
    assert await overlay.is_hidden()
    assert await page.locator('#panel').evaluate('panel => !panel.inert')
    await page.locator('#search').fill('test')
