"""Unit tests for the pure formatting/util logic in utils.py.

These cover the message-formatting helpers, which have no Discord or database
dependencies, so they run anywhere with no configuration.
"""

from utils import (
    Name,
    find_last_newline,
    getNameFormattedMessage,
    getHadithFormattedMessage,
    sunnah_url,
    exact_sunnah_url,
    grade_line,
    section_title,
    grade_filter,
    skip_weak_reply,
    FABRICATED_REPLY,
    resolve_start_position,
    channel_max,
    daily_count,
    load_custom_limits,
    setup_reply,
    stopped_text,
)

DISCORD_MAX = 2000


def make_name() -> Name:
    return Name(
        number=1,
        name="الرحمن",
        transliteration="Ar-Rahman",
        found="Quran 1:1",
        en={"meaning": "The Most Compassionate", "desc": "the most merciful"},
        fr={"meaning": "Le Tout Misericordieux", "desc": "le plus clement"},
    )


def make_hadith(text: str = "This is the hadith text.", id_in_book: int = 1) -> dict:
    return {
        "id_in_book": id_in_book,
        "english_narrator": "Narrated Abu Hurairah:",
        "english_text": text,
        "chapters": {"english": "Revelation"},
        "books_metadata": {"english_title": "Sahih al-Bukhari"},
    }


# --- find_last_newline -------------------------------------------------------

def test_find_last_newline_prefers_paragraph_break():
    msg = "first para\n\nsecond para"
    idx = find_last_newline(msg)
    assert idx == 12
    assert msg[:idx].endswith("\n\n")


def test_find_last_newline_falls_back_to_period():
    msg = "sentence one. sentence two"
    idx = find_last_newline(msg)
    # No paragraph break, so it splits just past the last period.
    assert idx == msg.rfind(".") + 2


# --- getNameFormattedMessage -------------------------------------------------

def test_get_name_formatted_message_includes_all_fields():
    out = getNameFormattedMessage(make_name())
    # A heading, not a blockquote -- quoted text is indented and wraps more.
    assert out.startswith("### ")
    assert "> " not in out
    assert "(1)" in out
    assert "Ar-Rahman" in out
    assert "The Most Compassionate" in out
    assert "the most merciful" in out


def test_get_name_formatted_message_includes_dua_note_when_present():
    name = make_name()
    name.en["dua"] = "Call upon Ar-Rahman when seeking mercy."
    out = getNameFormattedMessage(name)
    assert "In your dua:" in out
    assert "Call upon Ar-Rahman when seeking mercy." in out


def test_get_name_formatted_message_omits_dua_note_when_absent():
    # The dua note is optional; names without it must still render cleanly.
    out = getNameFormattedMessage(make_name())
    assert "In your dua:" not in out


# --- getHadithFormattedMessage ----------------------------------------------

def test_get_hadith_formatted_message_has_header_and_body():
    msgs = getHadithFormattedMessage(make_hadith())
    assert isinstance(msgs, list) and len(msgs) >= 2
    # First message is the book/chapter header.
    assert "Sahih al-Bukhari" in msgs[0]
    assert "Revelation" in msgs[0]
    # Body carries narrator + text.
    body = " ".join(msgs[1:])
    assert "Abu Hurairah" in body
    assert "hadith text" in body
    # No blockquote anywhere: the indent it adds costs width on every line.
    assert not any(m.lstrip().startswith("> ") for m in msgs)


def test_get_hadith_formatted_message_omits_internal_number():
    # id_in_book doesn't match sunnah.com's reference numbers, so it must not be
    # shown as a "#N" citation -- the Sunnah.com button is the canonical pointer.
    msgs = getHadithFormattedMessage(make_hadith(id_in_book=1000))
    body = " ".join(msgs)
    assert "#1000" not in body
    assert "1000" not in body


def test_get_hadith_formatted_message_respects_discord_limit():
    long_text = "word. " * 1000  # ~6000 chars, well over the 2000 limit
    msgs = getHadithFormattedMessage(make_hadith(text=long_text))
    assert len(msgs) > 1, "long hadith should be split into multiple messages"
    assert all(len(m) <= DISCORD_MAX for m in msgs), "every chunk must fit Discord's 2000-char limit"


# --- sunnah_url --------------------------------------------------------------

def test_sunnah_url_links_straight_to_the_stored_ref():
    h = {**make_hadith(), "sunnah_ref": "bukhari:5531"}
    assert sunnah_url(h) == "https://sunnah.com/bukhari:5531"
    assert exact_sunnah_url(h) == "https://sunnah.com/bukhari:5531"


def test_sunnah_url_accepts_lettered_numbers_and_urns():
    assert sunnah_url({**make_hadith(), "sunnah_ref": "muslim:8a"}) == "https://sunnah.com/muslim:8a"
    assert sunnah_url({**make_hadith(), "sunnah_ref": "urn/1005720"}) == "https://sunnah.com/urn/1005720"


def test_sunnah_url_ignores_refs_sunnah_com_would_misroute():
    # "bukhari:5709-5712" opens Bukhari 5688 on sunnah.com, so a ref in any
    # shape other than collection:number or urn/<id> falls back to search.
    for bad in ("bukhari:5709-5712", "muslim:546b-d", "https://evil.example", "bukhari:", " "):
        h = {**make_hadith(text="The Prophet went out towards the Musalla."), "sunnah_ref": bad}
        assert exact_sunnah_url(h) is None
        assert sunnah_url(h).startswith("https://sunnah.com/search?q=")


def test_sunnah_url_without_ref_is_text_search_not_deep_link():
    # id_in_book does NOT map to sunnah.com reference numbers, so without a
    # stored sunnah_ref we link to a text search, never a deep link by number.
    h = make_hadith(text="The Prophet went out towards the Musalla for the Istisqa prayer.")
    url = sunnah_url(h)
    assert url.startswith("https://sunnah.com/search?q=")
    assert "Musalla" in url  # a distinctive word from the text seeds the query
    assert "bukhari:" not in url


def test_sunnah_url_uses_leading_words_up_to_the_word_cap():
    long_text = " ".join(f"word{i}" for i in range(50))
    url = sunnah_url(make_hadith(text=long_text))
    assert "word0" in url and "word24" in url  # leading words up to the 25-word cap
    assert "word25" not in url  # later words are dropped to keep the query tight


def test_sunnah_url_stays_under_discord_button_url_limit():
    # The longest real hadith is ~9.7k chars; the URL must still be sendable as a
    # Discord link button, which caps url at 512 characters.
    huge = "Heraclius " * 3000
    url = sunnah_url(make_hadith(text=huge))
    assert len(url) <= 512


def test_sunnah_url_strips_the_honorific_glyph():
    url = sunnah_url(make_hadith(text="The Messenger of Allah (ﷺ) said something."))
    assert "%EF" not in url and "ﷺ" not in url  # the ﷺ glyph isn't in the query


def test_sunnah_url_falls_back_to_title_without_text():
    url = sunnah_url(make_hadith(text=""))
    assert url.startswith("https://sunnah.com/search?q=")
    assert "Bukhari" in url  # falls back to the book title


def test_sunnah_url_returns_none_without_text_or_title():
    assert sunnah_url({"english_text": "", "books_metadata": {}}) is None


# --- resolve_start_position --------------------------------------------------

EXISTING = {"last_book_id": 3, "last_chapter_id": 40, "last_hadith_no": 1200}


def test_resolve_start_position_changing_chapter_resets_to_first_hadith():
    # Set a new chapter, leave hadith blank -> start at the chapter's first
    # hadith (1), not the stale 1200 that would overshoot the chapter.
    book, chapter, hadith = resolve_start_position(EXISTING, None, 5, None)
    assert (book, chapter, hadith) == (3, 5, 1)


def test_resolve_start_position_changing_book_resets_chapter_and_hadith():
    # Changing the book without a chapter must not keep book 3's chapter 40;
    # it resets to the new book's start (chapter 1, hadith 1, resolved at fetch).
    assert resolve_start_position(EXISTING, 7, None, None) == (7, 1, 1)


def test_resolve_start_position_explicit_hadith_wins():
    book, chapter, hadith = resolve_start_position(EXISTING, 7, 2, 99)
    assert (book, chapter, hadith) == (7, 2, 99)


def test_resolve_start_position_no_positional_change_keeps_current():
    # Only counts/name changed elsewhere -> position untouched, including hadith.
    assert resolve_start_position(EXISTING, None, None, None) == (3, 40, 1200)


def test_resolve_start_position_new_channel_defaults_to_one():
    assert resolve_start_position(None, None, None, None) == (1, 1, 1)


def test_resolve_start_position_new_channel_with_chapter_starts_at_first_hadith():
    assert resolve_start_position(None, None, 12, None) == (1, 12, 1)


# --- daily counts ------------------------------------------------------------

def test_daily_count_defaults_to_one():
    assert daily_count(None) == 1


def test_daily_count_caps_old_settings_at_three():
    """Channels saved when up to 10 was allowed now get 3."""
    assert daily_count(10) == 3
    assert daily_count(4) == 3


def test_daily_count_keeps_values_in_range():
    assert [daily_count(n) for n in (1, 2, 3)] == [1, 2, 3]
    assert daily_count(0) == 1


def test_setup_reply_recommends_one_when_more_is_chosen():
    reply = setup_reply("#daily", "set up for", 3, 1)
    assert "3 hadiths and 1 name a day" in reply
    assert "We recommend 1 hadith and 1 name a day" in reply


def test_setup_reply_skips_the_nudge_at_one_and_one():
    reply = setup_reply("#daily", "set up for", 1, 1)
    assert reply == "Daily messages set up for #daily: 1 hadith and 1 name a day."


def test_custom_limits_raise_one_channel_and_ignore_notes(tmp_path):
    path = tmp_path / "custom_limits.json"
    path.write_text(
        '{"_note": "ignored", "111": {"max_per_day": 5}, "222": {"max_per_day": 50}}'
    )
    limits = load_custom_limits(path)
    assert limits == {"111": 5, "222": 10}  # 50 held to the 10 ceiling
    assert channel_max(111, limits) == 5
    assert channel_max("333", limits) == 3
    assert daily_count(10, channel_max("111", limits)) == 5


def test_custom_limits_missing_file_means_no_exceptions(tmp_path):
    assert load_custom_limits(tmp_path / "nope.json") == {}


def test_shipped_custom_limits_file_is_valid():
    """load_custom_limits swallows a broken file at runtime; catch it here instead."""
    import json

    from utils import CUSTOM_LIMITS_FILE

    for key, entry in json.loads(CUSTOM_LIMITS_FILE.read_text()).items():
        if not key.startswith("_"):
            assert key.isdigit() and int(entry["max_per_day"]) >= 1


def test_stopped_text_says_when_and_why():
    row = {"stopped_at": "2026-10-25T23:30:00+00:00", "stopped_reason": "stopped_by_admin"}
    # 23:30 UTC is still Oct 25 in Toronto.
    assert stopped_text(row).startswith("Stopped on Oct 25: someone ran `/bismillah stop`.")
    assert stopped_text(row | {"stopped_reason": "channel_deleted"}) == (
        "Stopped on Oct 25: the channel was deleted."
    )


def test_stopped_text_without_a_date_or_known_reason():
    assert stopped_text({"stopped_reason": "bot_removed"}) == (
        "Stopped: HadithBot was removed from this server."
    )
    assert stopped_text({"stopped_at": "2026-10-25T12:00:00Z", "stopped_reason": "?"}) == (
        "Stopped on Oct 25: no reason was recorded."
    )


# --- grades ------------------------------------------------------------------

def test_grade_line_names_the_grade_its_meaning_and_who_graded_it():
    h = {**make_hadith(), "grade": "hasan", "grade_text": "Hasan Sahih", "grade_by": "Darussalam"}
    assert grade_line(h) == "Grade: Hasan Sahih (good), graded by Darussalam"


def test_grade_line_warns_on_weak_and_fabricated():
    weak = {**make_hadith(), "grade": "daif", "grade_text": "Da'if", "grade_by": "Al-Albani"}
    fake = {**make_hadith(), "grade": "mawdu", "grade_text": "Mawdu'", "grade_by": None}
    assert grade_line(weak) == "⚠️ Grade: Da'if (weak), graded by Al-Albani"
    assert grade_line(fake) == "⚠️ Grade: Mawdu' (fabricated)"


def test_grade_line_is_none_without_a_usable_grade():
    assert grade_line(make_hadith()) is None
    assert grade_line({**make_hadith(), "grade": None, "grade_text": "Mauquf"}) is None
    assert grade_line({**make_hadith(), "grade": "sahih", "grade_text": ""}) is None


def test_grade_goes_under_the_hadith_as_small_print():
    h = {**make_hadith(), "grade": "sahih", "grade_text": "Sahih", "grade_by": None}
    msgs = getHadithFormattedMessage(h)
    assert msgs[-1].endswith("\n-# Grade: Sahih (authentic)")
    assert "hadith text" in msgs[-1]


def test_grade_gets_its_own_message_when_the_last_chunk_is_full():
    h = {**make_hadith(text="x" * 1970), "grade": "daif", "grade_text": "Da'if", "grade_by": "Al-Albani"}
    msgs = getHadithFormattedMessage(h)
    assert msgs[-1] == "-# ⚠️ Grade: Da'if (weak), graded by Al-Albani"
    assert all(len(m) <= DISCORD_MAX for m in msgs)


def test_no_grade_adds_nothing():
    msgs = getHadithFormattedMessage(make_hadith())
    assert "Grade" not in " ".join(msgs)


# --- sub-chapter titles ------------------------------------------------------

def test_section_title_goes_under_the_heading():
    h = {**make_hadith(), "section_english": "How the Divine Revelation started"}
    heading = getHadithFormattedMessage(h)[0]
    assert heading.startswith("### 📖 Book: Sahih al-Bukhari - Chapter: Revelation\n")
    assert heading.endswith("**Section:** How the Divine Revelation started\n")


def test_no_section_leaves_the_heading_as_it_was():
    heading = getHadithFormattedMessage(make_hadith())[0]
    assert heading == "### 📖 Book: Sahih al-Bukhari - Chapter: Revelation\n"


def test_long_section_is_cut_on_a_word():
    long = "The Statement of Allah " + " ".join(f"word{i}" for i in range(300))
    title = section_title({"section_english": long})
    assert title is not None and len(title) <= 200
    assert title.endswith("…")
    assert not title[:-1].endswith(" ")
    assert title[:-1].split()[-1].startswith("word")  # a whole word, not half of one


def test_section_title_tidies_whitespace_and_handles_blanks():
    assert section_title({"section_english": "  Prayer \n at   Night "}) == "Prayer at Night"
    assert section_title({"section_english": "   "}) is None
    assert section_title({}) is None


# --- skip weak hadiths -------------------------------------------------------

def test_grade_filter_never_lets_fabricated_through():
    f = grade_filter(False)
    assert f == "grade.is.null,grade.neq.mawdu"


def test_grade_filter_with_skip_weak_keeps_only_sahih_hasan_and_ungraded():
    f = grade_filter(True)
    assert f == "grade.is.null,grade.in.(sahih,hasan)"
    assert "daif" not in f and "mawdu" not in f


def test_skip_weak_reply_says_what_changed():
    on = skip_weak_reply(True, "#hadith")
    off = skip_weak_reply(False, "#hadith")
    assert "**left out** in #hadith" in on and "Fabricated hadiths are never sent." in on
    assert "**included** in #hadith" in off and "⚠️" in off


def test_fabricated_reply_names_the_grade():
    assert "fabricated (mawdu')" in FABRICATED_REPLY


def test_skip_weak_text_has_no_em_dashes():
    for text in (skip_weak_reply(True, "#c"), skip_weak_reply(False, "#c"), FABRICATED_REPLY):
        assert "\u2014" not in text
