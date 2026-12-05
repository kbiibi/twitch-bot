"""The local balloon game stays playable without touching the Twitch channel."""

import pytest

from test_panel_extras_browser import extras_page, summon_companion


async def open_game(page, *, motion="reduce"):
    await page.locator('a[data-page="balloon-game"]').click()
    await page.locator('#balloon-game').wait_for(state='visible')
    await page.emulate_media(reduced_motion=motion)
    await page.clock.install()
    await page.clock.pause_at(await page.evaluate('Date.now()') + 100)


async def reveal_target(page):
    remaining = await page.evaluate("document.querySelector('#balloon-game').balloonGame.round.revealAt - performance.now()")
    await page.clock.run_for(max(0, int(remaining)) + 32)
    assert await page.locator('#balloon-target').get_attribute('data-key')


async def start_wave(page):
    await page.locator('#balloon-start').click()
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'running'
    await page.clock.run_for(1600)
    await reveal_target(page)


async def target_balloon(page):
    key = await page.locator('#balloon-target').get_attribute('data-key')
    assert key
    target = page.locator(f'#balloon-arena .catch-balloon[data-key="{key}"]')
    assert await target.count() == 1
    return target


async def elapsed_ms(page, selector='#balloon-time'):
    return float(await page.locator(selector).get_attribute('data-elapsed-ms'))


async def assert_visual_target(page):
    target = page.locator('#balloon-target')
    assert await target.get_attribute('aria-label')
    image = target.locator('svg')
    assert await image.is_visible()
    bounds = await image.bounding_box()
    assert bounds['width'] >= 40 and bounds['height'] >= 50
    name = target.locator('.balloon-target-name')
    assert (await name.inner_text()).strip()
    # Keep the name available to assistive technology, without printing it in the HUD.
    bounds = await name.bounding_box()
    assert bounds['width'] <= 1 and bounds['height'] <= 1


async def assert_inside_arena(page):
    outside = await page.locator('#balloon-arena').evaluate("""arena => {
        const bounds = arena.getBoundingClientRect();
        return [...arena.querySelectorAll('.catch-balloon')].filter(balloon => {
            const rect = balloon.getBoundingClientRect();
            return rect.left < bounds.left - 1 || rect.right > bounds.right + 1 ||
                rect.top < bounds.top - 1 || rect.bottom > bounds.bottom + 1;
        }).map(balloon => balloon.dataset.key);
    }""")
    assert outside == []


async def test_wave_rises_from_below_then_stays_inside_arena(extras_page):
    page = extras_page
    await open_game(page, motion='no-preference')
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'idle'
    assert await page.locator('#balloon-arena .catch-balloon').count() == 0
    await page.locator('#balloon-start').click()
    balloons = page.locator('#balloon-arena .catch-balloon')
    assert await balloons.count() == 6
    assert await balloons.evaluate_all('nodes => nodes.every(node => node.disabled)')
    first = balloons.first
    initial_top = await first.evaluate('node => node.getBoundingClientRect().top')
    arena_bottom = await page.locator('#balloon-arena').evaluate('node => node.getBoundingClientRect().bottom')
    assert initial_top >= arena_bottom - 1
    await page.clock.run_for(500)
    middle_top = await first.evaluate('node => node.getBoundingClientRect().top')
    assert middle_top < initial_top
    await page.clock.run_for(1100)
    assert await balloons.evaluate_all('nodes => nodes.every(node => node.disabled)')
    await reveal_target(page)
    assert await balloons.evaluate_all('nodes => nodes.every(node => !node.disabled)')
    await target_balloon(page)
    await assert_visual_target(page)
    await assert_inside_arena(page)
    assert await balloons.evaluate_all("nodes => nodes.every(node => node.getAttribute('aria-label') && node.querySelector('svg'))")
    # Exercise many motion cycles; an edge collision must not strand a target.
    await page.clock.run_for(60000)
    await assert_inside_arena(page)
    await target_balloon(page)


async def test_wrong_catch_then_win_has_exact_time_and_no_channel_actions(extras_page):
    page = extras_page
    await open_game(page)
    mutations = []
    page.on('request', lambda request: mutations.append(request.url)
            if '/api/' in request.url and request.method not in {'GET', 'HEAD'} else None)
    await start_wave(page)
    target = await target_balloon(page)
    key = await target.get_attribute('data-key')
    wrong = page.locator(f'#balloon-arena .catch-balloon:not([data-key="{key}"])').first
    await wrong.click()
    assert (await page.locator('#balloon-mistakes').inner_text()).strip() == '1'
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'running'
    assert await page.locator('#balloon-result').is_hidden()
    before = await elapsed_ms(page)
    await page.clock.run_for(2400)
    await target.click()
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'won'
    assert await page.locator('#balloon-result').is_visible()
    measured = await elapsed_ms(page, '#balloon-result-time')
    assert measured == pytest.approx(before + 2400, abs=35)
    assert await elapsed_ms(page) == measured
    result = await page.locator('#balloon-result').inner_text()
    # A queued second input must not award a second win or alter the result.
    await target.dispatch_event('click')
    await wrong.dispatch_event('click')
    await page.clock.run_for(10000)
    assert await elapsed_ms(page) == measured
    assert await page.locator('#balloon-result').inner_text() == result
    assert (await page.locator('#balloon-mistakes').inner_text()).strip() == '1'
    assert mutations == []


async def test_reset_clears_round_but_preserves_best_across_reload(extras_page):
    page = extras_page
    await open_game(page)
    await start_wave(page)
    await (await target_balloon(page)).click()
    best = await page.locator('#balloon-best').inner_text()
    assert best.strip() and best.strip() not in {'—', '–', '-'}
    await start_wave(page)
    await page.clock.run_for(2000)
    await page.locator('#balloon-reset').click()
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'idle'
    assert await page.locator('#balloon-result').is_hidden()
    assert await page.locator('#balloon-arena .catch-balloon').count() == 0
    assert await elapsed_ms(page) == 0
    assert (await page.locator('#balloon-mistakes').inner_text()).strip() == '0'
    assert await page.locator('#balloon-best').inner_text() == best
    await page.reload()
    await page.locator('#balloon-game').wait_for(state='visible')
    assert await page.locator('#balloon-best').inner_text() == best
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'idle'


async def test_blocked_record_storage_does_not_break_a_win_or_next_round(extras_page):
    page = extras_page
    await open_game(page)
    await page.evaluate("""() => {
        const original = Storage.prototype.setItem;
        Storage.prototype.setItem = function(key, value) {
            if (key.startsWith('balloon-game:')) throw new DOMException('Storage blocked', 'QuotaExceededError');
            return original.call(this, key, value);
        };
    }""")
    await start_wave(page)
    await (await target_balloon(page)).click()
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'won'
    assert await page.locator('#balloon-result').is_visible()
    best = await page.locator('#balloon-best').inner_text()
    assert best.strip() not in {'', '—', '–', '-'}
    await start_wave(page)
    await page.clock.run_for(1000)
    await (await target_balloon(page)).click()
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'won'
    assert await page.locator('#balloon-best').inner_text() == best
    assert await page.evaluate("Object.keys(localStorage).filter(key => key.startsWith('balloon-game:'))") == []


async def test_different_channels_keep_independent_best_times(extras_page):
    page = extras_page
    await open_game(page)
    await start_wave(page)
    await (await target_balloon(page)).click()
    first_best = await elapsed_ms(page, '#balloon-result-time')
    first_channel = await page.evaluate("document.querySelector('#balloon-game').balloonGame.channel")

    async def other_channel(route):
        response = await route.fetch()
        body = await response.json()
        body['channel'] = 'another-channel'
        await route.fulfill(response=response, json=body)

    await page.route('**/api/state', other_channel)
    await page.reload()
    await page.locator('#balloon-game').wait_for(state='visible')
    assert (await page.locator('#balloon-best').inner_text()).strip() == '—'
    await start_wave(page)
    await page.clock.run_for(1000)
    await (await target_balloon(page)).click()
    records = await page.evaluate("""channel => ({
        first: Number(localStorage.getItem('balloon-game:best:v1:' + channel)),
        second: Number(localStorage.getItem('balloon-game:best:v1:another-channel'))
    })""", first_channel)
    assert records['first'] == first_best
    assert records['second'] == await elapsed_ms(page, '#balloon-result-time')
    assert records['second'] > records['first']


async def test_faster_record_from_another_tab_is_preserved_and_refreshed(extras_page):
    # The shared fixture uses browser.new_page(), whose context permits one page only.
    context = await extras_page.context.browser.new_context(
        storage_state=await extras_page.context.storage_state())
    page = await context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        await page.emulate_media(reduced_motion='reduce')
        await page.goto(extras_page.url.split('#')[0])
        await page.locator('#panel').wait_for(state='visible')
        await open_game(page)
        await start_wave(page)
        channel = await page.evaluate("document.querySelector('#balloon-game').balloonGame.channel")
        key = 'balloon-game:best:v1:' + channel
        # An incoming storage event may be delayed. Winning must reread the record anyway.
        await page.evaluate('key => localStorage.setItem(key, "600")', key)
        await page.clock.run_for(1000)
        await (await target_balloon(page)).click()
        assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'won'
        assert await elapsed_ms(page, '#balloon-result-time') > 600
        assert await page.evaluate('key => localStorage.getItem(key)', key) == '600'
        assert await page.locator('#balloon-best').get_attribute('data-elapsed-ms') == '600'
        assert await page.locator('#balloon-result').get_attribute('data-new-record') == 'false'

        other = await context.new_page()
        # A static document shares the origin, without launching another app or round.
        await other.goto(page.url.split('#')[0] + 'assets/balloon-meadow.svg')
        await other.evaluate('key => localStorage.setItem(key, "400")', key)
        await page.wait_for_function("document.querySelector('#balloon-best').dataset.elapsedMs === '400'")
        assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'won'
        assert errors == []
    finally:
        await context.close()


async def test_navigation_visibility_and_logout_interrupt_without_auto_resume(extras_page):
    page = extras_page
    await open_game(page)
    await start_wave(page)
    round_id = await page.evaluate("document.querySelector('#balloon-game').balloonGame.round.id")
    # A queued click during navigation must not restart a now-hidden round.
    await page.evaluate("""() => {
        document.querySelector('a[data-page="dashboard"]').click();
        document.querySelector('#balloon-start').click();
    }""")
    await page.locator('#balloon-game').wait_for(state='hidden')
    assert await page.evaluate("document.querySelector('#balloon-game').balloonGame.round.id") == round_id
    await page.clock.run_for(10000)
    await page.locator('a[data-page="balloon-game"]').click()
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'interrupted'
    stopped = await elapsed_ms(page)
    await page.clock.run_for(1000)
    assert await elapsed_ms(page) == stopped
    assert await page.locator('#balloon-result').is_hidden()

    await start_wave(page)
    await page.evaluate("""() => {
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
        Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'interrupted'
    stopped = await elapsed_ms(page)
    await page.clock.run_for(10000)
    await page.evaluate("""() => {
        delete document.hidden; delete document.visibilityState;
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    assert await elapsed_ms(page) == stopped
    assert await page.locator('#balloon-result').is_hidden()

    await start_wave(page)
    await page.locator('#logout').click()
    await page.locator('#panel').wait_for(state='hidden')
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'interrupted'
    stopped = await elapsed_ms(page)
    await page.clock.run_for(10000)
    assert await elapsed_ms(page) == stopped
    assert await page.locator('#balloon-result').is_hidden()


async def test_reduced_motion_and_native_keyboard_catches(extras_page):
    page = extras_page
    await open_game(page)
    # The frame-by-frame timer must not continually interrupt a screen reader.
    assert await page.locator('#balloon-time').get_attribute('aria-live') == 'off'
    await start_wave(page)
    balloons = page.locator('#balloon-arena .catch-balloon')
    before = await balloons.evaluate_all('nodes => nodes.map(node => node.style.transform)')
    await page.clock.run_for(3000)
    assert await balloons.evaluate_all('nodes => nodes.map(node => node.style.transform)') == before
    target = await target_balloon(page)
    key = await target.get_attribute('data-key')
    wrong = page.locator(f'#balloon-arena .catch-balloon:not([data-key="{key}"])').first
    await wrong.focus()
    await page.keyboard.press('Enter')
    assert (await page.locator('#balloon-mistakes').inner_text()).strip() == '1'
    await target.focus()
    await page.keyboard.press('Space')
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'won'
    assert await page.locator('#balloon-result').is_visible()


@pytest.mark.parametrize('width', [320, 390])
async def test_phone_touch_resize_and_background(extras_page, width):
    # Use genuine touch input, not a synthetic click, in an authenticated phone context.
    height = 640 if width == 320 else 844
    context = await extras_page.context.browser.new_context(
        viewport={'width': width, 'height': height}, is_mobile=True, has_touch=True,
        storage_state=await extras_page.context.storage_state())
    page = await context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        await page.emulate_media(reduced_motion='reduce')
        await page.goto(extras_page.url.split('#')[0] + '#balloon-game')
        await page.locator('#balloon-game').wait_for(state='visible')
        await page.clock.install()
        await page.clock.pause_at(await page.evaluate('Date.now()') + 100)
        shell = await page.locator('.balloon-game-shell').bounding_box()
        assert shell['x'] >= 0 and shell['x'] + shell['width'] <= width + 1
        background = await page.locator('.balloon-game-shell').evaluate("node => getComputedStyle(node, '::before').backgroundImage")
        assert background != 'none'
        await page.locator('#balloon-start').tap()
        await page.clock.run_for(1600)
        await reveal_target(page)
        await assert_visual_target(page)
        target_chip = await page.locator('#balloon-target').bounding_box()
        assert target_chip['y'] >= 0 and target_chip['y'] + target_chip['height'] <= height + 1
        arena = await page.locator('#balloon-arena').bounding_box()
        assert arena['y'] >= 0 and arena['y'] + arena['height'] <= height + 1
        await assert_inside_arena(page)
        target = await target_balloon(page)
        target_key = await target.get_attribute('data-key')
        await page.set_viewport_size({'width': width + 80, 'height': 700})
        await page.clock.run_for(250)
        assert await page.locator('#balloon-target').get_attribute('data-key') == target_key
        assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'running'
        await assert_inside_arena(page)
        await target.tap()
        assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'won'
        assert await page.locator('#balloon-result').is_visible()
        assert errors == []
    finally:
        await context.close()


async def test_companion_cannot_cover_target_or_open_tabs_during_game(extras_page):
    page = extras_page
    pet = await summon_companion(page)
    await open_game(page)
    assert await pet.is_hidden()
    await start_wave(page)
    await page.clock.run_for(60000)
    assert await page.evaluate('location.hash') == '#balloon-game'
    assert await pet.is_hidden()
    await page.locator('a[data-page="dashboard"]').click()
    assert await pet.is_visible()


async def test_target_wait_is_random_unclickable_and_cancelled_on_navigation(extras_page):
    page = extras_page
    await open_game(page)
    for random_value, expected_delay in [(0, 2000), (0.5, 3500), (0.999999, 5000)]:
        await page.evaluate('value => { Math.random = () => value; }', random_value)
        await page.locator('#balloon-start').click()
        delay = await page.evaluate("() => { const r = document.querySelector('#balloon-game').balloonGame.round; return r.revealAt-r.launchedAt; }")
        assert delay == expected_delay
        assert await page.locator('#balloon-target svg').count() == 0
        await page.clock.run_for(expected_delay - 30)
        assert await page.locator('#balloon-target').get_attribute('data-key') is None
        assert await elapsed_ms(page) == 0
        assert await page.locator('.catch-balloon').evaluate_all('nodes => nodes.every(n => n.disabled)')
        await page.locator('.catch-balloon').first.dispatch_event('click')
        assert (await page.locator('#balloon-mistakes').inner_text()) == '0'
        await page.clock.run_for(80)
        await assert_visual_target(page)
        assert 0 <= await elapsed_ms(page) <= 80
        await page.clock.run_for(500)
        await (await target_balloon(page)).click()
        assert 500 <= await elapsed_ms(page, '#balloon-result-time') <= 580

    await page.locator('#balloon-start').click()
    await page.clock.run_for(1000)
    await page.locator('a[data-page="dashboard"]').click()
    await page.clock.run_for(6000)
    await page.locator('a[data-page="balloon-game"]').click()
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'interrupted'
    assert await page.locator('#balloon-target svg').count() == 0
    assert await elapsed_ms(page) == 0
    await page.locator('#balloon-reset').click()
    await page.clock.run_for(6000)
    assert await page.locator('#balloon-game').get_attribute('data-game-state') == 'idle'
    assert await page.locator('#balloon-target svg').count() == 0
