"""Original reading guides bundled with the bot; no external book downloads."""
from functools import lru_cache
import json
import math
from pathlib import Path


@lru_cache(maxsize=1)
def books():
    return json.loads(Path(__file__).with_name("library.json").read_text(encoding="utf-8"))


def metadata(book):
    words = sum(len(" ".join(chapter["paragraphs"]).split()) for chapter in book["chapters"])
    return {key: book[key] for key in ("id", "title", "category", "era", "summary")} | {
        "chapters_count": len(book["chapters"]), "minutes": max(1, math.ceil(words / 160)),
        "words": words, "revision": book.get("revision", 1),
    }


def catalogue():
    return [metadata(book) for book in books()]


def find_book(book_id):
    return next((metadata(book) | {"chapters": book["chapters"]} for book in books() if book["id"] == book_id), None)
