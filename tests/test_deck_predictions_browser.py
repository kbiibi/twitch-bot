"""A local panel with a fake Twitch API verifies controls on the launching tile."""
from pathlib import Path
import pytest
pytest.importorskip('playwright.async_api')
from playwright.async_api import async_playwright
from aiohttp.test_utils import TestServer
from twitch_bot.custom_commands import CommandStore
from twitch_bot.web import create_app
from test_deck_predictions import FakePredictions, configured


@pytest.fixture
async def deck_panel(tmp_path):
    with CommandStore(tmp_path/'db') as store:
        api=FakePredictions();service=configured(store,api)
        store.add('words','Привет!','mod')
        async with TestServer(create_app(service,'streamer','preview-password',connected=lambda:True)) as server:
            async with async_playwright() as runtime:
                settings={'headless':True}
                if Path('/usr/bin/chromium').exists():settings.update(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
                browser=await runtime.chromium.launch(**settings)
                page=await browser.new_page(viewport={'width':1440,'height':1000})
                errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                await page.emulate_media(reduced_motion='reduce')
                await page.goto(str(server.make_url('/')))
                await page.locator('#password').fill('preview-password')
                await page.locator('#login-form button').click()
                await page.locator('#panel').wait_for(state='visible')
                await page.locator('a[data-page="launcher"]').click()
                try:
                    yield page,api,service
                    assert not errors,errors
                finally:await browser.close()


async def launch(page):
    card=page.locator('.command-tile[data-command="first"]')
    await card.get_by_role('button',name='Запустить !first',exact=True).click()
    await card.locator('.deck-prediction[data-prediction-id="prediction-1"]').wait_for(state='visible')
    return card


async def test_launch_lock_and_resolve_are_adjacent_and_survive_reload(deck_panel):
    page,api,service=deck_panel
    first=await launch(page)
    assert await page.locator('.command-tile[data-command="second"] .deck-prediction').count()==0
    assert await page.locator('.command-tile[data-command="words"] .deck-prediction').count()==0
    first_box=await first.bounding_box();other_box=await page.locator('.command-tile[data-command="second"]').bounding_box()
    assert other_box['height']<first_box['height']-100,'Prediction controls must not stretch unrelated cards'
    assert await first.get_by_role('button',name='Запустить !first',exact=True).is_disabled()
    await page.reload();await first.locator('.deck-prediction').wait_for(state='visible')
    await first.get_by_role('button',name='Закрыть приём ставок',exact=True).click()
    await first.get_by_text('Ставки закрыты · выбери победителя',exact=True).wait_for()
    assert await first.get_by_role('button',name='Закрыть приём ставок',exact=True).count()==0
    finish=first.get_by_role('button',name='Завершить прогноз',exact=True)
    assert await finish.is_disabled()
    await first.get_by_role('combobox',name='Победивший вариант !first',exact=True).select_option('1')
    await finish.click()
    await first.get_by_text('Победивший вариант: Нет',exact=True).wait_for()
    assert await first.get_by_role('button',name='Запустить !first',exact=True).is_enabled()
    api.create.assert_awaited_once()
    assert [call.args for call in api.manage_prediction.await_args_list]==[
        ('prediction-1','lock',None),('prediction-1','resolve','1')]


async def test_cancel_works_when_command_and_bot_paused_on_phone(deck_panel):
    page,api,service=deck_panel
    await page.set_viewport_size({'width':390,'height':844})
    first=await launch(page)
    service.store.set_command_enabled('first',False);service.enabled=False
    await page.evaluate('refresh()')
    await first.get_by_role('button',name='Отменить и вернуть баллы',exact=True).click()
    await first.locator('.deck-prediction-status').get_by_text('Прогноз отменён · баллы возвращены',exact=True).wait_for()
    assert await first.locator('.deck-prediction-actions').count()==0
    api.manage_prediction.assert_awaited_once_with('prediction-1','cancel',None)
    assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')


async def test_stale_card_and_uncertain_api_response_never_create_or_stop_another_prediction(deck_panel):
    from twitch_bot.errors import UserError
    page,api,service=deck_panel
    first=await launch(page)
    api.manage_prediction.side_effect=UserError('Нет ответа Twitch')
    await first.get_by_role('button',name='Закрыть приём ставок',exact=True).click()
    await first.locator('.deck-prediction-feedback').get_by_text('Нет ответа Twitch',exact=True).wait_for()
    api.create.assert_awaited_once()
    api.manage_prediction.assert_awaited_once()
    # Another panel launched a different template; this tab still has old controls.
    await service.execute_from_deck('!second')
    await first.get_by_role('button',name='Отменить и вернуть баллы',exact=True).click()
    second=page.locator('.command-tile[data-command="second"]')
    await second.locator('.deck-prediction[data-prediction-id="prediction-2"]').wait_for(state='visible')
    assert await first.locator('.deck-prediction').count()==0
    assert api.manage_prediction.await_count==1
    assert api.create.await_count==2
