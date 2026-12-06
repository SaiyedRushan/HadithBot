"""Everything the Telegram bot says, as HTML text and button rows.

Pure: no database and no network, so it can be tested on its own. Discord's
formatting lives in utils.py and quran.py; the content helpers there (links,
grades, section titles) are reused here so the two bots say the same things.

Telegram differs from Discord in ways that shape this file:
- No headings and no small text, so bold stands in for a heading and italics
  for small print. Text is HTML (parse_mode=HTML), so everything from the
  database is escaped.
- 4,096 characters a message instead of 2,000.
- Every message in a group can ping every member. A day's post is kept to a few
  messages and only the first one makes a sound (see Outgoing.silent).
- No private replies in a group. Anything meant for one person (a report) goes
  through a private chat with the bot, opened by a t.me link.
"""

import html
import re
from dataclasses import dataclass, field
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from quran import TRANSLATION, Ayah, chatgpt_url, greeting, quran_com_url, tafsir_url
from utils import (
    DIVIDER,
    Name,
    chatgpt_explain_url,
    daily_count,
    exact_sunnah_url,
    grade_line,
    section_title,
    sunnah_url,
)

MESSAGE_LIMIT = 4096
SEND_TIME = "6:00 PM Toronto time"
BOOKS_PAGE = "https://hadithbot.app/books"
# How long the "Ask ChatGPT" link under a hadith may be: the same as the link
# the Discord bot sends. Telegram documents no limit for a button's URL; tested
# with the dev bot on 2026-12-06, one button took an 8,192-character link and a
# 12,000-character one was refused ("reply markup is too long"), so 3,700 leaves
# plenty of room. SHORT_EXPLAIN_BUDGET is what a message is resent with if
# Telegram refuses the longer one anyway.
EXPLAIN_BUDGET = 3700
SHORT_EXPLAIN_BUDGET = 500

# Button data sent back to the bot when a settings button is pressed. Telegram
# allows 64 bytes; these are a few.
START = "s:start"
STOP = "s:stop"
# Only in channels, where every subscriber sees the settings message.
DELETE = "s:del"
_SETTING = re.compile(r"^s:(?P<key>[hnvw]):(?P<value>\d+)$")
# What each one-letter key in a settings button sets on the chat's row.
SETTING_COLUMNS = {
    "h": "hadiths_per_day",
    "n": "names_per_day",
    "v": "ayah_enabled",
    "w": "skip_weak_hadiths",
}


@dataclass
class Outgoing:
    """One message to send: its HTML, its buttons, and whether it should ping."""

    text: str
    keyboard: Optional[InlineKeyboardMarkup] = None
    silent: bool = True
    # Sent instead of ``keyboard`` if Telegram refuses the message because of a
    # button (an over-long link). None means there is nothing to fall back to.
    fallback_keyboard: Optional[InlineKeyboardMarkup] = field(default=None)


def esc(text: Optional[str]) -> str:
    return html.escape(text or "", quote=False)


def _join(*parts: Optional[str]) -> str:
    return "\n\n".join(p for p in parts if p)


# ---------------------------------------------------------------- the daily post


def greeting_text(with_ayah: bool) -> str:
    """The opening line, the same words as on Discord, in bold."""
    return f"<b>{esc(greeting(with_ayah).removeprefix('# ').strip())}</b>"


def verse_heading_and_arabic(ayah: Ayah) -> str:
    heading = f"📗 <b>Quran {ayah.key} - Surah {esc(ayah.surah_name)} ({esc(ayah.surah_meaning)})</b>"
    return _join(heading, esc(ayah.arabic))


def verse_english(ayah: Ayah) -> str:
    return f"{esc(ayah.english)}\n<i>Translation: {esc(TRANSLATION)}</i>"


def verse_text(ayah: Ayah) -> str:
    return _join(verse_heading_and_arabic(ayah), verse_english(ayah))


def verse_keyboard(ayah: Ayah) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📖 Read tafsir", url=tafsir_url(ayah)),
                InlineKeyboardButton("🔊 Listen", url=quran_com_url(ayah)),
            ],
            [InlineKeyboardButton("💬 Ask ChatGPT about this verse", url=chatgpt_url(ayah))],
        ]
    )


def name_text(name: Name) -> str:
    text = (
        f"✨ <b>({name.number}) {esc(name.name)} - {esc(name.transliteration)}</b>\n"
        f"{esc(name.en['meaning'])} - {esc(name.en['desc'])}"
    )
    dua = name.en.get("dua")
    if dua:
        text += f"\n\n🤲 <b>In your dua:</b> {esc(dua)}"
    return text


def names_text(names: list[Name]) -> str:
    return f"\n\n{DIVIDER}\n\n".join(name_text(n) for n in names)


def banner_text(hadith: dict, banner: Optional[str]) -> Optional[str]:
    """The line announcing a new book or chapter, above the hadith that opens it."""
    book = (hadith.get("books_metadata") or {}).get("english_title") or "a new book"
    chapter = (hadith.get("chapters") or {}).get("english") or ""
    if banner == "book":
        text = f"📚 <b>We are now starting a new book: {esc(book)}</b>"
        if chapter:
            text += f"\nBeginning with the chapter: {esc(chapter)}"
        return text
    if banner == "chapter":
        return f"📚 <b>We are now starting a new chapter: {esc(chapter or 'a new chapter')}</b>"
    return None


def hadith_heading(hadith: dict) -> str:
    book = (hadith.get("books_metadata") or {}).get("english_title") or ""
    chapter = (hadith.get("chapters") or {}).get("english") or ""
    heading = f"📖 <b>Book: {esc(book)} - Chapter: {esc(chapter)}</b>"
    section = section_title(hadith)
    if section:
        heading += f"\n<b>Section:</b> {esc(section)}"
    return heading


def split_for_messages(text: str, first_room: int, room: int) -> list[str]:
    """Split ``text`` into escaped pieces: the first fits ``first_room``, the rest ``room``.

    Splits between words, at the end of a sentence when there's one in the
    second half of the piece. Lengths are measured after escaping, so an "&"
    that becomes "&amp;" can't push a message over Telegram's limit.
    """
    words = text.split()
    pieces: list[str] = []
    current: list[str] = []
    limit = first_room
    for word in words:
        candidate = current + [word]
        if current and len(esc(" ".join(candidate))) > limit:
            # Prefer to end on a full stop if one is in the back half.
            cut = len(current)
            for i in range(len(current) - 1, len(current) // 2 - 1, -1):
                if current[i].endswith((".", "!", "?", '."', ".”")):
                    cut = i + 1
                    break
            pieces.append(esc(" ".join(current[:cut])))
            current = current[cut:] + [word]
            limit = room
        else:
            current = candidate
    if current:
        pieces.append(esc(" ".join(current)))
    return pieces


def report_payload(hadith_id: int, chat_id: Optional[int | str]) -> str:
    """The /start payload behind a hadith's Report button: flag_<hadith>_<chat>.

    Telegram allows 64 characters from A-Z a-z 0-9 _ and -; a chat id is a
    negative number of up to 14 digits, so this is well inside it.
    """
    return f"flag_{hadith_id}" + (f"_{chat_id}" if chat_id is not None else "")


def parse_report_payload(payload: str) -> Optional[tuple[int, Optional[str]]]:
    """(hadith_id, chat_id or None) from a report payload, or None if it isn't one."""
    m = re.fullmatch(r"flag_(\d+)(?:_(-?\d+))?", payload or "")
    if not m:
        return None
    return int(m.group(1)), m.group(2)


def hadith_keyboard(
    hadith: dict,
    bot_username: Optional[str],
    chat_id: Optional[int | str],
    explain_budget: int = EXPLAIN_BUDGET,
) -> Optional[InlineKeyboardMarkup]:
    """Open on Sunnah.com, Ask ChatGPT, and Report, under a hadith."""
    rows: list[list[InlineKeyboardButton]] = []
    url = sunnah_url(hadith)
    if url:
        exact = exact_sunnah_url(hadith) is not None
        label = "📖 Open on Sunnah.com" if exact else "🔎 Search for it on Sunnah.com"
        rows.append([InlineKeyboardButton(label, url=url)])
    second: list[InlineKeyboardButton] = []
    if hadith.get("english_text"):
        explain, _ = chatgpt_explain_url(hadith, budget=explain_budget)
        second.append(InlineKeyboardButton("💬 Ask ChatGPT", url=explain))
    hadith_id = hadith.get("id")
    if hadith_id is not None and bot_username:
        second.append(
            InlineKeyboardButton(
                "🚩 Report a mistake",
                url=f"https://t.me/{bot_username}?start={report_payload(int(hadith_id), chat_id)}",
            )
        )
    if second:
        rows.append(second)
    return InlineKeyboardMarkup(rows) if rows else None


def hadith_messages(
    hadith: dict,
    banner: Optional[str] = None,
    bot_username: Optional[str] = None,
    chat_id: Optional[int | str] = None,
) -> list[Outgoing]:
    """One hadith as one message, or more when it's long, with its buttons on the last."""
    head = _join(banner_text(hadith, banner), hadith_heading(hadith))
    body = f"{hadith.get('english_narrator') or ''} {hadith.get('english_text') or ''}"
    # Room for the head and the blank line after it in the first message.
    pieces = split_for_messages(body, MESSAGE_LIMIT - len(head) - 2, MESSAGE_LIMIT)
    texts = [_join(head, pieces[0] if pieces else "")] + pieces[1:]

    grade = grade_line(hadith)
    if grade:
        small = f"<i>{esc(grade)}</i>"
        if len(texts[-1]) + 2 + len(small) <= MESSAGE_LIMIT:
            texts[-1] = _join(texts[-1], small)
        else:
            texts.append(small)

    out = [Outgoing(text) for text in texts]
    out[-1].keyboard = hadith_keyboard(hadith, bot_username, chat_id)
    out[-1].fallback_keyboard = hadith_keyboard(
        hadith, bot_username, chat_id, explain_budget=SHORT_EXPLAIN_BUDGET
    )
    return out


def day_messages(
    plan,
    ayah: Optional[Ayah],
    bot_username: Optional[str] = None,
    chat_id: Optional[int | str] = None,
) -> list[Outgoing]:
    """A day's post, from a daily.DayPlan, in the order it is sent.

    1. The greeting with the verse (and its buttons). If there's no verse, the
       greeting with the names instead. This is the only message that pings.
    2. The names, unless they went in the first message.
    3. Each hadith, with its new book or chapter line on top and its buttons.
    """
    first_text = greeting_text(ayah is not None)
    out: list[Outgoing] = []
    if ayah is not None:
        first = _join(first_text, verse_text(ayah))
        if len(first) <= MESSAGE_LIMIT:
            out.append(Outgoing(first, verse_keyboard(ayah), silent=False))
        else:
            # Only the very longest verses could get here (2:282 is about 2,500
            # characters in all). Arabic in the first message, English in the second.
            out.append(Outgoing(_join(first_text, verse_heading_and_arabic(ayah)), silent=False))
            out.append(Outgoing(verse_english(ayah), verse_keyboard(ayah)))
        if plan.names:
            out.append(Outgoing(names_text(plan.names)))
    else:
        out.append(
            Outgoing(_join(first_text, names_text(plan.names) if plan.names else None), silent=False)
        )
    for item in plan.items:
        out.extend(hadith_messages(item.hadith, item.banner, bot_username, chat_id))
    return out


# ------------------------------------------------------------ setting it up


def place_word(chat_type: Optional[str]) -> str:
    return "channel" if chat_type == "channel" else "group"


def welcome_text(chat_type: Optional[str]) -> str:
    """What the bot says when it's added. An admin starts it with the button."""
    place = place_word(chat_type)
    return (
        "Assalamu alaikum! Every day at "
        f"{SEND_TIME} I can post a verse of the Quran, one of Allah's 99 names and a "
        f"hadith in this {place}, starting from the first hadith of Sahih al-Bukhari.\n\n"
        f"An admin of this {place} can tap the button below to start."
    )


def welcome_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("▶️ Start daily messages", callback_data=START)]]
    )


def welcome_back_text(chat_type: Optional[str]) -> str:
    return (
        f"Welcome back! Daily messages are on again in this {place_word(chat_type)}, "
        "and they carry on from where they stopped. To change them, type /setup."
    )


def settings_text(row: dict, cap: int) -> str:
    """The settings message: what's on, when it goes out, and where it's up to."""
    place = place_word(row.get("chat_type"))
    if row.get("stopped_at"):
        return (
            f"Daily messages are off in this {place}.\n\n"
            "Tap the button below to turn them back on. They carry on from where they stopped."
        )
    hadiths = daily_count(row.get("hadiths_per_day"), cap)
    names = daily_count(row.get("names_per_day"), cap)
    verse = "on" if row.get("ayah_enabled") is not False else "off"
    weak = (
        "left out"
        if row.get("skip_weak_hadiths")
        else "included, and marked with ⚠️"
    )
    return (
        f"<b>Daily messages are on in this {place}.</b>\n"
        f"They go out every day at {SEND_TIME}.\n\n"
        f"Hadiths a day: {hadiths}\n"
        f"Names of Allah a day: {names}\n"
        f"Verse of the Quran: {verse}\n"
        f"Hadiths graded weak (da'if): {weak}\n"
        f"Next hadith: book {row.get('last_book_id')}, chapter {row.get('last_chapter_id')}\n\n"
        "Admins can change any of these with the buttons below. "
        f"To start from a different book, type /startfrom (the numbers are at {BOOKS_PAGE})."
    )


def settings_keyboard(row: dict, cap: int) -> InlineKeyboardMarkup:
    """One row per setting, with ✓ on the current choice, then Stop."""
    # In a channel every subscriber sees this message, so the admin can remove
    # it once they're done. Groups don't get the extra row.
    tail = (
        [[InlineKeyboardButton("🗑 Delete this message", callback_data=DELETE)]]
        if row.get("chat_type") == "channel"
        else []
    )
    if row.get("stopped_at"):
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("▶️ Turn daily messages back on", callback_data=START)], *tail]
        )

    def tick(label: str, on: bool) -> str:
        return f"✓ {label}" if on else label

    hadiths = daily_count(row.get("hadiths_per_day"), cap)
    names = daily_count(row.get("names_per_day"), cap)
    most = min(cap, 5)  # a custom limit above 5 is set by hand, not with buttons
    verse_on = row.get("ayah_enabled") is not False
    weak_out = bool(row.get("skip_weak_hadiths"))
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    tick(f"{n} hadith" + ("" if n == 1 else "s"), n == hadiths),
                    callback_data=f"s:h:{n}",
                )
                for n in range(1, most + 1)
            ],
            [
                InlineKeyboardButton(
                    tick(f"{n} name" + ("" if n == 1 else "s"), n == names),
                    callback_data=f"s:n:{n}",
                )
                for n in range(1, most + 1)
            ],
            [
                InlineKeyboardButton(tick("Verse on", verse_on), callback_data="s:v:1"),
                InlineKeyboardButton(tick("Verse off", not verse_on), callback_data="s:v:0"),
            ],
            [
                InlineKeyboardButton(
                    tick("Include weak hadiths", not weak_out), callback_data="s:w:0"
                ),
                InlineKeyboardButton(
                    tick("Leave out weak hadiths", weak_out), callback_data="s:w:1"
                ),
            ],
            [InlineKeyboardButton("⏹ Stop daily messages", callback_data=STOP)],
            *tail,
        ]
    )


def parse_setting(data: str) -> Optional[tuple[str, int]]:
    """(column, value) from a settings button's data, or None for anything else."""
    m = _SETTING.match(data or "")
    if not m:
        return None
    return SETTING_COLUMNS[m.group("key")], int(m.group("value"))


def stopped_text(chat_type: Optional[str]) -> str:
    return (
        f"Daily messages are off in this {place_word(chat_type)}. "
        "To turn them back on, type /setup."
    )


def not_admin_text(chat_type: Optional[str]) -> str:
    return f"Only admins of this {place_word(chat_type)} can change this."


def help_text() -> str:
    return (
        f"I post a verse of the Quran, one of Allah's 99 names and a hadith every day at {SEND_TIME}.\n\n"
        "<b>For admins</b>\n"
        "/setup: start daily messages here, or change how many you get\n"
        "/stop: stop daily messages here\n"
        "/startfrom 1 3: start from book 1, chapter 3. "
        f"The book and chapter numbers are at {BOOKS_PAGE}\n\n"
        "<b>For everyone</b>\n"
        "/hadith: post a random hadith\n"
        "/name: post a random name of Allah"
    )


def start_private_text(bot_username: Optional[str]) -> str:
    """What the bot says when someone opens a private chat with it."""
    text = (
        "Assalamu alaikum! I post a verse of the Quran, one of Allah's 99 names and a "
        f"hadith in Telegram groups and channels every day at {SEND_TIME}.\n\n"
    )
    if bot_username:
        text += (
            f'To add me to a group: <a href="{add_to_group_url(bot_username)}">pick a group</a>.\n'
            f'To add me to a channel: <a href="{add_to_channel_url(bot_username)}">pick a channel</a>. '
            "I need permission to post messages there.\n\n"
        )
    return text + "Then an admin taps Start, or types /setup."


def add_to_group_url(bot_username: str) -> str:
    return f"https://t.me/{bot_username}?startgroup=true"


def add_to_channel_url(bot_username: str) -> str:
    return f"https://t.me/{bot_username}?startchannel&admin=post_messages"


# ---------------------------------------------------------------- reports


def report_prompt_text(hadith: dict) -> str:
    """What the bot asks in a private chat after someone taps Report a mistake."""
    text = " ".join(
        f"{hadith.get('english_narrator') or ''} {hadith.get('english_text') or ''}".split()
    )
    snippet = text[:300] + ("…" if len(text) > 300 else "")
    return (
        "You're reporting a mistake in this hadith:\n\n"
        f"<i>{esc(snippet)}</i>\n\n"
        "What looks wrong? Type it and send it here. For example: the text stops "
        "mid-sentence, or it doesn't match what's on sunnah.com.\n\n"
        "To report it without a note, type /skip."
    )


REPORT_SAVED = (
    "Jazakallahu khayran. Your report is saved and will be checked. "
    "If there's a reply, it will come to this chat."
)
REPORT_FAILED = "Your report couldn't be saved just now. Please tap Report a mistake again in a minute."
REPORT_NOT_FOUND = "That hadith couldn't be found. Please tap Report a mistake under it again."


def flag_reply_text(hadith: dict, message: str) -> str:
    """The reply a Telegram reporter gets when /bismillah flag-reply answers them."""
    text = " ".join((hadith.get("english_text") or "").split())
    quote = text[:600] + ("…" if len(text) > 600 else "")
    parts = ["Assalamu alaikum. This is about the hadith you reported:"]
    if quote:
        parts.append(f"<blockquote>{esc(quote)}</blockquote>")
    parts.append(esc(message.strip()))
    return "\n\n".join(p for p in parts if p)
