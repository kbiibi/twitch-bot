"""Chat command definitions: parse options without touching the template body."""
import re
import shlex
from .errors import InputError

KEYS = {
    'доступ':'user_level', 'access':'user_level', 'тип':'response_type',
    'задержка':'global_cooldown', 'зритель':'user_cooldown', 'алиасы':'aliases',
    'стрим':'stream_status', 'название':'title_keywords', 'ключи':'keywords',
    'ответ':'success_response',
    **{key:key for key in ('user_level','response_type','global_cooldown','user_cooldown',
                          'aliases','stream_status','title_keywords','keywords','regex','success_response')},
}
VALUES = {
    'user_level':{'все':'everyone','подписчики':'subscriber','вип':'vip',
                  'модераторы':'moderator','модератор':'moderator','стример':'broadcaster','владелец':'broadcaster'},
    'response_type':{'сообщение':'say','действие':'action','команда':'command','модерация':'moderation','закреп':'pin'},
    'stream_status':{'всегда':'both','оба':'both','онлайн':'online','офлайн':'offline'},
}


def settings(text):
    try:tokens=shlex.split(text)
    except ValueError:raise InputError('Проверьте кавычки параметров') from None
    if not tokens:raise InputError('Укажите параметры ключ=значение')
    options={}
    for token in tokens:
        key,separator,value=token.removeprefix('--').partition('=')
        key=KEYS.get(key.casefold())
        if not separator or key is None or key in options:
            raise InputError('Неизвестный или повторный параметр команды')
        if key in ('global_cooldown','user_cooldown'):
            if not re.fullmatch(r'[0-9]{1,5}',value):raise InputError('Задержка: целое число секунд')
            value=int(value)
        elif key in ('aliases','keywords'):
            value=[part.strip() for part in value.split(',' if key=='aliases' else '|') if part.strip()]
        elif key in VALUES:
            value=VALUES[key].get(value.casefold(),value.casefold())
        options[key]=value
    return options


def separator_position(text):
    quote=None;escaped=False
    for index,char in enumerate(text):
        if escaped:escaped=False;continue
        if char=='\\' and quote!="'":escaped=True;continue
        if quote:
            if char==quote:quote=None
            continue
        if char in ('"',"'"):quote=char;continue
        if text.startswith('--',index) and (index==0 or text[index-1].isspace()) and (index+2==len(text) or text[index+2].isspace()):
            return index
    raise InputError('Отделите параметры от текста символами --')


def definition(arguments):
    parts=arguments.split(maxsplit=1)
    if len(parts)!=2:raise InputError('Укажите !имя и текст команды')
    name,body=parts
    options={}
    if body.startswith('--'):
        separator=separator_position(body)
        header=body[:separator].strip()
        options=settings(header) if header else {}
        body=body[separator+2:].strip()
    if not body or len(body)>450 or '\x00' in body:raise InputError('Текст команды: 1–450 символов')
    return name,body,options
