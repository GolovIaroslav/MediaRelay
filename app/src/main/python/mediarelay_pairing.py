"""One-time, private-chat Telegram pairing. No message is ever sent by pairing."""

import json
import secrets
import time

from mediarelay_telegram import (
    TelegramFailure,
    _json_call,
    find_pairing_chat,
    get_bot_identity,
    get_recent_updates,
)

TTL_SECONDS = 15 * 60


def begin_pairing(token):
    """Validate the bot, reject webhooks, create an unpredictable one-time nonce."""
    try:
        bot = get_bot_identity(token)
        webhook = _json_call(token, "getWebhookInfo", {})
        if not isinstance(webhook, dict) or not isinstance(webhook.get("url"), str):
            raise TelegramFailure("unexpected_response")
        if webhook["url"]:
            raise TelegramFailure("webhook_conflict")
        return json.dumps({
            "status": "await_start",
            "username": bot["username"],
            "nonce": secrets.token_urlsafe(24),
            "created_at": int(time.time()),
        })
    except TelegramFailure as exc:
        return json.dumps({"status": str(exc)})


def finish_pairing(token, nonce, created_at):
    """Only the user who starts the bot with this nonce may become the destination."""
    now = int(time.time())
    if (
        not isinstance(created_at, int) or isinstance(created_at, bool)
        or created_at > now + 30 or now - created_at > TTL_SECONDS
    ):
        return json.dumps({"status": "expired"})
    try:
        webhook = _json_call(token, "getWebhookInfo", {})
        if not isinstance(webhook, dict) or not isinstance(webhook.get("url"), str):
            raise TelegramFailure("unexpected_response")
        if webhook["url"]:
            raise TelegramFailure("webhook_conflict")
        chat_id = find_pairing_chat(get_recent_updates(token), nonce, created_at)
        if chat_id is None:
            return json.dumps({"status": "not_found"})
        return json.dumps({"status": "verified", "chat_id": chat_id})
    except TelegramFailure as exc:
        return json.dumps({"status": str(exc)})
