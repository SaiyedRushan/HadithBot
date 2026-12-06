"""What the Discord daily broadcast sends, end to end, against a stub channel.

Written before the batch logic moved into daily.py and kept after, so the move
is shown not to change a single message. The database functions are replaced
in every module that holds a reference to them (bot, and daily once it exists).
"""

import asyncio
import logging
import re
from types import SimpleNamespace

import pytest

import bot as bot_module
from bot import HadithBot
from quran import Ayah
from utils import DIVIDER, Name

try:
    import daily as daily_module
except ImportError:  # before the refactor
    daily_module = None


class FakeChannel:
    def __init__(self):
        self.sent = []
        self.name = "daily-hadith"
        self.guild = None

    async def send(self, content, view=None, allowed_mentions=None):
        self.sent.append(SimpleNamespace(content=content, view=view))


def make_name(number: int) -> Name:
    return Name(
        number=number,
        name="الرحمن",
        transliteration=f"Name {number}",
        found="Quran 1:1",
        en={"meaning": f"Meaning {number}", "desc": "desc"},
        fr={"meaning": "m", "desc": "d"},
    )


def make_hadith(book: int, chapter: int, id_in_book: int) -> dict:
    return {
        "id": book * 1000 + id_in_book,
        "id_in_book": id_in_book,
        "book_id": book,
        "chapter_id": chapter,
        "english_narrator": "Narrated Abu Hurairah:",
        "english_text": f"Hadith {book}/{chapter}/{id_in_book}.",
        "chapters": {"english": f"Chapter {chapter}"},
        "books_metadata": {"english_title": f"Book {book}"},
    }


AYAH = Ayah(
    surah=2,
    number=255,
    surah_name="Al-Baqara",
    surah_meaning="The Cow",
    arabic="ٱللَّهُ لَآ إِلَٰهَ إِلَّا هُوَ",
    english="Allah - there is no deity except Him, the Ever-Living.",
)


class StubBot:
    """The real broadcast methods on an object with no Discord connection."""

    run_daily_broadcast = HadithBot.run_daily_broadcast
    get_names = HadithBot.get_names
    send_formatted_name = HadithBot.send_formatted_name
    send_formatted_hadith = HadithBot.send_formatted_hadith
    send_new_book_message = HadithBot.send_new_book_message
    send_new_chapter_message = HadithBot.send_new_chapter_message
    send_ayah = HadithBot.send_ayah

    def __init__(self, channel, ayah=None):
        self.names = [make_name(n) for n in range(1, 100)]
        self.logger = logging.getLogger("test")
        self._channel = channel

        async def for_day(day):
            return ayah

        self.daily_ayah = SimpleNamespace(for_day=for_day)

    def get_channel(self, channel_id):
        return self._channel

    async def post_name_match(self, *args):
        raise AssertionError("name match is off in these tests")

    async def alert_delivery_failure(self, *args):
        return False

    async def _channel_was_deleted(self, channel_id):
        return False


def patch(monkeypatch, name, fn):
    for module in (bot_module, daily_module):
        if module is not None and hasattr(module, name):
            monkeypatch.setattr(module, name, fn)


@pytest.fixture
def broadcast(monkeypatch):
    """Run one broadcast for a single channel row; returns (sent, saves, delivered)."""

    def run(row, batch, ayah=None):
        saves = []
        patch(monkeypatch, "get_channels", lambda: [row])
        patch(monkeypatch, "load_custom_limits", lambda *a, **k: {})
        patch(monkeypatch, "update_for", lambda day: None)
        patch(monkeypatch, "name_match_on", lambda row: False)
        patch(monkeypatch, "find_valid_hadith_position", lambda h, b, c: (h, b, c))
        patch(monkeypatch, "get_next_hadiths", lambda *a, **k: batch)
        patch(monkeypatch, "save_channel_state", lambda *a, **k: saves.append((a, k)))
        channel = FakeChannel()
        stub = StubBot(channel, ayah)
        delivered = asyncio.run(stub.run_daily_broadcast())
        return channel.sent, saves, delivered

    return run


def row(**overrides) -> dict:
    base = {
        "channel_id": "123",
        "last_hadith_no": 5,
        "last_name_no": 10,
        "last_book_id": 1,
        "last_chapter_id": 1,
        "hadiths_per_day": 2,
        "names_per_day": 1,
        "ayah_enabled": False,
    }
    base.update(overrides)
    return base


def kinds(sent) -> list[str]:
    """Each message reduced to what it is, so the order can be compared."""
    out = []
    for m in sent:
        body = m.content.removeprefix(DIVIDER + "\n")
        divider = "|" if m.content.startswith(DIVIDER) else ""
        if body.startswith("# Assalamu"):
            out.append("greeting")
        elif body.startswith("### 📗"):
            out.append(divider + "verse")
        elif body.startswith("### ✨"):
            out.append(divider + "name:" + re.search(r"\((\d+)\)", body).group(1))
        elif body.startswith("# 📖 We are now starting a new book"):
            out.append(divider + "book-banner")
        elif body.startswith("# 📖 We are now starting a new chapter"):
            out.append(divider + "chapter-banner")
        elif body.startswith("### 📖"):
            out.append(divider + "hadith-heading")
        else:
            out.append(divider + "text" + ("+buttons" if m.view else ""))
    return out


def test_two_hadiths_in_the_same_chapter(broadcast):
    sent, saves, delivered = broadcast(row(), [make_hadith(1, 1, 5), make_hadith(1, 1, 6)])
    assert kinds(sent) == [
        "greeting",
        "name:10",
        "|hadith-heading",
        "text+buttons",
        "|hadith-heading",
        "text+buttons",
    ]
    assert delivered == 1
    (args, kwargs), = saves
    assert args == ("123", 7, 11, 1, 1)
    assert kwargs["mark_sent"] is True


def test_crossing_into_a_new_chapter_announces_it(broadcast):
    sent, saves, _ = broadcast(row(), [make_hadith(1, 1, 5), make_hadith(1, 2, 6)])
    assert kinds(sent) == [
        "greeting",
        "name:10",
        "|hadith-heading",
        "text+buttons",
        "|chapter-banner",
        "hadith-heading",
        "text+buttons",
    ]
    assert saves[0][0] == ("123", 7, 11, 1, 2)


def test_crossing_into_a_new_book_announces_only_the_book(broadcast):
    sent, saves, _ = broadcast(row(), [make_hadith(1, 1, 5), make_hadith(2, 1, 1)])
    assert kinds(sent)[4:] == ["|book-banner", "hadith-heading", "text+buttons"]
    assert saves[0][0] == ("123", 2, 11, 2, 1)


def test_a_new_day_starting_in_a_new_chapter_announces_it(broadcast):
    # The saved position is chapter 1, but the first hadith sent is in chapter 3.
    sent, _, _ = broadcast(row(hadiths_per_day=1), [make_hadith(1, 3, 1)])
    assert kinds(sent) == ["greeting", "name:10", "|chapter-banner", "hadith-heading", "text+buttons"]


def test_the_verse_comes_first_and_the_name_gets_a_divider(broadcast):
    sent, _, _ = broadcast(
        row(ayah_enabled=True, hadiths_per_day=1), [make_hadith(1, 1, 5)], ayah=AYAH
    )
    assert kinds(sent) == ["greeting", "verse", "|name:10", "|hadith-heading", "text+buttons"]
    assert sent[1].view is not None


def test_several_names_and_wraparound(broadcast):
    sent, saves, _ = broadcast(row(last_name_no=97, names_per_day=3), [make_hadith(1, 1, 5)])
    assert kinds(sent)[1:4] == ["name:97", "|name:98", "|name:99"]
    assert saves[0][0][2] == 1  # back to the first name tomorrow


def test_no_hadiths_saves_nothing(broadcast):
    sent, saves, delivered = broadcast(row(), [])
    assert kinds(sent) == ["greeting", "name:10"]
    assert saves == []
    assert delivered == 0
