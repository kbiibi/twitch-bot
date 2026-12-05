"""Page navigation must never snap a visible companion between layout anchors."""
from pathlib import Path
import pytest

pytest.importorskip('playwright.async_api')
from playwright.async_api import async_playwright
from aiohttp.test_utils import TestServer
from twitch_bot.custom_commands import CommandStore
from twitch_bot.service import CommandService
from twitch_bot.web import create_app


@pytest.fixture
async def stationary_companion(tmp_path):
    with CommandStore(tmp_path/'panel.sqlite') as store:
        async with TestServer(create_app(CommandService(store=store),'preview','preview-password')) as server:
            async with async_playwright() as runtime:
                options={'headless':True}
                if Path('/usr/bin/chromium').exists():
                    options.update(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
                browser=await runtime.chromium.launch(**options)
                page=await browser.new_page(viewport={'width':1440,'height':1000})
                errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                # A restored position can be occupied by a heading on another page.
                # Stay mode isolates layout recovery from ordinary autonomous walks.
                await page.add_init_script('''
                    localStorage.setItem('fluttershy-companion:v1:preview',JSON.stringify({
                        active:true,mode:'stay',navigation:false,x:300,y:90,size:1
                    }));
                    // Exercise the supported navigation fallback without native
                    // view-transition snapshots obscuring the real pet's position.
                    document.startViewTransition=undefined;
                ''')
                await page.emulate_media(reduced_motion='reduce')
                await page.goto(str(server.make_url('/')))
                await page.locator('#password').fill('preview-password')
                await page.locator('#login-form button').click()
                await page.locator('#panel').wait_for(state='visible')
                await page.locator('#pixel-companion').wait_for(state='visible')
                await page.emulate_media(reduced_motion='no-preference')
                await page.clock.install()
                await page.clock.pause_at(await page.evaluate('Date.now()')+100)
                try:
                    yield page
                    assert not errors,errors
                finally:
                    await browser.close()


async def position(page):
    return await page.locator('#pixel-companion').evaluate('node=>{const r=node.getBoundingClientRect();return [r.x,r.y]}')


async def change_tab(page,name):
    await page.evaluate('name=>{location.hash="#"+name}',name)
    await page.locator('#'+name).wait_for(state='visible')


async def test_rapid_tab_changes_preserve_position_until_layout_settles(stationary_companion):
    page=stationary_companion
    initial=await position(page)
    for tab in ['commands','library','launcher','commands','notebook','dashboard']:
        await change_tab(page,tab)
        assert await position(page)==initial
        await page.clock.run_for(400)
        assert await position(page)==initial,'A page change relocated the pet before navigation settled'


async def test_final_layout_recovery_flies_instead_of_teleporting(stationary_companion):
    page=stationary_companion
    await page.evaluate('''() => {
        window.petPath=[];
        function sample(){
            const node=document.querySelector('#pixel-companion');
            const r=node.getBoundingClientRect();
            window.petPath.push([r.x,r.y]);
            requestAnimationFrame(sample);
        }
        sample();
    }''')
    await change_tab(page,'commands')
    await page.clock.run_for(6000)
    points=await page.evaluate('window.petPath')
    steps=[((right[0]-left[0])**2+(right[1]-left[1])**2)**.5 for left,right in zip(points,points[1:])]
    assert steps and max(steps)<=24,'Recovery jumped between distant points instead of moving frame by frame'
    assert any(step>0 for step in steps),'An obstructed restored position should recover after the last page settles'


async def test_new_tab_interrupts_recovery_at_its_current_position(stationary_companion):
    page=stationary_companion
    await change_tab(page,'commands')
    await page.clock.run_for(1100)
    interrupted=await position(page)
    await change_tab(page,'library')
    assert await position(page)==interrupted
    await page.clock.run_for(400)
    assert await position(page)==interrupted,'A superseded layout correction continued after another tab opened'
