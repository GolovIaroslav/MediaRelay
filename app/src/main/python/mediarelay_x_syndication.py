"""Read a single public X embed and download its verified media.

The syndication endpoint is undocumented and may stop working. This module
never sends Instagram cookies or Telegram credentials to X or media hosts.
"""

import json
from pathlib import Path
import re
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

MAX_METADATA = 256 * 1024
MAX_BYTES = 48 * 1024 * 1024
MAX_ITEMS = 10
MAX_SECONDS = 90
TIMEOUT = (8, 18)
_TWEET = re.compile(r"https://x\.com/i/status/([0-9]{6,24})\Z")


class XFetchFailure(Exception):
    pass


def _unified_card_media(card):
    """Recover ordered media stored in X's unified_card instead of mediaDetails.

    The card is already part of the same bounded first-party HTTPS response.
    Resolve only explicitly referenced media; never guess album order.
    """
    if not isinstance(card, dict) or card.get("name") != "unified_card":
        return []
    values = card.get("binding_values")
    binding = values.get("unified_card") if isinstance(values, dict) else None
    raw = binding.get("string_value") if isinstance(binding, dict) else None
    if not isinstance(raw, str) or len(raw) > MAX_METADATA:
        raise XFetchFailure("unavailable")
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        raise XFetchFailure("unavailable") from None
    if not isinstance(payload, dict):
        raise XFetchFailure("unavailable")
    entities = payload.get("media_entities")
    if entities is None:
        return []
    if not isinstance(entities, dict) or len(entities) > MAX_ITEMS:
        raise XFetchFailure("unavailable")
    if not entities:
        return []
    components = payload.get("components")
    objects = payload.get("component_objects")
    if (not isinstance(components, list) or len(components) > 64
            or not isinstance(objects, dict)):
        raise XFetchFailure("unavailable")
    ordered = []
    for key in components:
        item = objects.get(key) if isinstance(key, str) else None
        if not isinstance(item, dict):
            raise XFetchFailure("unavailable")
        if item.get("type") != "media":
            continue
        data = item.get("data")
        media_id = data.get("id") if isinstance(data, dict) else None
        media = entities.get(media_id) if isinstance(media_id, str) else None
        if not isinstance(media, dict):
            raise XFetchFailure("unavailable")
        ordered.append(media)
    if len(ordered) != len(entities):
        raise XFetchFailure("unavailable")
    return ordered


def _verified_url(value, kind):
    if not isinstance(value, str) or not 1 <= len(value) <= 4096:
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if (parts.scheme != "https" or parts.username or parts.password
                or parts.port not in (None, 443) or parts.fragment
                or not parts.path.startswith("/")):
            return None
    except ValueError:
        return None
    if kind == "image":
        if host != "pbs.twimg.com" or not parts.path.startswith("/media/"):
            return None
        if not re.fullmatch(r"/media/[A-Za-z0-9_-]+(?:\.(?:jpe?g|png|webp))?",
                            parts.path, re.IGNORECASE):
            return None
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        if set(query) - {"format", "name"}:
            return None
        query["name"] = "orig"
        return urlunsplit(("https", host, parts.path, urlencode(query), ""))
    if kind == "video":
        if host != "video.twimg.com" or not parts.path.endswith(".mp4"):
            return None
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+\.mp4", parts.path):
            return None
        # The official X video CDN and public embed metadata may append a
        # numeric transcoding tag. Reject arbitrary query strings and hosts.
        query = parse_qsl(parts.query, keep_blank_values=True)
        if (".." in parts.path or
                (query and (len(query) != 1 or query[0][0] != "tag"
                            or not re.fullmatch(r"[0-9]{1,3}", query[0][1])))):
            return None
        return value
    return None


def _metadata(tweet_id):
    try:
        with requests.get(
            "https://cdn.syndication.twimg.com/tweet-result",
            params={"id": tweet_id, "lang": "en", "token": "0"},
            headers={"User-Agent": "Googlebot"}, timeout=TIMEOUT,
            allow_redirects=False, stream=True,
        ) as response:
            if response.status_code != 200:
                raise XFetchFailure("unavailable")
            length = response.headers.get("Content-Length", "")
            if length.isdecimal() and int(length) > MAX_METADATA:
                raise XFetchFailure("unavailable")
            chunks = []
            count = 0
            for chunk in response.iter_content(chunk_size=8192):
                count += len(chunk)
                if count > MAX_METADATA:
                    raise XFetchFailure("unavailable")
                chunks.append(chunk)
            post = json.loads(b"".join(chunks))
    except (OSError, requests.RequestException, ValueError, TypeError):
        raise XFetchFailure("unavailable") from None
    if (not isinstance(post, dict) or post.get("__typename") != "Tweet"
            or post.get("id_str") != tweet_id):
        raise XFetchFailure("unavailable")
    # X exposes only a preview plus an ID for long-form note tweets in this
    # public embed. A successful teaser must not block full-text fallback.
    note = post.get("note_tweet")
    if isinstance(note, dict) and note.get("id"):
        raise XFetchFailure("unavailable")
    text = post.get("text", "")
    if not isinstance(text, str) or len(text) > 20000:
        raise XFetchFailure("text_too_long")
    details = post.get("mediaDetails") or []
    if not isinstance(details, list) or len(details) > MAX_ITEMS:
        raise XFetchFailure("unavailable")
    if not details:
        details = _unified_card_media(post.get("card"))
    if not details:
        # Sometimes the embed flags attached media without giving its
        # complete mediaDetails. Never mislabel such a post as text-only:
        # allow the next extractor to recover the missing media.
        entities = post.get("entities")
        tagged = entities.get("media") if isinstance(entities, dict) else None
        if post.get("video") or post.get("photos") or tagged:
            raise XFetchFailure("unavailable")
    return text, details, post.get("video")


def _media_candidates(item, fallback_video):
    kind = item.get("type")
    if kind == "photo":
        url = _verified_url(item.get("media_url_https"), "image")
        return [(url, "image")] if url else []
    if kind not in {"video", "animated_gif"}:
        return []
    info = item.get("video_info")
    if not isinstance(info, dict):
        info = fallback_video if isinstance(fallback_video, dict) else {}
    variants = info.get("variants")
    if not isinstance(variants, list):
        return []
    ranked = sorted(
        (v for v in variants if isinstance(v, dict)
         and v.get("content_type") == "video/mp4"),
        key=lambda v: v.get("bitrate", 0)
        if isinstance(v.get("bitrate", 0), int) else 0,
        reverse=True,
    )
    return [(url, "video") for v in ranked
            if (url := _verified_url(v.get("url"), "video"))]


def _download(candidates, base, remaining, deadline):
    exceeded = False
    for url, kind in candidates:
        if time.monotonic() >= deadline:
            break
        stage = base.with_suffix(".part")
        try:
            with requests.get(url, headers={
                "User-Agent": "Mozilla/5.0", "Referer": "https://platform.twitter.com/",
            }, timeout=TIMEOUT, allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    continue
                length = response.headers.get("Content-Length", "")
                if length.isdecimal() and int(length) > remaining:
                    exceeded = True
                    continue
                total = 0
                signature = bytearray()
                with stage.open("wb") as output:
                    for chunk in response.iter_content(chunk_size=65536):
                        if time.monotonic() >= deadline:
                            raise XFetchFailure("unavailable")
                        total += len(chunk)
                        if total > remaining:
                            exceeded = True
                            raise XFetchFailure("too_large")
                        if len(signature) < 12:
                            signature.extend(chunk[:12 - len(signature)])
                        output.write(chunk)
                if kind == "video" and len(signature) >= 8 and signature[4:8] == b"ftyp":
                    extension = ".mp4"
                elif kind == "image" and signature.startswith(b"\xff\xd8"):
                    extension = ".jpg"
                elif kind == "image" and signature.startswith(b"\x89PNG\r\n\x1a\n"):
                    extension = ".png"
                elif kind == "image" and signature[:4] == b"RIFF" and signature[8:12] == b"WEBP":
                    extension = ".webp"
                else:
                    continue
                if total:
                    destination = base.with_suffix(extension)
                    stage.replace(destination)
                    return destination
        except XFetchFailure as error:
            if str(error) == "too_large":
                continue
            raise
        except (OSError, requests.RequestException):
            continue
        finally:
            stage.unlink(missing_ok=True)
    raise XFetchFailure("too_large" if exceeded else "unavailable")


def download_x_post(url, directory):
    match = _TWEET.fullmatch(url) if isinstance(url, str) else None
    if not match:
        raise XFetchFailure("invalid_post")
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise XFetchFailure("invalid_cache")
    text, details, video = _metadata(match.group(1))
    deadline = time.monotonic() + MAX_SECONDS
    remaining = MAX_BYTES
    files = []
    animations = []
    for position, item in enumerate(details, 1):
        if not isinstance(item, dict):
            raise XFetchFailure("unavailable")
        variants = _media_candidates(item, video)
        if not variants:
            raise XFetchFailure("unavailable")
        saved = _download(variants, root / str(position), remaining, deadline)
        files.append(str(saved))
        remaining -= saved.stat().st_size
        if item.get("type") == "animated_gif":
            animations.append(str(saved))
    return {"files": files, "text": text, "animations": animations,
            "music_seen": False}
