"""telegram_bot handlers, run against stand-ins for Telegram and the database."""

import asyncio
from types import SimpleNamespace

import pytest
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import BadRequest, ChatMigrated, Forbidden

import daily
import db
import telegram_bot as tb
from telegram_format import DELETE, START, STOP, Outgoing, settings_keyboard
from utils import BOT_REMOVED, STOPPED_BY_ADMIN, Name

BOT_ID = 42


class FakeDB:
    """telegram_chat_state in a dict, keyed like the real table."""

    def __init__(self):
        self.rows: dict[tuple[int, str], dict] = {}
        self.listed_for: list[int] = []

    def save(self, bot_id, chat_id, values):
        row = self.rows.setdefault((bot_id, str(chat_id)), {"chat_id": str(chat_id)})
        row.update(values)

    def get(self, bot_id, chat_id):
        row = self.rows.get((bot_id, str(chat_id)))
        return dict(row) if row else None

    def active(self, bot_id):
        self.listed_for.append(bot_id)
        return [
            dict(r)
            for (b, _), r in self.rows.items()
            if b == bot_id and not r.get("stopped_at")
        ]

    def stop(self, bot_id, chat_id, reason):
        row = self.rows.get((bot_id, str(chat_id)))
        if row is None or row.get("stopped_at"):
            return 0
        row.update(stopped_at="now", stopped_reason=reason)
        return 1

    def resume(self, bot_id, chat_id, only_reason=None):
        row = self.rows.get((bot_id, str(chat_id)))
        if row is None or (only_reason and row.get("stopped_reason") != only_reason):
            return 0
        row.update(stopped_at=None, stopped_reason=None)
        return 1

    def move(self, bot_id, old, new):
        row = self.rows.pop((bot_id, str(old)), None)
        if row is None:
            return 0
        row.update(chat_id=str(new), chat_type="supergroup")
        self.rows[(bot_id, str(new))] = row
        return 1


@pytest.fixture
def fake_db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(db, "save_telegram_chat", fake.save)
    monkeypatch.setattr(db, "get_telegram_chat", fake.get)
    monkeypatch.setattr(db, "get_telegram_chats", fake.active)
    monkeypatch.setattr(db, "stop_telegram_chat", fake.stop)
    monkeypatch.setattr(db, "resume_telegram_chat", fake.resume)
    monkeypatch.setattr(db, "move_telegram_chat", fake.move)
    monkeypatch.setattr(tb, "load_custom_limits", lambda *a, **k: {})
    monkeypatch.setattr(tb, "cap_for", lambda chat_id: 3)
    return fake


class FakeBot:
    def __init__(self, status=ChatMemberStatus.ADMINISTRATOR, fail=None):
        self.id = BOT_ID
        self.username = "TestBot"
        self.sent = []
        self.status = status
        self.fail = list(fail or [])  # exceptions to raise on the next sends

    async def send_message(self, **kwargs):
        if self.fail:
            raise self.fail.pop(0)
        self.sent.append(kwargs)

    async def get_chat_member(self, chat_id, user_id):
        return SimpleNamespace(status=self.status)

    async def get_chat_member_count(self, chat_id):
        return 25


def chat(chat_id=-100, kind=ChatType.SUPERGROUP):
    return SimpleNamespace(id=chat_id, type=kind, title="Test group", username=None)


def update_for(bot, the_chat, user_id=7, channel_post=False, sender_chat=None, query=None):
    message = None if channel_post else SimpleNamespace(sender_chat=sender_chat)
    return SimpleNamespace(
        effective_chat=the_chat,
        effective_user=None if channel_post else SimpleNamespace(id=user_id),
        channel_post=SimpleNamespace() if channel_post else None,
        message=None if query else message,
        callback_query=query,
        get_bot=lambda: bot,
    )


def context_for(bot, args=None):
    return SimpleNamespace(bot=bot, args=args or [], user_data={})


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------ who's an admin


def test_a_channel_post_is_from_an_admin():
    bot = FakeBot(status=ChatMemberStatus.MEMBER)
    update = update_for(bot, chat(kind=ChatType.CHANNEL), channel_post=True)
    assert run(tb.is_admin(update, context_for(bot)))


def test_an_anonymous_group_admin_counts():
    bot = FakeBot(status=ChatMemberStatus.MEMBER)
    group = chat()
    update = update_for(bot, group, sender_chat=SimpleNamespace(id=group.id))
    assert run(tb.is_admin(update, context_for(bot)))


@pytest.mark.parametrize(
    "status, expected",
    [
        (ChatMemberStatus.OWNER, True),
        (ChatMemberStatus.ADMINISTRATOR, True),
        (ChatMemberStatus.MEMBER, False),
        (ChatMemberStatus.RESTRICTED, False),
    ],
)
def test_other_people_are_looked_up(status, expected):
    bot = FakeBot(status=status)
    assert run(tb.is_admin(update_for(bot, chat()), context_for(bot))) is expected


def test_nobody_is_an_admin_of_a_private_chat():
    bot = FakeBot()
    assert not run(tb.is_admin(update_for(bot, chat(5, ChatType.PRIVATE)), context_for(bot)))


def test_can_post():
    admin = SimpleNamespace(status=ChatMemberStatus.ADMINISTRATOR, can_post_messages=True)
    admin_no_post = SimpleNamespace(status=ChatMemberStatus.ADMINISTRATOR, can_post_messages=False)
    member = SimpleNamespace(status=ChatMemberStatus.MEMBER)
    left = SimpleNamespace(status=ChatMemberStatus.LEFT)
    assert tb.can_post(admin, ChatType.CHANNEL)
    assert not tb.can_post(admin_no_post, ChatType.CHANNEL)
    assert not tb.can_post(member, ChatType.CHANNEL)
    assert tb.can_post(member, ChatType.GROUP)
    assert not tb.can_post(left, ChatType.SUPERGROUP)


# ------------------------------------------------------------ added and removed


def membership(the_chat, old, new, can_post_messages=True):
    return SimpleNamespace(
        my_chat_member=SimpleNamespace(
            chat=the_chat,
            old_chat_member=SimpleNamespace(status=old),
            new_chat_member=SimpleNamespace(status=new, can_post_messages=can_post_messages),
        )
    )


def test_being_added_says_hello_with_a_start_button(fake_db):
    bot = FakeBot()
    update = membership(chat(), ChatMemberStatus.LEFT, ChatMemberStatus.MEMBER)
    run(tb.on_my_chat_member(update, context_for(bot)))
    (sent,) = bot.sent
    assert "6:00 PM Toronto time" in sent["text"]
    assert sent["reply_markup"].inline_keyboard[0][0].callback_data == START
    assert fake_db.rows == {}  # nothing is saved until an admin taps Start


def test_being_removed_stops_the_chat(fake_db):
    fake_db.save(BOT_ID, "-100", {"chat_type": "supergroup"})
    bot = FakeBot()
    update = membership(chat(), ChatMemberStatus.MEMBER, ChatMemberStatus.BANNED)
    run(tb.on_my_chat_member(update, context_for(bot)))
    assert fake_db.get(BOT_ID, "-100")["stopped_reason"] == BOT_REMOVED


def test_being_added_back_carries_on(fake_db):
    fake_db.save(BOT_ID, "-100", {"chat_type": "supergroup", "last_hadith_no": 40})
    fake_db.stop(BOT_ID, "-100", BOT_REMOVED)
    bot = FakeBot()
    update = membership(chat(), ChatMemberStatus.LEFT, ChatMemberStatus.MEMBER)
    run(tb.on_my_chat_member(update, context_for(bot)))
    row = fake_db.get(BOT_ID, "-100")
    assert row["stopped_at"] is None and row["last_hadith_no"] == 40
    assert "Welcome back" in bot.sent[0]["text"]


def test_a_chat_an_admin_stopped_isnt_restarted_by_adding_the_bot(fake_db):
    fake_db.save(BOT_ID, "-100", {"chat_type": "supergroup"})
    fake_db.stop(BOT_ID, "-100", STOPPED_BY_ADMIN)
    bot = FakeBot()
    update = membership(chat(), ChatMemberStatus.LEFT, ChatMemberStatus.MEMBER)
    run(tb.on_my_chat_member(update, context_for(bot)))
    assert fake_db.get(BOT_ID, "-100")["stopped_reason"] == STOPPED_BY_ADMIN
    assert bot.sent[0]["reply_markup"].inline_keyboard[0][0].callback_data == START


def test_the_welcome_waits_until_telegram_lets_a_new_admin_post(fake_db, monkeypatch):
    """Seen in the real test channel: the update saying the bot is an admin
    came a moment before the bot was allowed to post there."""
    monkeypatch.setattr(tb, "JOIN_RETRY_DELAYS", (0, 0, 0))
    bot = FakeBot(fail=[Forbidden("Forbidden: bot is not a member of the channel chat")] * 2)
    update = membership(
        chat(kind=ChatType.CHANNEL), ChatMemberStatus.LEFT, ChatMemberStatus.ADMINISTRATOR
    )
    run(tb.on_my_chat_member(update, context_for(bot)))
    (sent,) = bot.sent
    assert sent["reply_markup"].inline_keyboard[0][0].callback_data == START


def test_the_welcome_gives_up_if_the_bot_never_gets_in(fake_db, monkeypatch):
    monkeypatch.setattr(tb, "JOIN_RETRY_DELAYS", (0, 0, 0))
    bot = FakeBot(fail=[Forbidden("Forbidden: bot is not a member of the channel chat")] * 4)
    update = membership(
        chat(kind=ChatType.CHANNEL), ChatMemberStatus.LEFT, ChatMemberStatus.ADMINISTRATOR
    )
    with pytest.raises(Forbidden):
        run(tb.on_my_chat_member(update, context_for(bot)))
    assert bot.sent == []


# ------------------------------------------------------------ settings buttons


class FakeQuery:
    def __init__(self, data):
        self.data = data
        self.from_user = SimpleNamespace(id=7)
        self.answers = []
        self.edits = []
        self.deleted = False

    async def delete_message(self):
        self.deleted = True

    async def answer(self, text=None, show_alert=False):
        self.answers.append((text, show_alert))

    async def edit_message_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


def press(fake_db, data, status=ChatMemberStatus.ADMINISTRATOR, kind=ChatType.SUPERGROUP):
    bot = FakeBot(status=status)
    query = FakeQuery(data)
    run(tb.on_settings_button(update_for(bot, chat(kind=kind), query=query), context_for(bot)))
    return query


def test_start_creates_the_row_with_defaults(fake_db):
    query = press(fake_db, START)
    row = fake_db.get(BOT_ID, "-100")
    assert row["hadiths_per_day"] == 1 and row["last_book_id"] == 1
    assert "on in this group" in query.edits[0][0]


def test_a_setting_is_saved_and_capped(fake_db):
    press(fake_db, START)
    press(fake_db, "s:h:9")
    assert fake_db.get(BOT_ID, "-100")["hadiths_per_day"] == 3
    query = press(fake_db, "s:v:0")
    assert fake_db.get(BOT_ID, "-100")["ayah_enabled"] is False
    labels = [b.text for r in query.edits[0][1]["reply_markup"].inline_keyboard for b in r]
    assert "✓ Verse off" in labels and "✓ 3 hadiths" in labels


def test_stop_button_stops(fake_db):
    press(fake_db, START)
    query = press(fake_db, STOP)
    assert fake_db.get(BOT_ID, "-100")["stopped_reason"] == STOPPED_BY_ADMIN
    assert "off in this group" in query.edits[0][0]


def test_people_who_arent_admins_cant_change_settings(fake_db):
    query = press(fake_db, "s:h:2", status=ChatMemberStatus.MEMBER)
    assert fake_db.rows == {}
    assert query.answers == [("Only admins of this group can change this.", True)]
    assert query.edits == []


# ------------------------------------------------------------ 6 PM


def make_names() -> list[Name]:
    return [
        Name(number=i, name="x", transliteration=f"N{i}", found="", en={"meaning": "m", "desc": "d"}, fr={})
        for i in range(1, 100)
    ]


@pytest.fixture
def one_chat(fake_db, monkeypatch):
    fake_db.save(
        BOT_ID,
        "-100",
        {
            "chat_type": "supergroup",
            "last_hadith_no": 5,
            "last_name_no": 1,
            "last_book_id": 1,
            "last_chapter_id": 1,
            "hadiths_per_day": 1,
            "names_per_day": 1,
            "ayah_enabled": False,
        },
    )
    hadith = {
        "id": 1005,
        "id_in_book": 5,
        "book_id": 1,
        "chapter_id": 1,
        "english_narrator": "Narrated:",
        "english_text": "Text.",
        "chapters": {"english": "C"},
        "books_metadata": {"english_title": "B"},
    }
    monkeypatch.setattr(daily, "find_valid_hadith_position", lambda h, b, c: (h, b, c))
    monkeypatch.setattr(daily, "get_next_hadiths", lambda *a, **k: [hadith])
    return fake_db


def broadcast(bot, only=None):
    app = SimpleNamespace(
        bot=bot,
        bot_data={"names": make_names(), "daily_ayah": SimpleNamespace(for_day=None)},
    )
    return run(tb.run_broadcast(app, only_chat_id=only))


def test_a_delivery_saves_where_tomorrow_starts(one_chat):
    bot = FakeBot()
    assert broadcast(bot) == 1
    row = one_chat.get(BOT_ID, "-100")
    assert (row["last_hadith_no"], row["last_name_no"], row["member_count"]) == (6, 2, 25)
    assert row["last_sent_at"]
    assert [m["disable_notification"] for m in bot.sent] == [False, True]


def test_each_bot_only_reads_its_own_chats(one_chat):
    one_chat.save(99, "-555", {"chat_type": "group"})  # another bot's chat
    bot = FakeBot()
    broadcast(bot)
    assert one_chat.listed_for == [BOT_ID]
    assert {m["chat_id"] for m in bot.sent} == {"-100"}


def test_a_kicked_bot_stops_the_chat(one_chat):
    bot = FakeBot(fail=[Forbidden("Forbidden: bot was kicked from the supergroup chat")])
    assert broadcast(bot) == 0
    row = one_chat.get(BOT_ID, "-100")
    assert row["stopped_reason"] == BOT_REMOVED
    assert row["last_hadith_no"] == 5  # its place is kept


def test_a_deleted_chat_is_stopped(one_chat):
    bot = FakeBot(fail=[BadRequest("Chat not found")])
    assert broadcast(bot) == 0
    assert one_chat.get(BOT_ID, "-100")["stopped_reason"] == tb.CHAT_DELETED


def test_a_migrated_group_is_followed(one_chat):
    bot = FakeBot(fail=[ChatMigrated(-100999)])
    assert broadcast(bot) == 1
    assert one_chat.get(BOT_ID, "-100") is None
    assert one_chat.get(BOT_ID, "-100999")["last_hadith_no"] == 6
    assert {m["chat_id"] for m in bot.sent} == {"-100999"}


def test_only_one_chat_for_sendnow(one_chat):
    one_chat.save(BOT_ID, "-200", dict(one_chat.get(BOT_ID, "-100"), chat_id="-200"))
    bot = FakeBot()
    assert broadcast(bot, only="-200") == 1
    assert {m["chat_id"] for m in bot.sent} == {"-200"}


@pytest.mark.parametrize(
    "refusal",
    [
        "Bad Request: BUTTON_URL_INVALID",
        # What the real API said to a 12,000-character link (2026-12-06).
        "Bad Request: reply markup is too long",
    ],
)
def test_a_refused_button_is_resent_with_the_shorter_links(refusal):
    long_kb = settings_keyboard({}, 3)
    short_kb = settings_keyboard({"hadiths_per_day": 2}, 3)
    bot = FakeBot(fail=[BadRequest(refusal)])
    run(tb.send(bot, -1, Outgoing("hi", long_kb, fallback_keyboard=short_kb)))
    assert bot.sent[0]["reply_markup"] is short_kb


def test_other_errors_are_not_retried():
    bot = FakeBot(fail=[BadRequest("Bad Request: message is too long")])
    with pytest.raises(BadRequest):
        run(tb.send(bot, -1, Outgoing("hi", None, fallback_keyboard=settings_keyboard({}, 3))))


# ------------------------------------------------------------ commands


def test_startfrom_without_numbers_explains_itself(fake_db):
    bot = FakeBot()
    run(tb.cmd_startfrom(update_for(bot, chat()), context_for(bot, ["bukhari"])))
    assert "/startfrom 1 3" in bot.sent[0]["text"]
    assert fake_db.rows == {}


def test_startfrom_moves_the_place(fake_db):
    bot = FakeBot()
    run(tb.cmd_startfrom(update_for(bot, chat()), context_for(bot, ["2", "40"])))
    row = fake_db.get(BOT_ID, "-100")
    assert (row["last_book_id"], row["last_chapter_id"], row["last_hadith_no"]) == (2, 40, 1)


def test_send_time_is_6pm_toronto():
    assert tb.SEND_AT.hour == 18 and str(tb.SEND_AT.tzinfo) == "America/Toronto"


def test_in_a_channel_the_settings_message_can_be_deleted(fake_db):
    query = press(fake_db, START, kind=ChatType.CHANNEL)
    rows = query.edits[0][1]["reply_markup"].inline_keyboard
    assert rows[-1][0].callback_data == DELETE
    query = press(fake_db, DELETE, kind=ChatType.CHANNEL)
    assert query.deleted and query.edits == []


def test_groups_dont_get_the_delete_button(fake_db):
    query = press(fake_db, START)
    data = [b.callback_data for r in query.edits[0][1]["reply_markup"].inline_keyboard for b in r]
    assert DELETE not in data
