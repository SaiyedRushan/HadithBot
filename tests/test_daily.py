"""daily.plan_day: today's names and hadiths, shared by the Discord and Telegram bots."""

import daily
from daily import get_names, next_name_no, plan_day
from utils import Name


def names(n: int = 99) -> list[Name]:
    return [
        Name(
            number=i,
            name="x",
            transliteration=f"N{i}",
            found="",
            en={"meaning": "", "desc": ""},
            fr={"meaning": "", "desc": ""},
        )
        for i in range(1, n + 1)
    ]


def hadith(book: int, chapter: int, id_in_book: int) -> dict:
    return {"book_id": book, "chapter_id": chapter, "id_in_book": id_in_book}


def row(**overrides) -> dict:
    base = {
        "last_hadith_no": 5,
        "last_name_no": 10,
        "last_book_id": 1,
        "last_chapter_id": 1,
        "hadiths_per_day": 2,
        "names_per_day": 1,
    }
    base.update(overrides)
    return base


def stub_db(monkeypatch, batch, position=None):
    calls = {}

    def find(h, b, c):
        return position or (h, b, c)

    def get_next(h, b, c, count, skip_weak=False):
        calls.update(start=(h, b, c), count=count, skip_weak=skip_weak)
        return batch

    monkeypatch.setattr(daily, "find_valid_hadith_position", find)
    monkeypatch.setattr(daily, "get_next_hadiths", get_next)
    return calls


def test_banners_mark_only_where_a_book_or_chapter_changes(monkeypatch):
    stub_db(monkeypatch, [hadith(1, 1, 5), hadith(1, 2, 1), hadith(2, 1, 1)])
    plan = plan_day(row(hadiths_per_day=3), names(), cap=3)
    assert [i.banner for i in plan.items] == [None, "chapter", "book"]
    assert plan.next_position == (2, 2, 1)


def test_the_first_hadith_can_open_a_chapter(monkeypatch):
    # Yesterday ended a chapter, so today starts in the next one.
    stub_db(monkeypatch, [hadith(1, 2, 1)], position=(1, 1, 2))
    plan = plan_day(row(), names(), cap=3)
    assert plan.items[0].banner == "chapter"


def test_counts_are_held_to_the_cap(monkeypatch):
    calls = stub_db(monkeypatch, [hadith(1, 1, 5)])
    plan = plan_day(row(hadiths_per_day=10, names_per_day=10), names(), cap=3)
    assert calls["count"] == 3
    assert len(plan.names) == 3


def test_skip_weak_is_passed_through(monkeypatch):
    calls = stub_db(monkeypatch, [hadith(1, 1, 5)])
    plan_day(row(skip_weak_hadiths=True), names(), cap=3)
    assert calls["skip_weak"] is True


def test_no_hadiths_means_nothing_to_save(monkeypatch):
    stub_db(monkeypatch, [])
    plan = plan_day(row(), names(), cap=3)
    assert plan.items == []
    assert plan.next_position is None
    assert plan.start == (5, 1, 1)


def test_names_wrap_back_to_the_first():
    assert next_name_no(97, 99, 3) == 1
    assert next_name_no(10, 99, 1) == 11
    assert [n.number for n in get_names(names(), 98, 3)] == [98, 99]
    assert get_names(names(), 0) is None
