"""Telegram Bot API transport for a previously verified private chat.

No hosting, Telegram credentials or outbound calls are performed on import.
Callers must supply the bot token from Android Keystore-backed storage.
"""

import http.client
import json
import mimetypes
from pathlib import Path
import re
import secrets

HOST = "api.telegram.org"
FILE_MAX = 50 * 1024 * 1024
PHOTO_MAX = 10 * 1024 * 1024
JSON_MAX = 65536
TOKEN_RE = re.compile(r"^[0-9]{5,20}:[A-Za-z0-9_-]{20,100}$")
NAME_RE = re.compile(r"[^A-Za-z0-9._-]")


class TelegramFailure(Exception):
    """Only stable codes, never raw API responses or credentials."""


def _token(token):
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise TelegramFailure("invalid_token")
    return token


def _private_chat(chat_id):
    if isinstance(chat_id, bool) or not isinstance(chat_id, int):
        raise TelegramFailure("invalid_chat")
    if not 0 < chat_id < 2**63:
        raise TelegramFailure("invalid_chat")
    return chat_id


def _response(connection):
    response = connection.getresponse()
    if response.status >= 500:
        raise TelegramFailure("delivery_uncertain")
    if response.status != 200:
        raise TelegramFailure("telegram_rejected")
    raw = response.read(JSON_MAX + 1)
    if len(raw) > JSON_MAX:
        raise TelegramFailure("unexpected_response")
    try:
        reply = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise TelegramFailure("unexpected_response") from None
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        raise TelegramFailure("telegram_rejected")
    return reply.get("result")


def _json_call(token, method, fields):
    _token(token)
    if method not in {
        "getMe", "getUpdates", "getWebhookInfo", "sendMessage",
        "setMyCommands", "getMyCommands",
        "setChatMenuButton", "getChatMenuButton",
    }:
        raise TelegramFailure("invalid_method")
    body = json.dumps(fields, separators=(",", ":")).encode("utf-8")
    connection = http.client.HTTPSConnection(HOST, timeout=20)
    started = False
    try:
        started = True
        connection.request(
            "POST", f"/bot{token}/{method}", body=body,
            headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
        )
        return _response(connection)
    except TelegramFailure:
        raise
    except (OSError, TimeoutError, ValueError, http.client.HTTPException):
        raise TelegramFailure("delivery_uncertain" if started else "network_failed") from None
    finally:
        connection.close()


def get_bot_identity(token):
    """Validate a supplied token; never take a bot's identity from user input."""
    reply = _json_call(token, "getMe", {})
    if not isinstance(reply, dict) or reply.get("is_bot") is not True:
        raise TelegramFailure("invalid_bot")
    username = reply.get("username", "")
    if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
        raise TelegramFailure("invalid_bot")
    return {"username": username}


def get_recent_updates(token):
    """For pairing with a dedicated bot only. Never alters existing webhooks."""
    return _json_call(token, "getUpdates", {"limit": 100, "timeout": 0})


def setup_private_translate_menu(token, chat_id):
    """User-triggered command registration, checked against the Bot API.

    This changes Telegram command metadata. It sends no chat messages, never
    changes the webhook, and does not expose the token to other apps.
    https://core.telegram.org/bots/api#setmycommands
    https://core.telegram.org/bots/api#setchatmenubutton
    """
    _token(token)
    _private_chat(chat_id)
    scope = {"type": "chat", "chat_id": chat_id}
    commands = [
        {"command": "t", "description": "Быстрый перевод на русский"},
        {"command": "translate",
         "description": "Перевести последний текст на русский"},
    ]
    # A default list supports clients which have not refreshed the chat-scoped
    # list. The narrow scope ensures this specific private chat sees both too.
    # These are only public command *labels*; the handler still accepts input
    # solely from the paired private chat.
    for target_scope in ({"type": "default"}, scope):
        success = _json_call(token, "setMyCommands", {
            "commands": commands,
            "scope": target_scope,
        })
        if success is not True:
            raise TelegramFailure("menu_rejected")
    success = _json_call(token, "setChatMenuButton", {
        "chat_id": chat_id,
        "menu_button": {"type": "commands"},
    })
    if success is not True:
        raise TelegramFailure("menu_rejected")
    expected = {"t", "translate"}
    observed = []
    for target_scope in ({"type": "default"}, scope):
        found = _json_call(token, "getMyCommands", {
            "scope": target_scope,
        })
        if not isinstance(found, list):
            raise TelegramFailure("menu_unverified")
        observed.append({item.get("command") for item in found
                         if isinstance(item, dict)})
    menu = _json_call(token, "getChatMenuButton", {"chat_id": chat_id})
    if observed != [expected, expected] or not isinstance(menu, dict) \
            or menu.get("type") != "commands":
        raise TelegramFailure("menu_unverified")
    return json.dumps({"status": "configured", "verified": True},
                      separators=(",", ":"))


def find_pairing_chat(updates, nonce, created_after):
    """Accept only a recent /start <nonce> in a private chat from that same user."""
    if not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", nonce):
        raise TelegramFailure("invalid_nonce")
    if not isinstance(updates, list):
        return None
    for update in reversed(updates):
        if not isinstance(update, dict):
            continue
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        chat_id = chat.get("id")
        if (
            chat.get("type") == "private"
            and isinstance(chat_id, int) and not isinstance(chat_id, bool)
            and sender.get("id") == chat_id
            and message.get("text") == f"/start {nonce}"
            and isinstance(message.get("date"), int)
            and message["date"] >= created_after
        ):
            return _private_chat(chat_id)
    return None


def send_text(token, chat_id, text):
    _private_chat(chat_id)
    if not isinstance(text, str) or not 1 <= len(text) <= 4096:
        raise TelegramFailure("invalid_text")
    result = _json_call(token, "sendMessage", {"chat_id": chat_id, "text": text})
    if not isinstance(result, dict) or not isinstance(result.get("message_id"), int):
        raise TelegramFailure("unexpected_response")
    return {"status": "sent", "message_id": result["message_id"]}


def send_long_text(token, chat_id, text):
    """Send up to 20k characters without truncation or uncertain retries."""
    _token(token)
    _private_chat(chat_id)
    if not isinstance(text, str) or not text.strip() or len(text) > 20480:
        raise TelegramFailure("invalid_text")
    # 2000 code points occupy at most 4000 UTF-16 units (Telegram limit 4096).
    count = 0
    for start in range(0, len(text), 2000):
        try:
            send_text(token, chat_id, text[start:start + 2000])
        except TelegramFailure as failure:
            if str(failure) in {"delivery_uncertain", "unexpected_response"}:
                raise TelegramFailure("delivery_uncertain") from None
            raise TelegramFailure("partial_send" if count else str(failure)) from None
        count += 1
    return {"status": "sent", "count": count}


def _file_type(file):
    suffix = file.suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png"}:
        return "sendPhoto", "photo", "image/jpeg" if suffix in {".jpg", ".jpeg"} else "image/png", PHOTO_MAX
    if suffix == ".gif":
        return "sendAnimation", "animation", "image/gif", FILE_MAX
    if suffix == ".mp4":
        return "sendVideo", "video", "video/mp4", FILE_MAX
    return "sendDocument", "document", mimetypes.guess_type(file.name)[0] or "application/octet-stream", FILE_MAX


def send_file(token, chat_id, file_path, caption, animated=False):
    """Stream a single local file with exact Content-Length; never retry on uncertainty."""
    _token(token)
    _private_chat(chat_id)
    path = Path(file_path)
    if not path.is_file() or path.is_symlink():
        raise TelegramFailure("invalid_file")
    size = path.stat().st_size
    method, field, mime, max_size = _file_type(path)
    if animated:
        if animated is not True or path.suffix.lower() != ".mp4":
            raise TelegramFailure("invalid_animation")
        # Telegram GIF animations are silent MP4, accepted by sendAnimation.
        # https://core.telegram.org/bots/api#sendanimation
        method, field = "sendAnimation", "animation"
    if size <= 0 or size > max_size:
        raise TelegramFailure("size_limit")
    if not isinstance(caption, str) or len(caption) > 1024:
        raise TelegramFailure("invalid_caption")

    boundary = "MediaRelay" + secrets.token_hex(12)
    safe_name = NAME_RE.sub("_", path.name)[:100]
    fields = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{safe_name}\"\r\n"
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8")
    closing = f"\r\n--{boundary}--\r\n".encode("ascii")
    total = len(fields) + size + len(closing)

    connection = http.client.HTTPSConnection(HOST, timeout=60)
    started = False
    try:
        connection.putrequest("POST", f"/bot{token}/{method}")
        connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        connection.putheader("Content-Length", str(total))
        connection.endheaders()
        started = True
        connection.send(fields)
        with path.open("rb") as media:
            while chunk := media.read(64 * 1024):
                connection.send(chunk)
        connection.send(closing)
        result = _response(connection)
        if not isinstance(result, dict) or not isinstance(result.get("message_id"), int):
            raise TelegramFailure("unexpected_response")
        return {"status": "sent", "message_id": result["message_id"]}
    except TelegramFailure:
        raise
    except (OSError, TimeoutError, ValueError, http.client.HTTPException):
        raise TelegramFailure("delivery_uncertain" if started else "network_failed") from None
    finally:
        connection.close()



def send_media_group(token, chat_id, file_paths, caption):
    """Stream one Telegram photo/video album; never retry an uncertain upload."""
    _token(token)
    _private_chat(chat_id)
    if not isinstance(file_paths, (list, tuple)) or not 2 <= len(file_paths) <= 10:
        raise TelegramFailure("invalid_album")
    if not isinstance(caption, str) or len(caption) > 1024:
        raise TelegramFailure("invalid_caption")

    attachments, media, seen = [], [], set()
    total_bytes = 0
    for index, name in enumerate(file_paths):
        if not isinstance(name, str):
            raise TelegramFailure("invalid_file")
        path = Path(name)
        if not path.is_file() or path.is_symlink():
            raise TelegramFailure("invalid_file")
        canonical = path.resolve()
        if canonical in seen:
            raise TelegramFailure("invalid_album")
        seen.add(canonical)
        method, _, mime, limit = _file_type(path)
        if method not in {"sendPhoto", "sendVideo"}:
            raise TelegramFailure("unsupported_album")
        size = path.stat().st_size
        if size <= 0 or size > limit or size > 48 * 1024 * 1024 - total_bytes:
            raise TelegramFailure("size_limit")
        total_bytes += size
        attachments.append((path, mime, size))
        item = {
            "type": "photo" if method == "sendPhoto" else "video",
            "media": f"attach://file{index}",
        }
        if index == 0 and caption:
            item["caption"] = caption
        media.append(item)

    boundary = "MediaRelay" + secrets.token_hex(12)
    fields = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="media"\r\n\r\n'
        + json.dumps(media, separators=(",", ":"), ensure_ascii=False)
        + "\r\n"
    ).encode("utf-8")
    headers = []
    for index, (path, mime, _) in enumerate(attachments):
        safe_name = NAME_RE.sub("_", path.name)[:100]
        headers.append((
            f'--{boundary}\r\nContent-Disposition: form-data; '
            f'name="file{index}"; filename="{safe_name}"\r\n'
            f'Content-Type: {mime}\r\n\r\n'
        ).encode("utf-8"))
    closing = f'--{boundary}--\r\n'.encode("ascii")
    length = len(fields) + len(closing) + sum(
        len(header) + size + 2
        for header, (_, _, size) in zip(headers, attachments)
    )

    connection = http.client.HTTPSConnection(HOST, timeout=60)
    started = False
    try:
        connection.putrequest("POST", f"/bot{token}/sendMediaGroup")
        connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        connection.putheader("Content-Length", str(length))
        connection.endheaders()
        started = True
        connection.send(fields)
        for header, (path, _, _) in zip(headers, attachments):
            connection.send(header)
            with path.open("rb") as stream:
                while chunk := stream.read(64 * 1024):
                    connection.send(chunk)
            connection.send(b"\r\n")
        connection.send(closing)
        result = _response(connection)
        if (not isinstance(result, list) or len(result) != len(attachments)
                or any(not isinstance(item, dict)
                       or not isinstance(item.get("message_id"), int)
                       for item in result)):
            raise TelegramFailure("delivery_uncertain")
        return {"status": "sent", "count": len(result)}
    except TelegramFailure as failure:
        if started and str(failure) == "unexpected_response":
            raise TelegramFailure("delivery_uncertain") from None
        raise
    except (OSError, TimeoutError, ValueError, http.client.HTTPException):
        raise TelegramFailure("delivery_uncertain" if started else "network_failed") from None
    finally:
        connection.close()
