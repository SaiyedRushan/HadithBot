"""Send a Telegram message from outside the Telegram bot.

The Discord bot's /bismillah flag-reply uses this to answer people who reported
a hadith from Telegram: it runs in the Discord container, which has no
python-telegram-bot Application of its own, so it calls the Bot API directly.
TELEGRAM_TOKEN comes from the same .env both containers read.
"""

import logging
import os
from typing import Optional

import aiohttp

logger = logging.getLogger("HadithBot")

API = "https://api.telegram.org/bot{token}/sendMessage"


async def send_telegram_message(
    chat_id: str, html_text: str, token: Optional[str] = None
) -> bool:
    """Post ``html_text`` to a Telegram chat. True if Telegram accepted it.

    A person's private chat with the bot has the same id as the person, so a
    reporter's user id is where their reply goes. Telegram refuses (403) if
    they have since blocked the bot, which comes back here as False.
    """
    token = token or os.environ.get("TELEGRAM_TOKEN")
    if not token:
        logger.warning("TELEGRAM_TOKEN isn't set, so a Telegram reply couldn't be sent")
        return False
    payload = {
        "chat_id": chat_id,
        "text": html_text,
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(API.format(token=token), json=payload) as r:
                if r.status != 200:
                    logger.info(f"Telegram refused a message to {chat_id}: {await r.text()}")
                return r.status == 200
    except aiohttp.ClientError as e:
        logger.warning(f"Couldn't reach Telegram to message {chat_id}: {e}")
        return False
