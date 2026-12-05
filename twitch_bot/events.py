"""Input validation for official Twitch events."""
import shlex
import re
from .errors import InputError
from .custom_commands import command_name



def parts(text):
    try:
        return [part.strip() for part in text.split("|")] if "|" in text else shlex.split(text)
    except ValueError:
        raise InputError("Проверьте кавычки. Формат: Название | Вариант 1 | Вариант 2") from None

def validate_choices(parts, *, prediction=False):
    if not 3 <= len(parts) <= 6 or any(not part for part in parts):
        raise InputError("Нужно название и 2–5 вариантов: Название | Вариант 1 | Вариант 2")
    title, *outcomes = parts
    limit = 45 if prediction else 60
    if len(title) > limit or any(len(value) > 25 for value in outcomes):
        raise InputError(f"Название — до {limit} символов, каждый вариант — до 25")
    if len({value.casefold() for value in outcomes}) != len(outcomes):
        raise InputError("Варианты должны отличаться")
    return title, outcomes


def choices(text, *, prediction=False):
    return validate_choices(parts(text), prediction=prediction)


def duration_seconds(value, *, prediction=False):
    minimum = 30 if prediction else 15
    if type(value) is not int or not minimum <= value <= 1800:
        raise InputError(f'Время: от {minimum} до 1800 секунд. Например: 30с, 5м или 10m.')
    return value


def event_definition(text, *, prediction=False):
    values = parts(text)
    duration = 120 if prediction else 60
    # A unit distinguishes the duration from numeric answer choices (1, 2, ...).
    pattern = r'([0-9]{1,9})(с|s|сек|м|m|мин)'
    if values:
        tail = values[-1].rsplit(maxsplit=1) if '|' in text else [values[-1]]
        match = re.fullmatch(pattern, tail[-1], flags=re.IGNORECASE) if tail else None
        if match:
            duration = int(match[1]) * (60 if match[2].casefold() in {'м', 'm', 'мин'} else 1)
            if len(tail) == 2:
                values[-1] = tail[0]
            else:
                values.pop()
    duration_seconds(duration, prediction=prediction)
    if not prediction and '|' not in text and not any(quote in text for quote in ('"', "'")) and len(values) >= 3:
        # A plain poll has two one-word choices. Its title may contain spaces;
        # more choices or multiword choices use explicit pipes/quotes.
        values = [' '.join(values[:-2]), *values[-2:]]
    title, outcomes = validate_choices(values, prediction=prediction)
    return title, outcomes, duration


def prediction_template(arguments):
    return saved_event_template(arguments, prediction=True)


def poll_template(arguments):
    return saved_event_template(arguments, prediction=False)


def saved_event_template(arguments, *, prediction):
    parts = arguments.split(maxsplit=1)
    if len(parts) != 2:
        command = 'предадд' if prediction else 'пулладд'
        raise InputError(f'Формат: !{command} !имя Название | Да | Нет или !{command} !имя "Да" "Нет"')
    name = command_name(parts[0])
    definition = parts[1]
    if "|" not in definition:
        # The title is the command name in the short form. Quote it explicitly
        # so plain-poll parsing cannot absorb extra answer choices into it.
        definition = '"' + name + '" ' + definition
    title, outcomes, duration = event_definition(definition, prediction=prediction)
    return name, title, outcomes, duration
