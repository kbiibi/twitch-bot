"""Bounded command templates. No Python eval, shell or remote URL execution."""
import ast
import math
import logging
import operator
import random
import re
import shlex
from urllib.parse import quote, quote_plus
from .errors import InputError

DEFAULT_OPTIONS = {'user_level':'moderator','response_type':'say','global_cooldown':0,
                   'user_cooldown':0,'aliases':[],'stream_status':'both','title_keywords':'',
                   'keywords':[], 'regex':'', 'success_response':''}
LEVELS = {'everyone':0,'subscriber':1,'vip':2,'moderator':3,'broadcaster':4}


def validate_options(options, kind, *, public_builtin=False):
    if not isinstance(options,dict) or set(options)-set(DEFAULT_OPTIONS):
        raise InputError('Неизвестные настройки команды')
    result={**DEFAULT_OPTIONS,**options}
    if not isinstance(result['user_level'],str) or result['user_level'] not in LEVELS or not isinstance(result['response_type'],str) or result['response_type'] not in {'say','action','command','moderation','pin'}:
        raise InputError('Неверная роль или тип ответа')
    if kind != 'text' and (result['response_type'] != 'say' or
                           (not public_builtin and LEVELS[result['user_level']] < 3)):
        raise InputError('Действия канала доступны только модераторам и стримеру')
    if result['response_type'] in {'moderation','pin'} and LEVELS[result['user_level']]<3:
        raise InputError('Модерация и закрепление доступны только модераторам и стримеру')
    for key in ('global_cooldown','user_cooldown'):
        if type(result[key]) is not int or not 0<=result[key]<=86400:
            raise InputError('Задержка: целое число от 0 до 86400 секунд')
    aliases=result['aliases']
    if not isinstance(aliases,list) or len(aliases)>20 or any(not isinstance(v,str) for v in aliases):
        raise InputError('До 20 псевдонимов')
    from .custom_commands import command_name
    result['aliases']=list(dict.fromkeys(command_name('!'+v.lstrip('!')) for v in aliases))
    if not isinstance(result['stream_status'],str) or result['stream_status'] not in {'online','offline','both'}:
        raise InputError('Неверное состояние стрима')
    if not isinstance(result['title_keywords'],str) or len(result['title_keywords'])>200:
        raise InputError('Ключевые слова названия: до 200 символов')
    if not isinstance(result['keywords'],list) or len(result['keywords'])>20 or any(not isinstance(v,str) or not 1<=len(v.strip())<=100 for v in result['keywords']):
        raise InputError('До 20 ключевых слов длиной 1–100 символов')
    result['keywords']=list(dict.fromkeys(v.strip() for v in result['keywords']))
    if not isinstance(result['success_response'],str) or len(result['success_response'])>450 or '\x00' in result['success_response']:
        raise InputError('Ответ после выполнения: до 450 символов')
    validate_template(result['success_response'])
    result['title_keywords']=' | '.join(word.strip() for word in result['title_keywords'].split('|') if word.strip())
    pattern=result['regex']
    if not isinstance(pattern,str) or len(pattern)>300:raise InputError('RegEx: до 300 символов')
    if pattern:
        import regex
        try:regex.compile(pattern,regex.IGNORECASE)
        except (regex.error,RecursionError):raise InputError('Некорректное регулярное выражение') from None
    if (result['keywords'] or pattern) and (kind!='text' or result['response_type'] not in {'say','action'}):
        raise InputError('Ключевые слова и RegEx доступны только для текстовых ответов')
    return result


def matches_message(options, content):
    if any(keyword.casefold() in content.casefold() for keyword in options['keywords']):return True
    if options['regex']:
        import regex
        try:return bool(regex.search(options['regex'],content,regex.IGNORECASE,timeout=0.01))
        except (TimeoutError,regex.error,RecursionError):return False
    return False


class CommandResult(list):
    """A confirmed operation may intentionally produce no chat reply."""
    confirmed = True


class PrivateResult(CommandResult):
    """Visible to the panel and audit log, never sent to Twitch chat."""
    private = True


class ActionReply(str):
    """A trusted /me envelope; ordinary text can never become a slash command."""


def calculate(expression):
    if len(expression)>150:raise InputError('Слишком длинное вычисление')
    operations={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
                ast.Div:operator.truediv,ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod,ast.Pow:operator.pow}
    def visit(node,depth=0):
        if depth>15:raise ValueError()
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):value=node.value
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            value=visit(node.operand,depth+1)*(-1 if isinstance(node.op,ast.USub) else 1)
        elif isinstance(node,ast.BinOp) and type(node.op) in operations:
            left,right=visit(node.left,depth+1),visit(node.right,depth+1)
            if isinstance(node.op,ast.Pow) and abs(right)>10:raise ValueError()
            value=operations[type(node.op)](left,right)
        else:raise ValueError()
        if not math.isfinite(value) or abs(value)>10**12:raise ValueError()
        return value
    try:
        value=visit(ast.parse(expression,mode='eval').body)
        return str(int(value)) if value==int(value) else str(round(value,8))
    except (ValueError,TypeError,SyntaxError,ArithmeticError,RecursionError):
        raise InputError('Некорректное вычисление') from None


def template_segments(text, depth=0):
    """Separate source expressions before substituting any untrusted chat text."""
    if depth>10 or len(text)>4000:raise InputError('Слишком сложный шаблон')
    def closing(start, nesting):
        if nesting>10:raise InputError('Слишком глубокая вложенность')
        token=text[start+2:].split(' ',1)[0].split(')',1)[0]
        quoted=None;parens=0;index=start+2
        while index<len(text):
            char=text[index]
            if text.startswith('$(',index):
                index=closing(index,nesting+1)+1
                continue
            if token=='if':
                if char=='\\' and quoted:
                    index+=2;continue
                if char in ('"',"'"):
                    if quoted==char:quoted=None
                    elif quoted is None:quoted=char
            if quoted is None:
                if char=='(':parens+=1
                elif char==')':
                    if not parens:return index
                    parens-=1
            index+=1
        raise InputError('Незакрытая переменная $(...)')
    cursor=0;expressions=0
    while True:
        start=text.find('$(',cursor)
        if start<0:
            yield text[cursor:];return
        end=closing(start,depth)
        # $$ escapes a complete expression, including its nested variables.
        if start>cursor and text[start-1]=='$':
            yield text[cursor:start-1]+text[start:end+1]
        else:
            yield text[cursor:start]
            expressions+=1
            if expressions>60:raise InputError('Слишком много переменных')
            token,_,args=text[start+2:end].partition(' ')
            yield token,args
        cursor=end+1


def condition_parts(args):
    try:pieces=shlex.split(args)
    except ValueError:pieces=[]
    if len(pieces)!=5 or pieces[1] not in {'==','!=','<','>','<=','>='}:
        raise InputError('Условие: $(if "a" == "b" "да" "нет")')
    return pieces


def random_phrases(text):
    """Split a source-only phrase list; quoted commas belong to a single choice."""
    def has_marker(source, depth=0):
        # Consume the entire prefix before accepting a delimiter: it may sit
        # inside a later expression, after an already-seen $(random).
        for segment in list(template_segments(source, depth)):
            if isinstance(segment, str):continue
            token, args = segment
            if token == 'random' and not args.strip():return True
            if has_marker(args, depth+1):return True
        return False

    if not re.search(r'\$\(random\s*\)', text):return text, None
    for separator in re.finditer(r'(?<!\S)--(?=\s|$)', text):
        source = text[:separator.start()].rstrip()
        try:marker = has_marker(source)
        except InputError:continue  # A -- inside an expression is not a list delimiter.
        if not marker:continue
        remaining = text[separator.end():].strip()
        choices = []
        while remaining:
            quote_char = remaining[0]
            if quote_char not in {'"', "'"}:raise InputError('Варианты $(random): "фраза", "другая фраза"')
            value = []; index = 1
            while index < len(remaining) and remaining[index] != quote_char:
                char = remaining[index]
                if char == '\\' and index+1 < len(remaining) and remaining[index+1] in {quote_char, '\\'}:
                    index += 1;char = remaining[index]
                value.append(char);index += 1
            if index == len(remaining):raise InputError('Незакрытые кавычки вариантов $(random)')
            value = ''.join(value)
            if not value.strip() or len(value)>450 or any(ord(char)<32 for char in value):
                raise InputError('Случайная фраза: 1–450 символов в одной строке')
            choices.append(value)
            if len(choices)>50:raise InputError('До 50 случайных фраз')
            remaining = remaining[index+1:].strip()
            if not remaining:break
            if not remaining.startswith(','):raise InputError('Разделяйте варианты $(random) запятыми')
            remaining = remaining[1:].strip()
            if not remaining:raise InputError('Укажите фразу после запятой')
        if not choices:raise InputError('Добавьте варианты после $(random) --')
        return source, choices
    return text, None


def validate_template(text, depth=0, *, phrase_choices=None):
    if depth==0:text,phrase_choices=random_phrases(text)
    allowed={'user','sender','touser','target','args','query','channel','userid','provider','msgid',
             'game','title','math','random','randomnumber','random.number','randompick','random.pick',
             'numbergame','count','getcount','queryescape','pathescape','if'}
    for segment in template_segments(text,depth):
        if isinstance(segment,str):continue
        token,args=segment
        if token not in allowed and not re.fullmatch(r'[1-9][0-9]?(?::|=.*)?',token):
            raise InputError('Неизвестная переменная: $('+token+')')
        if token=='random' and not args.strip() and not phrase_choices:
            raise InputError('Добавьте варианты: $(random) -- "фраза", "другая фраза"')
        if token=='if':
            for part in condition_parts(args):
                validate_template(part,depth+1,phrase_choices=phrase_choices)
        else:validate_template(args,depth+1,phrase_choices=phrase_choices)


def number_game_bounds(args):
    try:lower,upper=map(int,args.split())
    except ValueError:raise InputError('Игра: $(numbergame 1 100)') from None
    if not -10**9<=lower<upper<=10**9:raise InputError('Неверные границы игры')
    return lower,upper


def initial_number_game(text, previous=None):
    # Only an unconditional game with literal bounds can start at save time.
    # Dynamic/conditional games start when their branch is actually executed.
    text,_=random_phrases(text)
    expressions=[segment for segment in template_segments(text) if isinstance(segment,tuple)]
    if any('$(numbergame' in args for _,args in expressions):return None
    games=[args for token,args in expressions if token=='numbergame']
    if len(games)!=1 or '$(' in games[0]:return None
    lower,upper=number_game_bounds(games[0])
    if previous and (previous['lower'],previous['upper'])==(lower,upper):return None
    return {'lower':lower,'upper':upper,'secret':random.randint(lower,upper),'attempts':0}


def has_number_game(text):
    text,_=random_phrases(text)
    return any(token == 'numbergame' or has_number_game(args)
               for segment in template_segments(text) if isinstance(segment, tuple)
               for token, args in [segment])


def log_number_game(name, state):
    logging.getLogger('twitch_bot.games').info('Игра !%s: загаданное число %s (от %s до %s)',
        name,state['secret'],state['lower'],state['upper'])


def number_game_guess(state, guess, actor, actor_id):
    """A single round ends permanently on its first correct guess."""
    state = dict(state)
    if state.get('finished'):
        return state, f"Игра завершена. Победитель — {state.get('winner', 'зритель')}! Число: {state['secret']}."
    if not state['lower'] <= guess <= state['upper']:
        raise InputError('Число вне диапазона игры')
    state['attempts'] += 1
    if guess == state['secret']:
        state.update(finished=True, winner=actor, winner_id=actor_id)
        reply = f"Победитель — {actor}! Верно, это {guess}. Попыток: {state['attempts']}. Игра завершена."
    else:
        reply = 'загаданное число ' + ('больше.' if guess < state['secret'] else 'меньше.')
    return state, reply


class Template:
    def __init__(self, service, name, arguments, actor, actor_id, *, message_id=''):
        self.service,self.name,self.arguments,self.actor,self.actor_id=service,name,arguments,actor,actor_id
        self.message_id=message_id
        self.info=None
        self.counts={}
        self.expansions=0
        self.game=None
        self.game_reply=None
        self.new_game_round=False
        self.phrase_choices=None

    async def channel_info(self):
        if self.info is None:
            api=self.service.events
            if api is None:raise InputError('Для переменных стрима нужен Twitch API')
            result=await api.request('GET','/channels',params={'broadcaster_id':await api.channel()})
            self.info=next(iter(result.get('data',[])),{})
        return self.info

    async def render(self,text,depth=0):
        if depth==0:text,self.phrase_choices=random_phrases(text)
        output=[]
        for segment in template_segments(text,depth):
            if isinstance(segment,str):
                output.append(segment);continue
            token,args=segment
            self.expansions+=1
            if self.expansions>60:raise InputError('Слишком много переменных')
            # Branches contain plain text or nested variables, selected before expansion.
            if token=='if':
                pieces=condition_parts(args)
                left,right=await self.render(pieces[0],depth+1),await self.render(pieces[2],depth+1)
                try:left,right=float(left),float(right)
                except ValueError:pass
                try:condition={'==':operator.eq,'!=':operator.ne,'<':operator.lt,'>':operator.gt,'<=':operator.le,'>=':operator.ge}[pieces[1]](left,right)
                except TypeError:condition=False
                value=await self.render(pieces[3] if condition else pieces[4],depth+1)
            else:
                args=await self.render(args,depth+1)
                value=await self.variable(token,args)
            output.append(str(value))
        result=''.join(output)
        if len(result)>4000:raise InputError('Ответ слишком длинный')
        return result

    async def variable(self,token,args):
        words=self.arguments.split()
        default=re.fullmatch(r'([1-9][0-9]?)=(.*)',token+(' '+args if args else ''))
        if default:
            index=int(default[1])-1
            return words[index] if index<len(words) else default[2]
        if token in {'user','sender'}:return self.actor
        if token in {'touser','target'}:return words[0].lstrip('@') if words else self.actor
        if token in {'args','query','1:'}:return self.arguments
        if re.fullmatch(r'[1-9][0-9]?:?',token):
            index=int(token.rstrip(':'))-1
            return ' '.join(words[index:]) if token.endswith(':') else (words[index] if index<len(words) else '')
        if token=='channel':return self.service.channel_name
        if token=='userid':return self.actor_id
        if token=='provider':return 'Twitch'
        if token=='msgid':return self.message_id
        if token in {'game','title'}:return (await self.channel_info()).get('game_name' if token=='game' else 'title','')
        if token=='math':return calculate(args)
        if token in {'random','randomnumber','random.number'}:
            if token=='random' and not args.strip() and self.phrase_choices:
                return random.choice(self.phrase_choices)
            if re.fullmatch(r'[0-9]+-[0-9]+',args):args=args.replace('-', ' ')
            try:lower,upper=map(int,args.split())
            except ValueError:raise InputError('Случайное число: $(random 1 100)') from None
            if not -10**9<=lower<=upper<=10**9:raise InputError('Неверные границы случайного числа')
            return random.randint(lower,upper)
        if token in {'randompick','random.pick'}:
            choices=args.split('|')
            return random.choice(choices).strip()
        if token=='numbergame':
            if self.game_reply is not None:return self.game_reply
            lower,upper=number_game_bounds(args)
            state=self.service.store.game_state(self.name)
            if not state or (state['lower'],state['upper'])!=(lower,upper):
                state={'lower':lower,'upper':upper,'secret':random.randint(lower,upper),'attempts':0}
                self.new_game_round=True
            else:state=dict(state)
            if state.get('finished'):
                reply=f"Игра завершена. Победитель — {state.get('winner', 'зритель')}! Число: {state['secret']}."
            elif not self.arguments:
                reply=f'угадай число от {lower} до {upper}: напиши число в чат без команды.'
            else:
                if not re.fullmatch(r'-?[0-9]{1,10}',self.arguments):raise InputError('Укажите одно целое число')
                guess=int(self.arguments)
                if not lower<=guess<=upper:raise InputError('Число вне диапазона игры')
                state,reply=number_game_guess(state,guess,self.actor,self.actor_id)
            self.game,self.game_reply=state,reply
            return reply
        if token in {'count','getcount'}:
            name=args.lstrip('!') or self.name
            if not re.fullmatch(r'[\w-]{1,25}',name):raise InputError('Неверное имя счётчика')
            if token=='getcount':return self.counts[name] if name in self.counts else self.service.store.counter(name)
            if name!=self.name:raise InputError('Увеличивать можно только счётчик этой команды; для чтения другого используйте getcount')
            if name not in self.counts:self.counts[name]=self.service.store.counter(name)+1
            return self.counts[name]
        if token in {'queryescape','pathescape'}:return (quote_plus if token=='queryescape' else lambda s:quote(s,safe=''))(args)
        raise InputError('Неизвестная переменная: $('+token+')')
