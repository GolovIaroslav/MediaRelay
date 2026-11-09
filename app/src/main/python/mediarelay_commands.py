"""Strict /translate command intake for a paired private Telegram bot.

Only update identifiers and whitelisted command flags cross into Kotlin.
Incoming chat text, credentials and messages from any other user are never
returned by this bridge and never stored.
"""

import json
import re

from mediarelay_telegram import TelegramFailure, _json_call, _private_chat, _token

_BOT_USERNAME = re.compile(r"[A-Za-z0-9_]{5,32}\Z")
_MAX_UPDATE_ID = 2**63 - 2


def classify_updates(updates, chat_id, bot_username, enabled_after):
    """Return ordered {id, translate} items, never raw message contents."""
    _private_chat(chat_id)
    if (not isinstance(bot_username, str)
            or not _BOT_USERNAME.fullmatch(bot_username)
            or not isinstance(enabled_after, int) or enabled_after <= 0):
        raise TelegramFailure("invalid_settings")
    if not isinstance(updates, list) or len(updates) > 25:
        raise TelegramFailure("invalid_updates")

    seen = set()
    result = []
    for update in updates:
        if not isinstance(update, dict):
            continue
        update_id = update.get("update_id")
        if (not isinstance(update_id, int) or isinstance(update_id, bool)
                or not 0 <= update_id <= _MAX_UPDATE_ID
                or update_id in seen):
            continue
        seen.add(update_id)
        message = update.get("message")
        if not isinstance(message, dict):
            message = {}
        chat = message.get("chat")
        sender = message.get("from")
        chat = chat if isinstance(chat, dict) else {}
        sender = sender if isinstance(sender, dict) else {}
        text = message.get("text")
        timestamp = message.get("date")
        candidate = isinstance(text, str) and (
            text.lower() in ("/translate", "/t",
                             "/translate@" + bot_username.lower(),
                             "/t@" + bot_username.lower())
        )
        authorized = (
            chat.get("type") == "private"
            and chat.get("id") == chat_id
            and sender.get("id") == chat_id
            and sender.get("is_bot") is not True
            and isinstance(timestamp, int)
            and not isinstance(timestamp, bool)
            and timestamp >= enabled_after
        )
        result.append({"id": update_id, "translate": bool(candidate and authorized)})

    return sorted(result, key=lambda item: item["id"])


def poll_commands(token, offset, chat_id, bot_username, enabled_after,
                  wait_seconds=0):
    """One bounded short/long poll; no webhook changes, no Telegram send."""
    _token(token)
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= _MAX_UPDATE_ID:
        raise TelegramFailure("invalid_offset")
    if (isinstance(wait_seconds, bool) or not isinstance(wait_seconds, int)
            or not 0 <= wait_seconds <= 6):
        raise TelegramFailure("invalid_wait")
    raw = _json_call(token, "getUpdates", {
        "offset": offset,
        "limit": 25,
        "timeout": wait_seconds,
        "allowed_updates": ["message"],
    })
    return json.dumps({
        "status": "ok",
        "updates": classify_updates(raw, chat_id, bot_username, enabled_after),
    }, separators=(",", ":"))
