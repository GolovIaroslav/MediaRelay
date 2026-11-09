"""Bounded authenticated Instagram fallback for one post/reel.

Uses only the user's explicit MediaRelay WebView session. Cookie headers are
sent exclusively to the fixed instagram.com API host, never to media CDNs.
All media stays in the caller's app-private cache. No Telegram access.
"""

import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

import requests

MAX_BYTES = 48 * 1024 * 1024
MAX_METADATA = 512 * 1024
MAX_ITEMS = 10
MAX_DURATION = 90
TIMEOUT = (8, 18)
_SHORTCODE = re.compile(r"[A-Za-z0-9_-]{5,40}\Z")
_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def _shortcode_media_id(shortcode):
    """Decode Instagram's URL-safe base64 media identifier."""
    value = 0
    for char in shortcode:
        value = value * 64 + _ALPHABET.index(char)
    return value


class InstagramFetchFailure(Exception):
    """Only stable errors; no URLs, credentials or response body."""


def _media_url(url):
    if not isinstance(url, str) or not 1 <= len(url) <= 4096:
        return False
    if any(ord(ch) < 32 for ch in url):
        return False
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if (parsed.scheme != "https" or parsed.username or parsed.password
                or parsed.port not in (None, 443)):
            return False
    except ValueError:
        return False
    return any(host == base or host.endswith("." + base)
               for base in ("cdninstagram.com", "fbcdn.net"))


def _api_json(url, cookies):
    parts = urlsplit(url).path.strip("/").split("/")
    if len(parts) != 2 or parts[0] not in {"reel", "p"}:
        raise InstagramFetchFailure("unavailable")
    shortcode = parts[1]
    if not _SHORTCODE.fullmatch(shortcode):
        raise InstagramFetchFailure("unavailable")
    try:
        media_id = _shortcode_media_id(shortcode)
    except (TypeError, ValueError):
        raise InstagramFetchFailure("unavailable") from None
    if not isinstance(media_id, int) or not 0 < media_id < 2**63:
        raise InstagramFetchFailure("unavailable")

    headers = {
        "Accept": "*/*",
        "X-IG-App-ID": "936619743392459",
        "X-Requested-With": "XMLHttpRequest",
        "Cookie": "; ".join(f"{key}={value}" for key, value in cookies.items()),
    }
    if cookies.get("csrftoken"):
        headers["X-CSRFToken"] = cookies["csrftoken"]

    # Endpoint and host are fixed. No redirects that could forward cookies.
    endpoint = f"https://www.instagram.com/api/v1/media/{media_id}/info/"
    try:
        with requests.get(endpoint, headers=headers, timeout=TIMEOUT,
                          allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                raise InstagramFetchFailure("unavailable")
            chunks = []
            count = 0
            for chunk in response.iter_content(chunk_size=8192):
                count += len(chunk)
                if count > MAX_METADATA:
                    raise InstagramFetchFailure("unavailable")
                chunks.append(chunk)
            data = json.loads(b"".join(chunks))
    except InstagramFetchFailure:
        raise
    except Exception:
        raise InstagramFetchFailure("unavailable") from None

    if not isinstance(data, dict) or data.get("status") != "ok":
        raise InstagramFetchFailure("unavailable")
    items = data.get("items")
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise InstagramFetchFailure("unavailable")
    return items[0]


def _variants(item):
    videos = item.get("video_versions")
    if isinstance(videos, list) and videos:
        return "mp4", sorted(
            (v for v in videos if isinstance(v, dict)),
            key=lambda v: v.get("width", 0) * v.get("height", 0)
            if isinstance(v.get("width"), int) and isinstance(v.get("height"), int)
            else 0,
            reverse=True,
        )
    images = item.get("image_versions2")
    images = images.get("candidates") if isinstance(images, dict) else None
    if isinstance(images, list) and images:
        return "jpg", [v for v in images if isinstance(v, dict)]
    raise InstagramFetchFailure("unavailable")


def _download_variant(candidates, extension, target, remaining, deadline):
    oversize = False
    for candidate in candidates:
        url = candidate.get("url")
        if not _media_url(url):
            continue
        if time.monotonic() >= deadline:
            raise InstagramFetchFailure("unavailable")
        staging = target.with_suffix(".part")
        try:
            # Requests does not inherit the Instagram Cookie header here.
            # Source: https://requests.readthedocs.io/en/latest/user/advanced/
            with requests.get(url, headers={
                    "Referer": "https://www.instagram.com/",
                    "User-Agent": "Mozilla/5.0",
            }, timeout=TIMEOUT, allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    continue
                size_header = response.headers.get("Content-Length")
                if size_header and size_header.isdecimal() and int(size_header) > remaining:
                    oversize = True
                    continue
                amount = 0
                header = bytearray()
                with staging.open("wb") as stream:
                    for chunk in response.iter_content(chunk_size=65536):
                        if time.monotonic() >= deadline:
                            raise InstagramFetchFailure("unavailable")
                        amount += len(chunk)
                        if amount > remaining:
                            oversize = True
                            raise InstagramFetchFailure("too_large")
                        if len(header) < 12:
                            header.extend(chunk[:12 - len(header)])
                        stream.write(chunk)
                if amount <= 0:
                    continue
                if extension == "mp4":
                    if len(header) < 8 or header[4:8] != b"ftyp":
                        continue
                    final = target.with_suffix(".mp4")
                elif header.startswith(b"\xff\xd8"):
                    final = target.with_suffix(".jpg")
                elif header.startswith(b"\x89PNG\r\n\x1a\n"):
                    final = target.with_suffix(".png")
                elif header.startswith(b"RIFF") and bytes(header[8:12]) == b"WEBP":
                    final = target.with_suffix(".webp")
                else:
                    continue
                staging.replace(final)
                return final
        except InstagramFetchFailure as exc:
            if str(exc) == "too_large":
                continue
            raise
        except (OSError, requests.RequestException):
            continue
        finally:
            staging.unlink(missing_ok=True)
    raise InstagramFetchFailure("too_large" if oversize else "unavailable")


def download_instagram_post(url, directory, cookies):
    """Download a single post/reel without embedding credentials in results."""
    if not isinstance(cookies, dict) or not cookies.get("sessionid"):
        raise InstagramFetchFailure("unavailable")
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise InstagramFetchFailure("unavailable")
    post = _api_json(url, cookies)
    children = post.get("carousel_media") or [post]
    if (not isinstance(children, list) or not 1 <= len(children) <= MAX_ITEMS
            or any(not isinstance(child, dict) for child in children)):
        raise InstagramFetchFailure("unavailable")
    caption = post.get("caption")
    text = caption.get("text", "") if isinstance(caption, dict) else ""
    if not isinstance(text, str) or len(text) > 20000:
        raise InstagramFetchFailure("text_too_long")

    music_candidates = [post.get("music_metadata"), post.get("music_info")]
    clips = post.get("clips_metadata")
    if isinstance(clips, dict):
        music_candidates.append(clips.get("music_info"))
    music_seen = any(isinstance(info, dict) and bool(info)
                     for info in music_candidates)

    deadline = time.monotonic() + MAX_DURATION
    remaining = MAX_BYTES
    files = []
    for index, child in enumerate(children, 1):
        ext, candidates = _variants(child)
        path = _download_variant(candidates, ext, root / str(index),
                                 remaining, deadline)
        bytes_written = path.stat().st_size
        remaining -= bytes_written
        files.append(str(path))
    return {"files": files, "text": text, "music_seen": music_seen,
            "animations": []}
