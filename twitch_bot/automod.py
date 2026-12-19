"""AutoMod command registry and validation of Helix settings."""
from .errors import UserError

HELIX_FILTERS = {
    "амагр": ("aggression", "Агрессия"),
    "аминв": ("disability", "Дискриминация по инвалидности"),
    "амизд": ("bullying", "Издевательства"),
    "амгендерн": ("sexuality_sex_or_gender", "Ориентация, пол и гендер"),
    "амшов": ("misogyny", "Шовинизм в отношении женщин"),
    "амраса": ("race_ethnicity_or_religion", "Раса, этническая принадлежность и религия"),
    "аммат": ("swearing", "Ненормативная лексика"),
    "амсекс": ("sex_based_terms", "Лексика сексуального характера"),
}
GQL_FILTERS = {
    "амумн": ("smartDetectionLevel", "Умное обнаружение"),
    "амдом": ("sexualHarassmentLevel", "Сексуальные домогательства"),
}
FILTERS = {**HELIX_FILTERS, **GQL_FILTERS}
HELIX_FIELDS = tuple(field for field, _ in HELIX_FILTERS.values())
GQL_FIELDS = tuple(field for field, _ in GQL_FILTERS.values())


def levels(response):
    rows = response.get("data") if isinstance(response, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise UserError("Twitch не вернул настройки AutoMod")
    values = {field: rows[0].get(field) for field in HELIX_FIELDS}
    if any(type(value) is not int or not 0 <= value <= 4 for value in values.values()):
        raise UserError("Twitch не подтвердил уровни всех фильтров AutoMod")
    return values
