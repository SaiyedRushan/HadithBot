"""HadithBot on Telegram: the daily verse, name of Allah and hadith in groups and channels.

The Discord bot is bot.py. Both pick each day's hadiths through daily.plan_day
and read the same hadith tables; this one keeps its chats in telegram_chat_state
(see sql/2026-12-06-telegram.sql) and says everything through telegram_format.

How it is used:
- Someone adds the bot to a group, or makes it an admin of a channel. It posts a
  hello with a Start button (on_my_chat_member).
- An admin taps Start, or types /setup. The chat gets a row with the defaults and
  a settings message whose buttons change it (on_settings_button).
- Every day at 6 PM Toronto time, daily_job posts to every chat that's on.
- Under each hadith, Report a mistake opens a private chat with the bot, which
  asks what's wrong and saves it to hadith_flags (on_private_start, on_private_text).

Run it with telegram_server.py (production) or `make dev-telegram`.
"""

import asyncio
import json
import logging
import os
import random
from datetime import datetime, time, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import aiohttp
from telegram import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    Chat,
    ChatMember,
    LinkPreviewOptions,
    Update,
)
from telegram.constants import ChatMemberStatus, ChatType, ParseMode
from telegram.error import BadRequest, ChatMigrated, Forbidden, TelegramError
from telegram.ext import (
    AIORateLimiter,
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import db
from daily import plan_day
from quran import DailyAyah, ayah_on
from telegram_format import (
    DELETE,
    STOP,
    Outgoing,
    day_messages,
    hadith_messages,
    help_text,
    names_text,
    not_admin_text,
    parse_report_payload,
    parse_setting,
    report_prompt_text,
    REPORT_FAILED,
    REPORT_NOT_FOUND,
    REPORT_SAVED,
    settings_keyboard,
    settings_text,
    start_private_text,
    stopped_text,
    welcome_back_text,
    welcome_keyboard,
    welcome_text,
)
from utils import (
    BOT_REMOVED,
    STOPPED_BY_ADMIN,
    Name,
    channel_max,
    compose_flag_alert,
    load_custom_limits,
    resolve_start_position,
)

logger = logging.getLogger("HadithBot.telegram")

TORONTO = ZoneInfo("America/Toronto")
SEND_AT = time(hour=18, tzinfo=TORONTO)  # the same 6 PM as the Discord bot
CHAT_DELETED = "chat_deleted"

# The updates the bot asks Telegram for. my_chat_member is what says the bot was
# added or removed; it isn't sent unless asked for by name alongside the rest.
ALLOWED_UPDATES = ["message", "channel_post", "callback_query", "my_chat_member"]

# Commands come from group members as messages and from channel admins as
# channel posts. Edited messages are left out, so fixing a typo in "/setup"
# doesn't run it twice.
COMMAND_UPDATES = filters.UpdateType.MESSAGE | filters.UpdateType.CHANNEL_POST

SHORT_DESCRIPTION = (
    "A verse of the Quran, a name of Allah and a hadith, posted in your group or "
    "channel every day."
)
DESCRIPTION = (
    "Add me to a Telegram group or channel and I'll post a verse of the Quran, one of "
    "Allah's 99 names and a hadith there every day at 6:00 PM Toronto time. Hadiths go "
    "in order, starting with Sahih al-Bukhari, each with a link to it on Sunnah.com. "
    "Free, with no ads. More at hadithbot.app"
)


def load_names(path: str = "data/99names.json") -> list[Name]:
    with open(path, encoding="utf-8") as f:
        return [Name(**n) for n in json.load(f)]


def owner_id() -> Optional[int]:
    value = os.environ.get("TELEGRAM_OWNER_ID")
    return int(value) if value and value.lstrip("-").isdigit() else None


# ---------------------------------------------------------------- sending


def _is_button_error(error: BadRequest) -> bool:
    """Telegram refused a message because of one of its buttons (an over-long
    link). Seen on the real API: "reply markup is too long" once all the
    buttons' links together pass about 10,000 characters."""
    text = str(error).lower()
    return "button" in text or "url" in text or "markup" in text


async def send(bot, chat_id, message: Outgoing):
    """Send one message, retrying once with its fallback buttons if a button was refused."""
    kwargs = dict(
        chat_id=chat_id,
        text=message.text,
        parse_mode=ParseMode.HTML,
        reply_markup=message.keyboard,
        disable_notification=message.silent,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    try:
        return await bot.send_message(**kwargs)
    except BadRequest as e:
        if message.fallback_keyboard is None or not _is_button_error(e):
            raise
        logger.warning(f"Telegram refused a button ({e}); sending with the shorter links")
        kwargs["reply_markup"] = message.fallback_keyboard
        return await bot.send_message(**kwargs)


# Telegram can tell the bot it was made a channel admin a moment before it
# lets the bot post there: the first welcome in the test channel (2026-12-06)
# failed with "bot is not a member of the channel chat", and a second later
# the bot was an admin that could post. So the first message after joining
# waits and tries again a few times.
JOIN_RETRY_DELAYS = (1, 2, 4)


async def send_after_joining(bot, chat_id, message: Outgoing):
    """send(), for the first message in a chat the bot has just been added to."""
    for delay in (*JOIN_RETRY_DELAYS, None):
        try:
            return await send(bot, chat_id, message)
        except Forbidden as e:
            if delay is None or "not a member" not in str(e).lower():
                raise
            await asyncio.sleep(delay)


async def reply(update: Update, text: str, keyboard=None):
    """Answer a command in the chat it came from. Telegram has no private replies in groups."""
    await send(
        update.get_bot(),
        update.effective_chat.id,
        Outgoing(text, keyboard, silent=False),
    )


# ---------------------------------------------------------------- who's who


def can_post(member: ChatMember, chat_type: str) -> bool:
    """Whether the bot, as this member of the chat, can post the daily message."""
    status = member.status
    if chat_type == ChatType.CHANNEL:
        return status == ChatMemberStatus.ADMINISTRATOR and bool(
            getattr(member, "can_post_messages", False)
        )
    if status in (ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR):
        return True
    if status == ChatMemberStatus.RESTRICTED:
        return bool(getattr(member, "is_member", False)) and bool(
            getattr(member, "can_send_messages", False)
        )
    return False


async def is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Whoever sent this update may change the chat's daily messages.

    - In a channel, only admins can post, so a command posted there is from one.
    - An anonymous group admin's messages come from the group itself.
    - Anyone else is looked up.
    """
    chat = update.effective_chat
    if chat is None or chat.type == ChatType.PRIVATE:
        return False
    if update.channel_post is not None:
        return True
    message = update.message
    if message is not None and message.sender_chat is not None and message.sender_chat.id == chat.id:
        return True
    user = update.effective_user
    if user is None:
        return False
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
    except TelegramError as e:
        logger.warning(f"Couldn't check whether {user.id} is an admin of {chat.id}: {e}")
        return False
    return member.status in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR)


# ---------------------------------------------------------------- the chat's row


def cap_for(chat_id) -> int:
    return channel_max(str(chat_id))


def chat_labels(chat: Chat) -> dict:
    """The columns that describe a chat, refreshed whenever the bot sees it."""
    return {
        "chat_type": chat.type,
        "chat_title": chat.title,
        "chat_username": chat.username,
    }


def start_daily(bot_id: int, chat: Chat) -> dict:
    """Turn daily messages on in a chat, new or stopped, and return its row.

    A new chat starts at the first hadith with one hadith and one name a day; a
    stopped one carries on from where it stopped, with its settings.
    """
    existing = db.get_telegram_chat(bot_id, str(chat.id))
    values = {**chat_labels(chat), "stopped_at": None, "stopped_reason": None}
    if existing is None:
        values.update(
            last_hadith_no=1,
            last_name_no=1,
            last_book_id=1,
            last_chapter_id=1,
            hadiths_per_day=1,
            names_per_day=1,
        )
    db.save_telegram_chat(bot_id, str(chat.id), values)
    row = db.get_telegram_chat(bot_id, str(chat.id))
    return row or {**(existing or {}), **values, "chat_id": str(chat.id)}


# ---------------------------------------------------------------- added and removed


async def on_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The bot was added to a chat, removed from it, or had its rights changed."""
    change = update.my_chat_member
    if change is None or change.chat.type == ChatType.PRIVATE:
        return
    chat = change.chat
    could = can_post(change.old_chat_member, chat.type)
    can = can_post(change.new_chat_member, chat.type)
    bot_id = context.bot.id

    if could and not can:
        # Removed, or no longer allowed to post. Stopped as bot_removed either
        # way, so it starts again by itself if the bot is added back.
        if db.stop_telegram_chat(bot_id, str(chat.id), BOT_REMOVED):
            logger.info(f"Removed from {chat.title} ({chat.id}); stopped its daily messages")
        return

    if can and not could:
        logger.info(f"Added to {chat.type} {chat.title} ({chat.id})")
        row = db.get_telegram_chat(bot_id, str(chat.id))
        if row is not None and row.get("stopped_reason") == BOT_REMOVED:
            db.resume_telegram_chat(bot_id, str(chat.id), only_reason=BOT_REMOVED)
            db.save_telegram_chat(bot_id, str(chat.id), chat_labels(chat))
            await send_after_joining(
                context.bot, chat.id, Outgoing(welcome_back_text(chat.type), silent=False)
            )
            return
        if row is not None and not row.get("stopped_at"):
            return  # already on; it only got a permission back
        await send_after_joining(
            context.bot,
            chat.id,
            Outgoing(welcome_text(chat.type), welcome_keyboard(), silent=False),
        )


async def on_migrate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A group became a supergroup, which gives it a new chat id. Follow it."""
    message = update.effective_message
    if message is None or message.migrate_to_chat_id is None:
        return
    moved = db.move_telegram_chat(
        context.bot.id, str(message.chat.id), str(message.migrate_to_chat_id)
    )
    if moved:
        logger.info(f"Chat {message.chat.id} is now {message.migrate_to_chat_id}")


# ---------------------------------------------------------------- admin commands


async def cmd_setup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Start daily messages here (or again), and show the settings with their buttons."""
    chat = update.effective_chat
    if chat.type == ChatType.PRIVATE:
        await reply(update, start_private_text(context.bot.username))
        return
    if not await is_admin(update, context):
        await reply(update, not_admin_text(chat.type))
        return
    row = start_daily(context.bot.id, chat)
    cap = cap_for(chat.id)
    await reply(update, settings_text(row, cap), settings_keyboard(row, cap))


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat.type == ChatType.PRIVATE:
        return
    if not await is_admin(update, context):
        await reply(update, not_admin_text(chat.type))
        return
    db.stop_telegram_chat(context.bot.id, str(chat.id), STOPPED_BY_ADMIN)
    await reply(update, stopped_text(chat.type))


STARTFROM_USAGE = (
    "Type the book and chapter numbers after /startfrom, like this: /startfrom 1 3\n"
    "You can add a hadith number too: /startfrom 1 3 25\n\n"
    "The numbers are at https://hadithbot.app/books"
)


async def cmd_startfrom(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Move the chat's place to a book and chapter (and hadith, if given)."""
    chat = update.effective_chat
    if chat.type == ChatType.PRIVATE:
        return
    if not await is_admin(update, context):
        await reply(update, not_admin_text(chat.type))
        return
    args = context.args or []
    if not 2 <= len(args) <= 3 or not all(a.isdigit() for a in args):
        await reply(update, STARTFROM_USAGE)
        return
    book, chapter = int(args[0]), int(args[1])
    hadith = int(args[2]) if len(args) == 3 else None
    existing = start_daily(context.bot.id, chat)
    book, chapter, hadith_no = resolve_start_position(existing, book, chapter, hadith)
    db.save_telegram_chat(
        context.bot.id,
        str(chat.id),
        {"last_book_id": book, "last_chapter_id": chapter, "last_hadith_no": hadith_no},
    )
    await reply(
        update,
        f"The next daily message here starts from book {book}, chapter {chapter}"
        + (f", hadith {hadith}" if hadith else "")
        + ". If that chapter doesn't exist, it starts from the next one that does.",
    )


async def cmd_sendnow(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send today's message now, to test. Only the bot's owner (TELEGRAM_OWNER_ID).

    In a group: that group. Anywhere, with a chat id after it: that chat, which
    is how to test in a channel (/sendnow -100123...).
    """
    user = update.effective_user
    if user is None or owner_id() is None or user.id != owner_id():
        return
    args = context.args or []
    target = args[0] if args else str(update.effective_chat.id)
    delivered = await run_broadcast(context.application, only_chat_id=target)
    await reply(update, f"Sent to {delivered} chat(s).")


# ---------------------------------------------------------------- settings buttons


async def on_settings_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Start, Stop, or one of the settings buttons, pressed by an admin."""
    query = update.callback_query
    chat = update.effective_chat
    if query is None or chat is None:
        return
    if not await is_admin(update, context):
        await query.answer(not_admin_text(chat.type), show_alert=True)
        return

    bot_id = context.bot.id
    data = query.data or ""
    if data == DELETE:
        await query.answer()
        await query.delete_message()
        return
    if data == STOP:
        db.stop_telegram_chat(bot_id, str(chat.id), STOPPED_BY_ADMIN)
        row = db.get_telegram_chat(bot_id, str(chat.id)) or {
            "chat_type": chat.type,
            "stopped_at": "never started",
        }
        answer = "Daily messages are off."
    else:
        row = start_daily(bot_id, chat)
        answer = "Daily messages are on."
        setting = parse_setting(data)
        if setting is not None:
            column, value = setting
            if column in ("hadiths_per_day", "names_per_day"):
                saved = max(1, min(value, cap_for(chat.id)))
            else:
                saved = bool(value)
            db.save_telegram_chat(bot_id, str(chat.id), {column: saved})
            row = {**row, column: saved}
            answer = "Saved."

    await query.answer(answer)
    cap = cap_for(chat.id)
    try:
        await query.edit_message_text(
            settings_text(row, cap),
            parse_mode=ParseMode.HTML,
            reply_markup=settings_keyboard(row, cap),
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except BadRequest as e:
        if "not modified" not in str(e).lower():  # pressing the ticked choice again
            raise


# ---------------------------------------------------------------- for everyone


async def cmd_hadith(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A random hadith, following this chat's weak-hadith setting."""
    chat = update.effective_chat
    row = db.get_telegram_chat(context.bot.id, str(chat.id)) if chat.type != ChatType.PRIVATE else None
    hadith = db.get_random_hadith(skip_weak=bool((row or {}).get("skip_weak_hadiths")))
    if not hadith:
        await reply(update, "A hadith couldn't be loaded just now. Please try again in a minute.")
        return
    chat_id = chat.id if chat.type != ChatType.PRIVATE else None
    for message in hadith_messages(hadith, None, context.bot.username, chat_id):
        message.silent = False
        await send(context.bot, chat.id, message)


async def cmd_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    names: list[Name] = context.application.bot_data["names"]
    await reply(update, names_text([random.choice(names)]))


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, help_text())


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/start: a report link in a private chat, or a hello anywhere else."""
    chat = update.effective_chat
    if chat.type != ChatType.PRIVATE:
        if context.args:
            # Telegram sends "/start <parameter>" when the bot is added from an
            # "Add to group" link. on_my_chat_member has already said hello.
            return
        row = db.get_telegram_chat(context.bot.id, str(chat.id))
        if row is None or row.get("stopped_at"):
            await reply(update, welcome_text(chat.type), welcome_keyboard())
        else:
            await reply(update, help_text())
        return

    payload = (context.args or [""])[0]
    report = parse_report_payload(payload)
    if report is None:
        await reply(update, start_private_text(context.bot.username))
        return
    hadith_id, from_chat = report
    hadith = None
    try:
        hadith = db.get_hadith_by_id(hadith_id)
    except Exception:
        logger.error(f"Couldn't load hadith {hadith_id} for a report", exc_info=True)
    if not hadith:
        await reply(update, REPORT_NOT_FOUND)
        return
    context.user_data["report"] = {"hadith_id": hadith_id, "chat_id": from_chat}
    await reply(update, report_prompt_text(hadith))


async def cmd_skip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send the pending report with no note."""
    if update.effective_chat.type == ChatType.PRIVATE and context.user_data.get("report"):
        await save_report(update, context, None)


async def on_private_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A message in a private chat: the note for a pending report, if there is one."""
    if context.user_data.get("report"):
        await save_report(update, context, (update.message.text or "").strip()[:500] or None)
    else:
        await reply(update, start_private_text(context.bot.username))


async def save_report(update: Update, context: ContextTypes.DEFAULT_TYPE, reason: Optional[str]):
    pending = context.user_data.pop("report")
    user = update.effective_user
    hadith_id = pending["hadith_id"]
    chat_id = pending.get("chat_id")
    chat_title = None
    if chat_id:
        row = db.get_telegram_chat(context.bot.id, chat_id)
        chat_title = (row or {}).get("chat_title")
    try:
        db.save_hadith_flag(
            hadith_id=hadith_id,
            user_id=str(user.id),
            reason=reason,
            guild_id=None,
            guild_name=f"Telegram: {chat_title}" if chat_title else "Telegram",
            channel_id=chat_id,
            platform="telegram",
        )
    except Exception:
        logger.error(f"Failed to save a Telegram report on hadith {hadith_id}", exc_info=True)
        context.user_data["report"] = pending  # let them try sending it again
        await reply(update, REPORT_FAILED)
        return
    await reply(update, REPORT_SAVED)
    # After the reader's reply, and in its own try: the report is already saved.
    try:
        await alert_maintainer(hadith_id, user, reason, chat_title)
    except Exception:
        logger.error(f"Saved a report on hadith {hadith_id} but couldn't alert", exc_info=True)


async def alert_maintainer(hadith_id: int, user, reason: Optional[str], chat_title: Optional[str]):
    """Post the report where the stale-channel alerts go (a Discord webhook)."""
    webhook = os.environ.get("DISCORD_ALERT_WEBHOOK")
    if not webhook:
        logger.info(f"Report on hadith {hadith_id} saved; DISCORD_ALERT_WEBHOOK isn't set")
        return
    who = f"@{user.username}" if user.username else user.full_name
    body = compose_flag_alert(
        db.get_hadith_by_id(hadith_id),
        hadith_id,
        str(user.id),
        reason,
        f"Telegram: {chat_title}" if chat_title else "a private chat on Telegram",
        db.count_hadith_flags(hadith_id),
        reporter=f"{who} on Telegram",
    )
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        async with session.post(
            webhook, json={"content": body, "allowed_mentions": {"parse": []}}
        ) as r:
            if r.status >= 300:
                raise RuntimeError(f"Webhook returned {r.status}")


# ---------------------------------------------------------------- 6 PM


async def daily_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_broadcast(context.application)


async def run_broadcast(app: Application, only_chat_id: Optional[str] = None) -> int:
    """Post today's message to every chat that's on (or just one). Returns how many got it."""
    bot = app.bot
    try:
        rows = db.get_telegram_chats(bot.id)
    except Exception:
        logger.error("Couldn't load the chats to post to", exc_info=True)
        return 0
    if only_chat_id is not None:
        rows = [r for r in rows if str(r["chat_id"]) == str(only_chat_id)]

    names: list[Name] = app.bot_data["names"]
    daily_ayah: DailyAyah = app.bot_data["daily_ayah"]
    limits = load_custom_limits()
    today = datetime.now(TORONTO).date()
    delivered = 0
    for row in rows:
        # Each chat on its own, so one failure can't stop the rest.
        try:
            if await deliver(bot, row, names, daily_ayah, limits, today):
                delivered += 1
        except Exception:
            logger.error(f"Failed to post today's message in {row.get('chat_id')}", exc_info=True)
    logger.info(f"Daily message sent to {delivered} of {len(rows)} Telegram chat(s)")
    return delivered


async def deliver(bot, row: dict, names, daily_ayah: DailyAyah, limits, today) -> bool:
    """Post one chat's day and save where it's up to. False if nothing went out."""
    chat_id = str(row["chat_id"])
    plan = plan_day(row, names, channel_max(chat_id, limits))
    if plan.next_position is None:
        hadith_no, book, chapter = plan.start
        logger.error(f"No hadith found for {chat_id} at book {book}, chapter {chapter}, hadith {hadith_no}")
        return False
    ayah = await daily_ayah.for_day(today) if ayah_on(row) else None

    try:
        await send_day(bot, chat_id, plan, ayah)
    except ChatMigrated as e:
        new_id = str(e.new_chat_id)
        db.move_telegram_chat(bot.id, chat_id, new_id)
        logger.info(f"Chat {chat_id} is now {new_id}; posting there")
        chat_id = new_id
        await send_day(bot, chat_id, plan, ayah)
    except Forbidden as e:
        # Kicked, or not allowed to post. Starts again by itself if added back.
        db.stop_telegram_chat(bot.id, chat_id, BOT_REMOVED)
        logger.info(f"Can't post in {chat_id} ({e}); stopped its daily messages")
        return False
    except BadRequest as e:
        if "chat not found" in str(e).lower():
            db.stop_telegram_chat(bot.id, chat_id, CHAT_DELETED)
            logger.info(f"Chat {chat_id} no longer exists; stopped its daily messages")
            return False
        raise

    next_hadith_no, book, chapter = plan.next_position
    values = {
        "last_hadith_no": next_hadith_no,
        "last_book_id": book,
        "last_chapter_id": chapter,
        "last_name_no": plan.next_name_no,
        "last_sent_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        values["member_count"] = await bot.get_chat_member_count(chat_id)
    except TelegramError:
        pass  # a nice-to-have for the site's numbers, not worth failing over
    db.save_telegram_chat(bot.id, chat_id, values)
    return True


async def send_day(bot, chat_id: str, plan, ayah) -> None:
    for message in day_messages(plan, ayah, bot.username, chat_id):
        await send(bot, chat_id, message)


# ---------------------------------------------------------------- putting it together


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Error handling a Telegram update", exc_info=context.error)


def build_application(token: str) -> Application:
    """The bot with every handler and the 6 PM job, not yet started."""
    app = (
        ApplicationBuilder()
        .token(token)
        # Paces sends to Telegram's limits (about 20 messages a minute in one
        # group) and waits out any "slow down" it gets back, up to 3 times.
        .rate_limiter(AIORateLimiter(max_retries=3))
        .build()
    )
    app.bot_data["names"] = load_names()
    app.bot_data["daily_ayah"] = DailyAyah()

    app.add_handler(ChatMemberHandler(on_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.StatusUpdate.MIGRATE, on_migrate))
    for name, callback in (
        ("setup", cmd_setup),
        ("stop", cmd_stop),
        ("startfrom", cmd_startfrom),
        ("sendnow", cmd_sendnow),
        ("hadith", cmd_hadith),
        ("name", cmd_name),
        ("help", cmd_help),
        ("start", cmd_start),
        ("skip", cmd_skip),
    ):
        app.add_handler(CommandHandler(name, callback, filters=COMMAND_UPDATES))
    app.add_handler(CallbackQueryHandler(on_settings_button, pattern=r"^s:"))
    app.add_handler(
        MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_private_text)
    )
    app.add_error_handler(on_error)

    app.job_queue.run_daily(daily_job, SEND_AT, name="daily-message")
    return app


async def announce(app: Application) -> None:
    """Set the command menus and the bot's description. Run once after start-up."""
    bot = app.bot
    everyone = [
        BotCommand("hadith", "Post a random hadith"),
        BotCommand("name", "Post a random name of Allah"),
        BotCommand("help", "What this bot does and how to use it"),
    ]
    admins = [
        BotCommand("setup", "Start daily messages here, or change how many you get"),
        BotCommand("stop", "Stop daily messages here"),
        BotCommand("startfrom", "Start from a book and chapter, e.g. /startfrom 1 3"),
        *everyone,
    ]
    try:
        await bot.set_my_commands(everyone, scope=BotCommandScopeAllPrivateChats())
        await bot.set_my_commands(everyone, scope=BotCommandScopeAllGroupChats())
        await bot.set_my_commands(admins, scope=BotCommandScopeAllChatAdministrators())
        await bot.set_my_short_description(SHORT_DESCRIPTION)
        await bot.set_my_description(DESCRIPTION)
    except TelegramError as e:
        # Telegram rate-limits these; a restart loop in development can hit it.
        logger.warning(f"Couldn't update the command menu or description: {e}")
    logger.info(f"Telegram bot @{bot.username} ({bot.id}) is running")


def main() -> None:
    """Run the bot by itself with long polling (`make dev-telegram`)."""
    from dotenv import load_dotenv

    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per poll otherwise
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_TOKEN is not set")
    app = build_application(token)
    app.post_init = announce
    app.run_polling(allowed_updates=ALLOWED_UPDATES)


if __name__ == "__main__":
    main()
