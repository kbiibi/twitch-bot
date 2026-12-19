"""The individual AutoMod settings that Helix accepts together in a PUT."""
from .errors import UserError

FILTERS = {
    "амагр": ("aggression", "Агрессия"),
    "аминв": ("disability", "Дискриминация по инвалидности"),
    "амизд": ("bullying", "Издевательства"),
    "амгендерн": ("sexuality_sex_or_gender", "Ориентация, пол и гендер"),
    "амшов": ("misogyny", "Шовинизм в отношении женщин"),
    "амраса": ("race_ethnicity_or_religion", "Раса, этническая принадлежность и религия"),
    "аммат": ("swearing", "Ненормативная лексика"),
    "амсекс": ("sex_based_terms", "Лексика сексуального характера"),
}
FIELDS = tuple(field for field, _ in FILTERS.values())


def levels(response):
    rows = response.get("data") if isinstance(response, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise UserError("Twitch не вернул настройки AutoMod")
    values = {field: rows[0].get(field) for field in FIELDS}
    if any(type(value) is not int or not 0 <= value <= 4 for value in values.values()):
        raise UserError("Twitch не подтвердил уровни всех фильтров AutoMod")
    return values
