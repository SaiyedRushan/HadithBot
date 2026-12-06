"""telegram_format: what the Telegram bot sends, checked without Telegram."""

from daily import DayItem, DayPlan
from quran import Ayah
from telegram_format import (
    DELETE,
    MESSAGE_LIMIT,
    START,
    STOP,
    day_messages,
    esc,
    hadith_messages,
    parse_report_payload,
    parse_setting,
    report_payload,
    settings_keyboard,
    settings_text,
    split_for_messages,
)
from utils import Name


def make_name(number: int) -> Name:
    return Name(
        number=number,
        name="الرحمن",
        transliteration="Ar-Rahman",
        found="",
        en={"meaning": "The Most Compassionate", "desc": "the most merciful"},
        fr={"meaning": "", "desc": ""},
    )


def make_hadith(text: str = "The text.", **extra) -> dict:
    h = {
        "id": 4321,
        "id_in_book": 7,
        "book_id": 1,
        "chapter_id": 2,
        "english_narrator": "Narrated Abu Hurairah:",
        "english_text": text,
        "chapters": {"english": "Revelation"},
        "books_metadata": {"english_title": "Sahih al-Bukhari"},
    }
    h.update(extra)
    return h


AYAH = Ayah(2, 255, "Al-Baqara", "The Cow", "ٱللَّهُ لَآ إِلَٰهَ إِلَّا هُوَ", "Allah, there is no deity except Him.")


def plan(items, names=None) -> DayPlan:
    return DayPlan(
        names=names if names is not None else [make_name(1)],
        next_name_no=2,
        items=[DayItem(h, b) for h, b in items],
        next_position=(8, 1, 2),
        start=(7, 1, 2),
    )


def button_urls(outgoing) -> list[str]:
    return [b.url for row in outgoing.keyboard.inline_keyboard for b in row if b.url]


def test_database_text_is_escaped():
    out = hadith_messages(make_hadith("He said <this> & that."))
    assert "&lt;this&gt; &amp; that." in out[0].text
    assert "<this>" not in out[0].text


def test_a_long_hadith_splits_under_the_limit_with_buttons_on_the_last_part():
    long = "This is a sentence of the hadith. " * 400  # about 13,600 characters
    out = hadith_messages(make_hadith(long), bot_username="TestBot", chat_id=-100123)
    assert len(out) >= 4
    assert all(len(m.text) <= MESSAGE_LIMIT for m in out)
    assert [m.keyboard is not None for m in out] == [False] * (len(out) - 1) + [True]
    # Nothing lost or repeated in the split.
    joined = " ".join(m.text.split("\n\n", 1)[1] if i == 0 else m.text for i, m in enumerate(out))
    assert joined.split() == ("Narrated Abu Hurairah: " + long).split()


def test_split_prefers_the_end_of_a_sentence():
    pieces = split_for_messages("One two three. Four five six seven", 20, 20)
    assert pieces[0] == "One two three."


def test_split_counts_escaped_length():
    pieces = split_for_messages("& " * 100, 50, 50)
    assert all(len(p) <= 50 for p in pieces)


def test_the_grade_goes_under_the_text_in_italics():
    out = hadith_messages(make_hadith(grade="daif", grade_text="Da'if", grade_by="Al-Albani"))
    assert out[-1].text.endswith("<i>⚠️ Grade: Da'if (weak), graded by Al-Albani</i>")


def test_hadith_buttons():
    out = hadith_messages(
        make_hadith(sunnah_ref="bukhari:1"), bot_username="TestBot", chat_id=-100123
    )
    urls = button_urls(out[-1])
    assert urls[0] == "https://sunnah.com/bukhari:1"
    assert urls[1].startswith("https://chatgpt.com/?")
    assert urls[2] == "https://t.me/TestBot?start=flag_4321_-100123"
    # The fallback has a shorter ChatGPT link and the same other buttons.
    fallback = [b.url for row in out[-1].fallback_keyboard.inline_keyboard for b in row]
    assert len(fallback[1]) <= 500 < len(urls[1]) or len(urls[1]) <= 500
    assert fallback[0] == urls[0] and fallback[2] == urls[2]


def test_no_report_button_without_the_bots_username():
    out = hadith_messages(make_hadith())
    assert not any("t.me" in u for u in button_urls(out[-1]))


def test_report_payload_fits_and_round_trips():
    payload = report_payload(123456, -1001234567890)
    assert len(payload) <= 64
    assert parse_report_payload(payload) == (123456, "-1001234567890")
    assert parse_report_payload("flag_5") == (5, None)
    assert parse_report_payload("hello") is None


def test_only_the_first_message_of_the_day_pings():
    out = day_messages(
        plan([(make_hadith(), None), (make_hadith(), "chapter")]), AYAH, "TestBot", -1
    )
    assert [m.silent for m in out] == [False, True, True, True]
    assert "Quran 2:255" in out[0].text and out[0].keyboard is not None
    assert "Ar-Rahman" in out[1].text
    assert "We are now starting a new chapter: Revelation" in out[3].text


def test_without_a_verse_the_names_go_in_the_first_message():
    out = day_messages(plan([(make_hadith(), None)], names=[make_name(1), make_name(2)]), None)
    assert len(out) == 2
    assert out[0].text.count("Ar-Rahman") == 2
    assert "verse" not in out[0].text


def test_settings_show_the_current_choices():
    row = {
        "chat_type": "supergroup",
        "hadiths_per_day": 2,
        "names_per_day": 1,
        "ayah_enabled": False,
        "skip_weak_hadiths": True,
        "last_book_id": 1,
        "last_chapter_id": 3,
    }
    text = settings_text(row, cap=3)
    assert "on in this group" in text
    assert "Hadiths a day: 2" in text and "Verse of the Quran: off" in text
    labels = [b.text for r in settings_keyboard(row, cap=3).inline_keyboard for b in r]
    assert "✓ 2 hadiths" in labels and "✓ 1 name" in labels
    assert "✓ Verse off" in labels and "✓ Leave out weak hadiths" in labels
    assert labels[-1] == "⏹ Stop daily messages"


def test_a_stopped_chat_only_offers_to_start_again():
    row = {"chat_type": "channel", "stopped_at": "2026-12-06T00:00:00Z"}
    assert "off in this channel" in settings_text(row, 3)
    data = [b.callback_data for r in settings_keyboard(row, 3).inline_keyboard for b in r]
    assert data == [START, DELETE]  # start again, or clear the message from the channel


def test_setting_buttons_round_trip():
    row = {"hadiths_per_day": 1}
    data = [b.callback_data for r in settings_keyboard(row, 3).inline_keyboard for b in r]
    parsed = [parse_setting(d) for d in data if d != STOP]
    assert ("hadiths_per_day", 3) in parsed
    assert ("ayah_enabled", 0) in parsed
    assert ("skip_weak_hadiths", 1) in parsed
    assert all(len(d.encode()) <= 64 for d in data)
    assert parse_setting("s:x:1") is None


def test_esc_handles_none():
    assert esc(None) == ""
