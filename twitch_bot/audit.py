"""Persistent audit events for confirmed bot actions and failed API attempts.

The local password identifies a panel session, not a Twitch user. Never attribute
panel actions to the channel owner without Twitch OAuth proof.
"""
import json
from .automod import FILTERS

ACTIONS = {
    **{name: "Twitch AutoMod — " + label for name, (_, label) in FILTERS.items()},
    "закреп": "Закрепление сообщения",
    "доступкоманд": "Доступ модераторов и стримера к командам",
    "вкл": "Включение бота", "выкл": "Отключение бота",
    "казвкл": "Включение режима казино", "казвыкл": "Отключение режима казино",
    "ам": "Настройка Twitch AutoMod", "банс": "Изменение локального правила",
    "t": "Изменение названия стрима", "g": "Изменение категории",
    "mc": "Изменение категории", "rb": "Изменение категории",
    "cs": "Изменение категории", "j": "Изменение категории",
    "пулл": "Создание опроса", "эндпулл": "Завершение опроса",
    "пуллдел": "Удаление шаблона опроса",
    "предз": "Закрытие приёма ставок прогноза", "пред": "Создание прогноза", "предвин": "Выбор победителя прогноза",
    "эндпред": "Отмена прогноза", "преддел": "Удаление шаблона прогноза",
    "командаизм": "Редактирование команды", "команданастр": "Настройка команды",
    "командел": "Удаление пользовательской команды",
}
LOCAL_ACTIONS = {"доступкоманд", "вкл", "выкл", "казвкл", "казвыкл", "банс", "командел", "gamen",
                 "преддел", "пуллдел", "командаизм", "команданастр"}
# Keep old rows (and their notes) in SQLite, but exclude them from the journal.
HIDDEN_AUDIT_ACTIONS = (
    "Переключение команды", "Переключение всех встроенных команд",
    "Настройки новой команды", "Создание текстовой команды",
    "Создание команды категории", "Создание шаблона опроса", "Создание шаблона прогноза",
)
PANEL_ACTOR = "Панель управления"


def snapshot(service):
    """Local state only; never inspect config, authentication, or Twitch tokens."""
    return {
        "Состояние бота": service.enabled,
        "Команды для модераторов и стримера": service.staff_chat_enabled,
        "Режим казино": service.casino_enabled,
        **{"!" + row["name"]: {
            "Тип": row["kind"], "Текст / параметры": row["value"],
            "Включена": row["enabled"], "Свой ответ": row["response"], "Настройки": row["options"],
        } for row in service.store.list_commands()},
        "Локальные правила": service.store.rules(),
        "Удаление сообщений": service.store.deletion_phrases(),
    }


def diff(before, after):
    return {
        key: {"Было": before.get(key), "Стало": after.get(key)}
        for key in sorted(before.keys() | after.keys())
        if before.get(key) != after.get(key)
    }


def encode_details(details):
    return json.dumps(details, ensure_ascii=False)
