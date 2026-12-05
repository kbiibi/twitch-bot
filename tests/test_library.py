import pytest
from aiohttp.test_utils import TestClient, TestServer

from twitch_bot.custom_commands import CommandStore
from twitch_bot.library import books, catalogue, find_book
from twitch_bot.service import CommandService
from twitch_bot.web import create_app


def test_library_has_real_distinct_reading_content_and_complete_season_coverage():
    collection = books()
    assert len(collection) == 57
    assert len({book["id"] for book in collection}) == 57
    assert sum(book["category"] == "moderation" for book in collection) == 1
    assert sum(book["category"] == "mlp" for book in collection) == 56
    assert {f"Сезон {number}" for number in range(1,10)} <= {book["era"] for book in collection}
    assert {"Фильм 2017", "Эпилог", "Герои", "Equestria Girls"} <= {book["era"] for book in collection}
    content = []
    for book in collection:
        assert len(book["chapters"]) >= 3
        text = " ".join(paragraph for chapter in book["chapters"] for paragraph in chapter["paragraphs"])
        assert len(text.split()) >= 2400
        assert all(chapter["title"] and chapter["paragraphs"] for chapter in book["chapters"])
        content.append(text)
    assert len(set(content)) == 57
    assert len(find_book("moderation-handbook")["chapters"]) == 17


def test_catalogue_contains_metadata_only_and_unknown_books_are_not_fabricated():
    index = catalogue()
    assert all("chapters" not in book and book["minutes"] >= 1 for book in index)
    assert find_book("missing") is None
    assert find_book("../.env") is None
    assert find_book(index[0]["id"])["title"] == index[0]["title"]


async def test_library_routes_are_authenticated_and_return_complete_book(tmp_path):
    with CommandStore(tmp_path / "bot.sqlite3") as store:
        async with TestClient(TestServer(create_app(CommandService(store=store), "streamer", "secret"))) as client:
            assert (await client.get("/api/library")).status == 401
            assert (await client.get("/api/library/moderation-handbook")).status == 401
            await client.post("/api/login", json={"password":"secret"})
            response = await client.get("/api/library")
            assert response.status == 200
            assert len((await response.json())["books"]) == 57
            response = await client.get("/api/library/moderation-handbook")
            assert response.status == 200
            book = await response.json()
            assert len(book["chapters"]) == 17 and book["chapters"][0]["paragraphs"]
            assert (await client.get("/api/library/unknown-book")).status == 404
            assert (await client.get("/assets/library.json")).status == 404
            for asset in ("twilight.css", "library.js", "twilight-peek.webp", "twilight-reading.webp"):
                assert (await client.get("/assets/" + asset)).status == 200


def test_extended_books_have_real_reading_length_and_no_context_imports():
    import math
    for book in books():
        paragraphs = [p for chapter in book["chapters"] for p in chapter["paragraphs"]]
        words = sum(len(p.split()) for p in paragraphs)
        info = find_book(book["id"])
        assert 2400 <= words <= 3200, (book["id"], words)
        assert info["words"] == words
        assert info["minutes"] == math.ceil(words / 160)
        assert 15 <= info["minutes"] <= 20
        assert info["revision"] == 3
        assert len(paragraphs) == len(set(paragraphs))
        for chapter in book["chapters"]:
            assert "Сюжетный контекст" not in chapter["title"]
            assert "source_ids" not in chapter
            assert all(not p.startswith("Из книги «") for p in chapter["paragraphs"])
        if book["category"] == "mlp":
            assert [c["title"] for c in book["chapters"][:3]] == ["История","Поворот","Почему это важно"]
            assert len(book["chapters"]) > 3
