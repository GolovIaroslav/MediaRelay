"""Fallback for public X posts whose first-party embed has no media.

Only the numeric public post ID reaches the FxTwitter public metadata API.
No account cookies, bot tokens or private text are provided to it. Media
bytes are downloaded only from validated Twitter/X CDN hosts.
"""

import json
from pathlib import Path
import time

import requests

from mediarelay_x_syndication import (
    MAX_BYTES, MAX_ITEMS, MAX_SECONDS, MAX_METADATA, TIMEOUT, XFetchFailure,
    _TWEET, _download, _verified_url,
)

HOST = "api.fxtwitter.com"


def _metadata(tweet_id):
    url = f"https://{HOST}/i/status/{tweet_id}"
    try:
        with requests.get(url, headers={
            "User-Agent": "MediaRelay/0.1 (local Android media-share app)",
            "Accept": "application/json",
        }, timeout=TIMEOUT, allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                raise XFetchFailure("unavailable")
            length = response.headers.get("Content-Length", "")
            if length.isdecimal() and int(length) > MAX_METADATA:
                raise XFetchFailure("unavailable")
            chunks = []
            total = 0
            for chunk in response.iter_content(chunk_size=8192):
                total += len(chunk)
                if total > MAX_METADATA:
                    raise XFetchFailure("unavailable")
                chunks.append(chunk)
            result = json.loads(b"".join(chunks))
    except (OSError, requests.RequestException, ValueError, TypeError):
        raise XFetchFailure("unavailable") from None

    if not isinstance(result, dict) or result.get("code") != 200:
        raise XFetchFailure("unavailable")
    tweet = result.get("tweet")
    if (not isinstance(tweet, dict) or str(tweet.get("id")) != tweet_id
            or tweet.get("provider", "twitter") != "twitter"):
        raise XFetchFailure("unavailable")
    text = tweet.get("text", "")
    if not isinstance(text, str) or len(text) > 20000:
        raise XFetchFailure("text_too_long")

    media = tweet.get("media") or {}
    if not isinstance(media, dict):
        raise XFetchFailure("unavailable")
    ordered = media.get("all")
    if ordered is None:
        photos = media.get("photos") or []
        videos = media.get("videos") or []
        if (not isinstance(photos, list) or not isinstance(videos, list)
                or photos and videos):
            # Mixed albums require source order; guessing can send the wrong
            # sequence. FxTwitter's 'all' collection supplies this order.
            raise XFetchFailure("unavailable")
        ordered = photos or videos
    if (not isinstance(ordered, list) or len(ordered) > MAX_ITEMS
            or any(not isinstance(item, dict) for item in ordered)):
        raise XFetchFailure("unavailable")
    return text, ordered


def download_x_post(url, directory):
    match = _TWEET.fullmatch(url) if isinstance(url, str) else None
    if not match:
        raise XFetchFailure("invalid_post")
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise XFetchFailure("invalid_cache")

    text, entries = _metadata(match.group(1))
    remaining = MAX_BYTES
    deadline = time.monotonic() + MAX_SECONDS
    files = []
    animations = []
    for index, item in enumerate(entries, 1):
        kind = item.get("type")
        if kind == "photo":
            url = _verified_url(item.get("url"), "image")
            candidates = [(url, "image")] if url else []
        elif kind in {"video", "gif"} and item.get("format") in {
                None, "video/mp4"}:
            url = _verified_url(item.get("url"), "video")
            candidates = [(url, "video")] if url else []
        else:
            candidates = []
        if not candidates:
            raise XFetchFailure("unavailable")
        saved = _download(candidates, root / str(index), remaining, deadline)
        files.append(str(saved))
        remaining -= saved.stat().st_size
        if kind == "gif":
            animations.append(str(saved))
    return {"files": files, "text": text, "animations": animations,
            "music_seen": False}
