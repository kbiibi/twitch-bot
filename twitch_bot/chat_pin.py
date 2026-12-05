"""Send with Helix, then pin the exact returned message via an authorized Twitch UI."""
import asyncio
import json
import logging
import os
from pathlib import Path
import re
from urllib.parse import urlsplit, unquote
from .config import ROOT
from .errors import InputError, UserError
from .instance import InstanceLock
from .chat_pin_dom import CHAT_ROWS, PINNED, MATCH_ID, FIND_ROWS

log=logging.getLogger(__name__)
VERIFY_SECONDS=15
STAGE_HELP={
    'BROWSER_START':'Проверьте установку браузера и доступность отдельного профиля.',
    'CHAT_NAVIGATE':'Проверьте, открывается ли Twitch в этом профиле, и соединение с Twitch.',
    'CHAT_READY':'Чат не загрузился или требуется ручной вход/проверка в браузере.',
    'MESSAGE_SEND':'Проверьте токен бота и состояние чата перед повторной отправкой.',
    'MESSAGE_LOOKUP':'Не найден точный ID сообщения в чате; возможны задержка чата или другая разметка Twitch.',
    'PIN_ACTION':'Не найдено доступное действие закрепления; проверьте права аккаунта браузера и меню сообщения.',
    'PIN_MENU_OPEN':'Меню сообщения не открылось. Проверьте кнопки строки сообщения в видимом браузере (PIN_HEADLESS=0).',
    'PIN_MENU_ITEM':'Меню открыто, но доступный пункт «Закрепить» не найден. Проверьте его наличие вручную в том же профиле.',
    'PIN_CLICK':'Кнопка закрепления распознана, но нажатие не завершилось. Проверьте, не перекрыта ли она другим окном.',
    'PIN_CLICKED':'Нажатие выполнено; закрепление ещё не подтверждено.',
    'PIN_CONFIRM':'Не завершено подтверждение закрепления в интерфейсе Twitch.',
    'PIN_VERIFY':'Не найден тот же ID в закреплённой области; проверьте результат в чате.',
}
PIN=re.compile(r'^(Pin(?: (?:this )?message(?: to chat)?)?|Закрепить(?: (?:это )?сообщение(?: в чате)?)?)(?:…|\.{3})?$',re.I)
# Twitch includes the message author's login in the icon's accessible name.
PIN_BUTTON=re.compile(PIN.pattern+r'|^(?:Закрепить (?:это )?сообщение|Pin (?:this )?message) [A-Za-z0-9_]{1,25}$',re.I)
MORE=re.compile(r'^(More|More actions|More options|Message actions|Ещё|Еще|Другие действия|Дополнительные действия|Действия с сообщением)$',re.I)


def validate_text(text):
    if not isinstance(text,str) or not 1<=len(text.strip())<=450 or any(ord(c)<32 or ord(c)==127 for c in text) or text.strip().startswith(('!','/','.')):
        raise InputError('Укажите обычный текст до 450 символов')
    return text.strip()


class ChatPin:
    def __init__(self,config,api):
        self.config,self.api=config,api
        self.lock=asyncio.Lock()
        self.stage='IDLE'
        self.pin_ui=[]
        self.ui_timeout=45
        self.runtime=self.context=self.page=self.profile_lock=None

    def settings(self):
        profile=Path(os.getenv('PIN_BROWSER_PROFILE') or 'data/pin-browser').expanduser()
        self.profile=profile if profile.is_absolute() else ROOT/profile
        headless=os.getenv('PIN_HEADLESS','1')
        if headless not in {'0','1'}:raise UserError('PIN_HEADLESS: 0 или 1')
        self.headless=headless=='1'
        self.browser_channel=os.getenv('PIN_BROWSER_CHANNEL','')
        if self.browser_channel not in {'','chrome','msedge'}:raise UserError('PIN_BROWSER_CHANNEL: chrome, msedge или пусто')
        self.message_selector=os.getenv('PIN_MESSAGE_SELECTOR') or '[data-id="{id}"], [data-message-id="{id}"]'
        if '{id}' not in self.message_selector or self.message_selector.replace('{id}','').count('{'):
            raise UserError('PIN_MESSAGE_SELECTOR должен содержать только подстановку {id}')
        try:self.message_selector.format(id='test')
        except (ValueError,KeyError):raise UserError('Неверная подстановка в PIN_MESSAGE_SELECTOR') from None
        try:
            self.ui_timeout=int(os.getenv('PIN_UI_TIMEOUT_SECONDS') or '45')
            if not 5<=self.ui_timeout<=120:raise ValueError
        except ValueError:raise UserError('PIN_UI_TIMEOUT_SECONDS: от 5 до 120') from None
        self.row_selector=os.getenv('PIN_ROW_SELECTOR') or CHAT_ROWS
        self.menu_selector=os.getenv('PIN_MENU_SELECTOR') or '[role="menu"], [data-a-target="chat-message-actions-menu"], [data-a-target="message-actions-menu"]'
        self.pinned_selector=os.getenv('PINNED_SELECTOR') or PINNED

    @property
    def chat_url(self):
        return f'https://www.twitch.tv/popout/{self.config.channel}/chat?popout='

    def check_channel(self):
        parsed=urlsplit(self.page.url)
        if parsed.scheme!='https' or parsed.hostname!='www.twitch.tv' or parsed.path.rstrip('/')!=f'/popout/{self.config.channel}/chat':
            raise UserError('Чат нужного канала недоступен. Выполните python pin_login.py.')

    async def start(self,*,login=False):
        self.settings()
        if self.page and not self.page.is_closed():return
        await self.close()
        if not login and not self.profile.is_dir():
            raise UserError('Для закрепления сначала выполните python pin_login.py и войдите аккаунтом модератора или стримера.')
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            raise UserError('Для закрепления установите requirements-pin.txt и браузер Playwright по README.') from None
        self.profile.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.profile_lock=InstanceLock('pin-browser:'+str(self.profile.resolve()))
        try:self.profile_lock.__enter__()
        except ValueError:
            self.profile_lock=None
            raise UserError('Профиль закрепления уже используется. Закройте другой экземпляр или pin_login.py.') from None
        options={'headless':False if login else self.headless,'viewport':{'width':600,'height':900}}
        if self.browser_channel:options['channel']=self.browser_channel
        proxy=os.getenv('HTTPS_PROXY') or os.getenv('https_proxy')
        try:
            if proxy:
                parsed=urlsplit(proxy)
                if parsed.scheme not in {'http','https'} or not parsed.hostname:raise ValueError
                options['proxy']={'server':parsed.scheme+'://'+parsed.hostname+(f':{parsed.port}' if parsed.port else '')}
                if parsed.username:options['proxy']['username']=unquote(parsed.username)
                if parsed.password:options['proxy']['password']=unquote(parsed.password)
            self.runtime=await async_playwright().start()
            self.context=await self.runtime.chromium.launch_persistent_context(str(self.profile),**options)
            self.page=await self.context.new_page();self.page.set_default_timeout(15000)
        except BaseException as exc:
            await self.close()
            if not isinstance(exc,Exception):raise
            raise UserError('Не удалось открыть браузер закрепления. Проверьте установку Chromium, профиль и PIN_HEADLESS.') from None

    async def close(self):
        try:
            if self.context:await self.context.close()
        finally:
            try:
                if self.runtime:await self.runtime.stop()
            finally:
                if self.profile_lock and self.profile_lock.file:self.profile_lock.__exit__(None,None,None)
                self.runtime=self.context=self.page=self.profile_lock=None

    async def warmup(self):
        """Prepare an existing login in the background; never send a message."""
        if 'user:write:chat' not in self.api.bot_scopes:
            return
        async with self.lock:
            try:
                self.settings()
                if not self.profile.is_dir():
                    return
                self.phase('BROWSER_START')
                await self.start()
                await self.open_chat()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning('Предварительная подготовка закрепления недоступна: stage=%s error=%s; повтор при !закреп',
                            self.stage,type(exc).__name__)

    async def visible(self,locator):
        return [locator.nth(i) for i in range(await locator.count()) if await locator.nth(i).is_visible()]

    def phase(self, name):
        self.stage=name
        log.info('Закрепление: stage=%s',name)

    async def wait_visible(self, locator, seconds):
        deadline=asyncio.get_running_loop().time()+seconds
        while True:
            visible=await self.visible(locator)
            if visible:return visible
            if asyncio.get_running_loop().time()>=deadline:return []
            await asyncio.sleep(.2)

    async def open_chat(self):
        self.phase('CHAT_NAVIGATE')
        parsed=urlsplit(self.page.url)
        same=parsed.hostname=='www.twitch.tv' and parsed.path.rstrip('/')==f'/popout/{self.config.channel}/chat'
        if not same:
            try:
                await self.page.goto(self.chat_url,wait_until='commit',timeout=self.ui_timeout*1000)
            except Exception as exc:
                if type(exc).__name__!='TimeoutError':raise
                # A document can already be usable even when a navigation wait expired.
                log.info('Закрепление: stage=CHAT_NAVIGATE ожидание навигации истекло; проверяется готовность чата')
        self.phase('CHAT_READY')
        deadline=asyncio.get_running_loop().time()+self.ui_timeout
        field=self.page.locator('[data-a-target="chat-input"], .chat-input__textarea')
        while True:
            if await self.visible(self.page.get_by_role('button',name=re.compile(r'^(Log In|Log in|Войти)$'))):
                raise UserError('В браузере нет входа в Twitch. Выполните python pin_login.py.')
            if await self.visible(field):
                self.check_channel()
                return
            if asyncio.get_running_loop().time()>=deadline:
                raise UserError('Чат не стал готов к работе. Проверьте видимый браузер с PIN_HEADLESS=0; отправки ещё не было.')
            await asyncio.sleep(.25)

    async def message_row(self, target):
        # The ID may belong to a child span; actions belong to the chat row.
        await target.evaluate("""(node,selector)=>{
          let row=node.closest(selector)||node;
          // Twitch may put the hover toolbar beside the inner message node,
          // inside an outer chat-line__message. Include that complete row.
          for(let parent=row.parentElement;parent;parent=parent.parentElement){
            if(!parent.matches(selector))continue;
            const otherRows=Array.from(parent.querySelectorAll(selector));
            if(otherRows.some(other=>!other.contains(node)&&!row.contains(other)))break;
            row=parent;
          }
          row.setAttribute('data-bot-pin-row','active');
        }""",self.row_selector)
        return self.page.locator('[data-bot-pin-row="active"]')

    def action_buttons(self, scope, name):
        if name is PIN:name=PIN_BUTTON
        buttons=scope.locator('button, [role="button"], [role="menuitem"]')
        labels=self.page.get_by_title(name).or_(self.page.get_by_label(name)).or_(
            self.page.locator('svg title').filter(has_text=name))
        return scope.get_by_role('button',name=name).or_(
            scope.get_by_title(name).and_(buttons)).or_(buttons.filter(has=labels))

    async def tooltip_pin_button(self, row):
        # Hover only controls inside the exact message row. Never click an
        # unidentified icon (it may delete/ban); require a pin label/tooltip.
        buttons=await self.visible(row.locator('button, [role="button"]'))
        matches=[]
        for button in buttons[:12]:
            if not await button.is_enabled():
                await self.record_button_labels(button)
                continue
            await button.hover()
            tooltips=self.page.locator('[role="tooltip"], [data-a-target="tw-tooltip"]')
            deadline=asyncio.get_running_loop().time()+1.2
            while True:
                labelled=await self.visible(self.action_buttons(row,PIN))
                if labelled:return labelled
                described=await button.get_attribute('aria-describedby')
                # Tooltip ownership must be established through aria-describedby
                # or a tooltip rendered inside this button's own wrapper.
                owned=[tip for tip in await self.visible(button.locator('[role="tooltip"], [data-a-target="tw-tooltip"]')) if PIN.fullmatch((await tip.inner_text()).strip())]
                for tip in await self.visible(tooltips):
                    tip_id=await tip.get_attribute('id')
                    linked=bool(tip_id and described and tip_id in described.split())
                    if linked and PIN.fullmatch((await tip.inner_text()).strip()):owned.append(tip)
                wrapper_texts=await button.evaluate("""node=>{
                  const wrapper=node.parentElement;
                  if(!wrapper||wrapper.querySelectorAll('button,[role="button"]').length!==1)return [];
                  return Array.from(wrapper.querySelectorAll('[role="tooltip"],[data-a-target="tw-tooltip"],.tw-tooltip'))
                    .filter(tip=>tip.getClientRects().length && getComputedStyle(tip).visibility!=='hidden')
                    .map(tip=>tip.textContent.trim());
                }""")
                if owned or any(PIN.fullmatch(text) for text in wrapper_texts):
                    matches.append(button)
                    break
                if asyncio.get_running_loop().time()>=deadline:break
                await asyncio.sleep(.1)
            await self.record_button_labels(button)
        if len(matches)>1:raise UserError('Несколько кнопок с подсказкой закрепления')
        return matches

    async def record_button_labels(self, button):
        # Fixed UI label fields only: no message body, HTML, URL or browser state.
        labels=await button.evaluate("""node=>({
          aria_label:(node.getAttribute('aria-label')||'').slice(0,160),
          title:(node.getAttribute('title')||'').slice(0,160),
          target:(node.getAttribute('data-a-target')||'').slice(0,100),
          enabled:!node.matches(':disabled,[aria-disabled="true"]'),
          icon_labels:Array.from(node.querySelectorAll('[title],[aria-label],svg title')).slice(0,6)
            .map(icon=>(icon.getAttribute('title')||icon.getAttribute('aria-label')||icon.textContent||'').slice(0,160)),
          visible_tooltips:Array.from(document.querySelectorAll('[role="tooltip"],[data-a-target="tw-tooltip"],.tw-tooltip')).filter(
            tip=>tip.getClientRects().length && getComputedStyle(tip).visibility!=='hidden').slice(0,6)
            .map(tip=>(tip.textContent||'').slice(0,160))
        })""")
        self.pin_ui.append(labels)

    async def find_message(self,message_id):
        selector=self.message_selector.format(id=message_id)
        deadline=asyncio.get_running_loop().time()+self.ui_timeout
        while True:
            direct=await self.visible(self.page.locator(selector))
            if len(direct)==1:return direct[0]
            if len(direct)>1:raise UserError('Несколько строк содержат ID сообщения; закрепление остановлено')
            await self.page.evaluate(FIND_ROWS,{'rows':self.row_selector,'pinned':self.pinned_selector,'id':message_id})
            rows=await self.visible(self.page.locator(f'[data-bot-pin-id="{message_id}"]'))
            if len(rows)==1:return rows[0]
            if len(rows)>1:raise UserError('Несколько строк соответствуют ID сообщения')
            if asyncio.get_running_loop().time()>=deadline:
                raise UserError('ID сообщения не найден в HTML или данных компонента строки Twitch')
            await asyncio.sleep(.25)

    async def pin_id(self,message_id):
        if not re.fullmatch(r'[A-Za-z0-9-]{1,100}',message_id):raise UserError('Неверный ID сообщения')
        self.phase('MESSAGE_LOOKUP')
        target=await self.find_message(message_id)
        await self.page.locator('[data-bot-pin-row]').evaluate_all("nodes=>nodes.forEach(node=>node.removeAttribute('data-bot-pin-row'))")
        row=await self.message_row(target)
        self.phase('PIN_ACTION')
        await row.hover()
        controls=self.action_buttons(row,PIN).or_(self.action_buttons(row,MORE))
        await self.wait_visible(controls,1.5)
        direct=await self.visible(self.action_buttons(row,PIN))
        # A labelled actions menu is immediately usable. Searching tooltips on
        # unrelated controls first can otherwise add over ten seconds per pin.
        more=await self.visible(self.action_buttons(row,MORE))
        if not direct and not (len(more)==1 and await more[0].is_enabled()):
            direct=await self.tooltip_pin_button(row)
        if len(direct)==1:
            self.phase('PIN_CLICK')
            await direct[0].click()
            self.phase('PIN_CLICKED')
        elif direct:
            raise UserError('Несколько кнопок закрепления')
        else:
            self.phase('PIN_MENU_OPEN')
            more=await self.visible(self.action_buttons(row,MORE))
            if len(more)==1:await more[0].click()
            elif more:raise UserError('Несколько меню сообщения')
            else:
                log.warning('Закрепление: button_labels=%s',json.dumps(self.pin_ui,ensure_ascii=False))
                raise UserError('Нет распознанной кнопки закрепления или меню сообщения; правая кнопка мыши не используется')
            menus=await self.wait_visible(self.page.locator(self.menu_selector),5)
            if len(menus)!=1:raise UserError('Меню сообщения не открылось однозначно')
            self.phase('PIN_MENU_ITEM')
            buttons=await self.wait_visible(menus[0].get_by_role('menuitem',name=PIN).or_(self.action_buttons(menus[0],PIN)),3)
            if not buttons:
                # Some layouts expose pin only as a tooltip-labelled toolbar
                # icon, even though the message also has an actions menu.
                await self.page.keyboard.press('Escape')
                await row.hover()
                buttons=await self.tooltip_pin_button(row)
            if len(buttons)!=1:raise UserError('Twitch не показал доступное закрепление. Проверьте права аккаунта и интерфейс.')
            self.phase('PIN_CLICK')
            await buttons[0].click()
            self.phase('PIN_CLICKED')
        await self.wait_for_pin(message_id)

    async def wait_for_pin(self, message_id):
        self.phase('PIN_CONFIRM')
        deadline=asyncio.get_running_loop().time()+VERIFY_SECONDS
        confirmed=False
        while asyncio.get_running_loop().time()<deadline:
            # The confirmation may arrive after a network delay. Monitor it
            # throughout verification instead of checking only the first second.
            dialogs=self.page.get_by_role('dialog').or_(self.page.get_by_role('alertdialog'))
            visible=await self.visible(dialogs)
            if visible and not confirmed:
                self.phase('PIN_CONFIRM')
                if len(visible)!=1:raise UserError('Неоднозначное подтверждение закрепления')
                confirm=await self.visible(self.action_buttons(visible[0],PIN))
                if len(confirm)!=1:raise UserError('Не найдено подтверждение закрепления')
                await confirm[0].click()
                confirmed=True
                log.info('Закрепление: подтверждение нажато')
            if self.stage!='PIN_VERIFY':self.phase('PIN_VERIFY')
            for pinned in await self.visible(self.page.locator(self.pinned_selector)):
                if await pinned.evaluate(MATCH_ID,message_id):
                    self.phase('PIN_DONE')
                    return
            await asyncio.sleep(.25)
        raise UserError('Twitch не подтвердил ID закреплённого сообщения')

    async def inspect_pin(self, message_id):
        if not re.fullmatch(r'[A-Za-z0-9-]{1,100}',message_id):raise UserError('Неверный ID сообщения')
        self.pin_ui=[]
        await self.start();await self.open_chat()
        self.phase('MESSAGE_LOOKUP')
        target=await self.find_message(message_id)
        await self.page.locator('[data-bot-pin-row]').evaluate_all("nodes=>nodes.forEach(node=>node.removeAttribute('data-bot-pin-row'))")
        row=await self.message_row(target)
        await row.hover()
        direct=await self.visible(self.action_buttons(row,PIN))
        if not direct:direct=await self.tooltip_pin_button(row)
        for button in direct:await self.record_button_labels(button)
        return {'recognized_pin_buttons':len(direct),'button_labels':self.pin_ui}

    async def diagnose(self):
        await self.start();await self.open_chat()
        # Counts and fixed flags only. No text, IDs, HTML, cookies or profile paths.
        return {'stage':self.stage,'headless':self.headless,'browser_channel':self.browser_channel or 'chromium',
                'chat_rows':await self.page.locator(self.row_selector).count(),
                'rows_with_html_id':await self.page.locator(self.row_selector).evaluate_all("rows=>rows.filter(row=>row.hasAttribute('data-id')||row.hasAttribute('data-message-id')).length"),
                'pinned_areas':await self.page.locator(self.pinned_selector).count()}

    async def send_and_pin(self,text):
        text=validate_text(text)
        if 'user:write:chat' not in self.api.bot_scopes:
            raise UserError('Для !закреп токену бота нужен scope user:write:chat. Обновите TWITCH_BOT_TOKEN и перезапустите бота.')
        async with self.lock:
            message_id=None
            self.pin_ui=[]
            try:
                self.phase('BROWSER_START')
                await self.start();await self.open_chat()
                self.phase('MESSAGE_SEND')
                message_id=await self.api.send_bot_message(text)
                await self.pin_id(message_id)
                return message_id
            except asyncio.CancelledError:raise
            except Exception as exc:
                hint=STAGE_HELP.get(self.stage,'Проверьте состояние чата перед повтором.')
                log.warning('Закрепление: stage=%s error=%s sent=%s; %s',self.stage,type(exc).__name__,bool(message_id),hint)
                if message_id:
                    raise UserError(f'Сообщение отправлено (ID {message_id}), но закрепление не подтверждено [stage={self.stage}]. {hint} Проверьте чат перед повтором.') from None
                if isinstance(exc,UserError):raise
                raise UserError(f'Операция не подтверждена [stage={self.stage}]. {hint}') from None
