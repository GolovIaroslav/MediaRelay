"""Phase-0 URL intake prototype. Pure stdlib, no network or disk writes."""

from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import parse_qs, urlsplit

_LINK = re.compile(r"https://[^\s<>\"'\u200b]+", re.IGNORECASE)
_CODE = r"[A-Za-z0-9_-]{5,40}"
_VIDEO_ID = r"[A-Za-z0-9_-]{11}"
_IG = frozenset({"instagram.com", "www.instagram.com", "m.instagram.com"})
_X = frozenset({"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"})
_YT = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})


@dataclass(frozen=True, slots=True)
class ShareLink:
    platform: str
    kind: str
    url: str


def parse_share_text(text: str) -> ShareLink:
    """Return the first supported single-post HTTPS link from an ACTION_SEND payload."""
    if not isinstance(text, str) or len(text) > 16384:
        raise ValueError("Share text missing or too long")
    for match in _LINK.finditer(text):
        candidate = match.group(0).rstrip(".,;!?)]}>")
        result = _parse_url(candidate)
        if result is not None:
            return result
    raise ValueError("No supported Instagram, X or YouTube post URL")


def _parse_url(raw: str) -> ShareLink | None:
    try:
        parts = urlsplit(raw)
        if parts.scheme.lower() != "https" or parts.username is not None:
            return None
        if parts.password is not None or parts.port is not None:
            return None
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    path = parts.path
    if host in _IG:
        for kind, pattern in (
            ("photo_or_post", rf"/p/({_CODE})/?"),
            ("reel", rf"/reels?/({_CODE})/?"),
        ):
            found = re.fullmatch(pattern, path)
            if found:
                section = "p" if kind == "photo_or_post" else "reel"
                return ShareLink("instagram", kind, f"https://www.instagram.com/{section}/{found.group(1)}/")
        story = re.fullmatch(r"/stories/([A-Za-z0-9._]{1,32})/([0-9]{6,24})/?", path)
        if story:
            return ShareLink("instagram", "story", f"https://www.instagram.com/stories/{story.group(1)}/{story.group(2)}/")
    if host in _X:
        tweet = re.fullmatch(r"/(?:[A-Za-z0-9_]{1,15})/status/([0-9]{6,24})(?:/(?:photo|video)/[1-9])?/?", path)
        if tweet:
            return ShareLink("x", "post", f"https://x.com/i/status/{tweet.group(1)}")
    if host in _YT:
        if host == "youtu.be":
            m = re.fullmatch(rf"/({_VIDEO_ID})/?", path)
            if m:
                return ShareLink("youtube", "video", f"https://www.youtube.com/watch?v={m.group(1)}")
        short = re.fullmatch(rf"/shorts/({_VIDEO_ID})/?", path)
        if short:
            return ShareLink("youtube", "short", f"https://www.youtube.com/shorts/{short.group(1)}")
        regular = re.fullmatch(r"/watch/?", path)
        if regular:
            video_ids = parse_qs(parts.query).get("v", [])
            if len(video_ids) == 1 and re.fullmatch(_VIDEO_ID, video_ids[0]):
                return ShareLink("youtube", "video", f"https://www.youtube.com/watch?v={video_ids[0]}")
    return None


def preferred_engines(link: ShareLink) -> tuple[str, ...]:
    if link.platform == "youtube":
        return ("yt-dlp",)
    if link.platform == "instagram" and link.kind == "reel":
        return ("yt-dlp",)
    if link.platform == "x":
        return ("x-syndication", "x-fxtwitter", "yt-dlp")
    if link.platform == "instagram":
        return ("yt-dlp",)
    raise ValueError("Unsupported platform")
