"""Which names and hadiths go out today, for one channel or chat.

Shared by the Discord bot (bot.py) and the Telegram bot (telegram_bot.py) so the
two pick the same way and move a reader's place forward the same way. Each bot
only renders the plan and saves where tomorrow starts.
"""

from dataclasses import dataclass
from typing import Optional

from db import find_valid_hadith_position, get_next_hadiths
from utils import Name, daily_count


@dataclass
class DayItem:
    hadith: dict
    # "book" when this hadith opens a book different from the one before it,
    # "chapter" when it opens a new chapter in the same book, else None. A new
    # book implies a new chapter, so only one banner is ever needed.
    banner: Optional[str]


@dataclass
class DayPlan:
    names: list[Name]
    next_name_no: int
    items: list[DayItem]
    # (hadith_no, book_id, chapter_id) that tomorrow starts from. None when no
    # hadith was found, in which case nothing should be saved.
    next_position: Optional[tuple[int, int, int]]
    # Where today's batch was looked for, for the log line when nothing came back.
    start: tuple[int, int, int]


def get_names(names: list[Name], number: int, count: int = 1) -> Optional[list[Name]]:
    """``count`` names starting at ``number`` (1-based), or None if it's out of range.

    No wraparound within a day: starting at 98 with a count of 3 gives two names.
    """
    if 1 <= number <= len(names):
        return names[number - 1 : number + count - 1]
    return None


def next_name_no(current: int, total: int, increment: int = 1) -> int:
    """Where tomorrow's names start, going back to the first after the end."""
    return (current + increment) if (current + increment < total) else 1


def plan_day(row: dict, names: list[Name], cap: int) -> DayPlan:
    """Today's names and hadiths for a saved channel or chat row.

    ``cap`` is the most of each it may get a day (see utils.channel_max). The
    batch crosses chapter and book boundaries, so the full daily count goes
    out even when the current chapter has fewer hadiths left than that.
    """
    hadiths_per_day = daily_count(row.get("hadiths_per_day"), cap)
    names_per_day = daily_count(row.get("names_per_day"), cap)
    last_name_no = row["last_name_no"]

    # The book and chapter we resumed from, before the position is resolved.
    # Comparing against these is what announces a new book or chapter, a
    # roll-over between days included.
    prev_book = row["last_book_id"]
    prev_chapter = row["last_chapter_id"]
    hadith_no, book_no, chapter_no = find_valid_hadith_position(
        row["last_hadith_no"], prev_book, prev_chapter
    )

    batch = get_next_hadiths(
        hadith_no,
        book_no,
        chapter_no,
        hadiths_per_day,
        skip_weak=bool(row.get("skip_weak_hadiths")),
    )

    items: list[DayItem] = []
    for hadith in batch or []:
        if hadith["book_id"] != prev_book:
            banner = "book"
        elif hadith["chapter_id"] != prev_chapter:
            banner = "chapter"
        else:
            banner = None
        prev_book = hadith["book_id"]
        prev_chapter = hadith["chapter_id"]
        items.append(DayItem(hadith, banner))

    next_position = None
    if items:
        last = items[-1].hadith
        next_position = (last["id_in_book"] + 1, last["book_id"], last["chapter_id"])

    return DayPlan(
        names=get_names(names, last_name_no, names_per_day) or [],
        next_name_no=next_name_no(last_name_no, len(names), names_per_day),
        items=items,
        next_position=next_position,
        start=(hadith_no, book_no, chapter_no),
    )
