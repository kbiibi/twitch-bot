"""The saved-poll editor is exercised against the local panel, without Twitch."""
from test_panel_extras_browser import extras_page


async def test_poll_editor_preserves_time_and_permissions_and_adds_deck_tile(extras_page):
    page=extras_page
    await page.locator('a[data-page="commands"]').click()
    await page.locator('#open-create').click()
    await page.locator('#create-kind').select_option('poll')
    assert 'Название' in await page.locator('#value-label').inner_text()
    assert await page.locator('#create-user-level option[value="everyone"]').evaluate('option=>option.disabled')
    assert await page.locator('#create-response-type').is_disabled()
    await page.locator('#create-name').fill('!vote')
    await page.locator('#create-value').fill('Во что играем? | 1 | 2 | 15с')
    await page.locator('#create-form button.primary').click()
    await page.locator('#create-dialog').wait_for(state='hidden')
    name=page.get_by_role('button',name='Изменить текст !vote',exact=True)
    await name.click()
    assert await page.locator('#edit-value').input_value()=='Во что играем? | 1 | 2 | 15с'
    assert await page.locator('#edit-dialog').get_attribute('data-command-kind')=='poll'
    assert 'Название' in await page.locator('#edit-label').inner_text()
    # Save an unchanged value, then reopen and change it: units must survive both.
    await page.locator('#edit-form button.primary').click()
    await page.locator('#edit-dialog').wait_for(state='hidden')
    await name.click()
    await page.locator('#edit-value').fill('Новый вопрос | Да | Нет | 2м')
    await page.locator('#edit-form button.primary').click()
    await page.locator('#edit-dialog').wait_for(state='hidden')
    await page.reload()
    await page.locator('#panel').wait_for(state='visible')
    await name.click()
    assert await page.locator('#edit-value').input_value()=='Новый вопрос | Да | Нет | 120с'
    assert await page.locator('#edit-user-level').input_value()=='moderator'
    await page.locator('#cancel-edit').click()
    await page.locator('a[data-page="launcher"]').click()
    tile=page.locator('.command-tile[data-command="vote"]')
    assert (await tile.locator('.tile-type').inner_text()).casefold()=='опрос'
    assert '120с' in await tile.locator('.tile-description').inner_text()
