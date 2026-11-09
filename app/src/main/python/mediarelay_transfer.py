"""Fail-safe Telegram media upload facade: sanitized JSON outcomes only."""

import json

from mediarelay_telegram import TelegramFailure, send_file, send_media_group, send_long_text


def send_verified_file(token, chat_id, file_path, caption, animated=False):
    """Media-only upload; reject attempts to put text beside media."""
    if caption:
        return json.dumps({"status": "invalid_caption"})
    try:
        reply = (send_file(token, chat_id, file_path, "", animated=True)
                 if animated is True else send_file(token, chat_id, file_path, ""))
        if reply.get("status") != "sent":
            return json.dumps({"status": "delivery_uncertain"})
        return json.dumps({"status": "sent"})
    except TelegramFailure as failure:
        return json.dumps({"status": str(failure)})
    except Exception:
        return json.dumps({"status": "delivery_uncertain"})



def send_verified_album(token, chat_id, encoded_paths, caption):
    """Media-only album; post text is a separate, later message."""
    if caption:
        return json.dumps({"status": "invalid_caption"})
    try:
        paths = json.loads(encoded_paths)
    except (ValueError, TypeError):
        return json.dumps({"status": "invalid_album"})
    if (not isinstance(paths, list) or not 2 <= len(paths) <= 10
            or any(not isinstance(path, str) for path in paths)):
        return json.dumps({"status": "invalid_album"})
    try:
        result = send_media_group(token, chat_id, paths, "")
        if result.get("status") == "sent" and result.get("count") == len(paths):
            return json.dumps({"status": "sent"})
        return json.dumps({"status": "delivery_uncertain"})
    except TelegramFailure as failure:
        return json.dumps({"status": str(failure)})
    except Exception:
        return json.dumps({"status": "delivery_uncertain"})



def send_verified_text(token, chat_id, text):
    """Only the Android paired/consented worker may request outbound text."""
    try:
        result = send_long_text(token, chat_id, text)
        return json.dumps({"status": "sent" if result.get("status") == "sent"
                           else "delivery_uncertain"})
    except TelegramFailure as failure:
        return json.dumps({"status": str(failure)})
    except Exception:
        return json.dumps({"status": "delivery_uncertain"})
