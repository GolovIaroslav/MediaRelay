"""Bounded, single-item download API for a future Android worker.

This module never sends to Telegram, reads account credentials, or saves to a gallery.
Only pass an Android application-private cache directory from trusted Kotlin code.
"""

from pathlib import Path
import json
import os
import re
import shutil
from uuid import uuid4

from share_intake import parse_share_text, preferred_engines
from mediarelay_x_syndication import download_x_post
from mediarelay_x_fxtwitter import download_x_post as download_x_fxtwitter

MAX_TOTAL_BYTES = 48 * 1024 * 1024
MANUAL_MAX_BYTES = 192 * 1024 * 1024
MAX_ITEMS = 10
INSTAGRAM_MAX_ITEMS = 20


def _instagram_cookies(header):
    """Parse only Instagram WebView's first-party Cookie header in memory.

    No credentials are read from other apps or browser profiles. Never include
    this data in JSON results, logs, exception messages, or downloader paths.
    """
    if not isinstance(header, str) or not 1 <= len(header) <= 8192:
        return {}
    cookies = {}
    for part in header.split(";"):
        name, separator, value = part.strip().partition("=")
        if (not separator or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name)
                or not value or len(value) > 4096
                or any(ord(ch) < 33 or ord(ch) > 126 for ch in value)):
            return {}
        cookies[name] = value
    return cookies if cookies.get("sessionid") else {}


class TransferFailure(Exception):
    pass


class _QuietLogger:
    def debug(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


def _validated_files(directory, download_order=None, max_bytes=MAX_TOTAL_BYTES,
                     max_items=MAX_ITEMS):
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    if not files:
        raise TransferFailure("no_media")
    if len(files) > max_items:
        raise TransferFailure("too_many_files")
    total = 0
    for item in files:
        if item.is_symlink() or not item.resolve().is_relative_to(directory.resolve()):
            raise TransferFailure("unsafe_file")
        total += item.stat().st_size
        if total > max_bytes:
            raise TransferFailure("too_large")
    if download_order is not None and len(files) > 1:
        # Follow the verified metadata order, not lexicographic filenames.
        actual = {item.resolve(): item for item in files}
        ordered = [Path(name).resolve() for name in download_order]
        if len(ordered) != len(files) or len(set(ordered)) != len(files) or set(ordered) != set(actual):
            raise TransferFailure("unverified_order")
        files = [actual[path] for path in ordered]
    return files


def _native_quickjs(path):
    """Use only an executable native-library path supplied by trusted Android code."""
    if not isinstance(path, str) or not path:
        return None
    candidate = Path(path)
    if (candidate.name != "libqjs.so" or not candidate.is_absolute()
            or candidate.is_symlink() or not candidate.is_file()
            or not os.access(candidate, os.X_OK)):
        return None
    return str(candidate)


def _bounded_video_format(max_bytes=MAX_TOTAL_BYTES):
    # Progressive formats only: preserve both video and original audio, avoid ffmpeg merges.
    # Prefer known in-budget sizes over unverified estimates; the download cap
    # remains mandatory when a site's metadata is missing or inaccurate.
    audio_video = "[vcodec!=none][acodec!=none]"
    # Prefer 360p+, but do not reject older videos whose native maximum is 240p.
    # Keep the same size limit and original-audio requirement in either tier.
    unknown_size = f"[filesize<=?{max_bytes}][filesize_approx<=?{max_bytes}]"
    formats = []
    for resolution in ("[height>=360]", ""):
        for size_field in ("filesize", "filesize_approx"):
            for extension in ("[ext=mp4]", ""):
                formats.append(
                    f"best{extension}{audio_video}{resolution}"
                    f"[{size_field}<={max_bytes}]"
                )
        # Only metadata with unknown sizes may reach this bounded fallback.
        for extension in ("[ext=mp4]", ""):
            formats.append(f"best{extension}{audio_video}{resolution}{unknown_size}")
    return "/".join(formats)


def _video_download(url, directory, quickjs=None, max_bytes=MAX_TOTAL_BYTES):
    from yt_dlp import YoutubeDL

    def check_size(progress):
        if progress.get("status") == "downloading":
            amount = progress.get("downloaded_bytes") or 0
            if amount > max_bytes:
                raise TransferFailure("too_large")

    options = {
        "format": _bounded_video_format(max_bytes),
        "outtmpl": str(directory / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "max_filesize": max_bytes,
        "retries": 1,
        "fragment_retries": 1,
        "socket_timeout": 15,
        "ignoreerrors": False,
        "quiet": True,
        "no_warnings": True,
        "cachedir": False,
        "logger": _QuietLogger(),
        "progress_hooks": [check_size],
        "js_runtimes": (
            {"quickjs": {"path": quickjs}} if quickjs else
            {"node": {}} if shutil.which("node") else {}
        ),
    }
    with YoutubeDL(options) as downloader:
        info = downloader.extract_info(url, download=True)
    # yt-dlp descriptions are platform post text (including Shorts/YouTube).
    # Never include a synthesized permalink or a filename as a substitute.
    if not isinstance(info, dict):
        return ""
    description = info.get("description")
    if isinstance(description, str) and description.strip():
        return description
    # Some Shorts have a title/caption but no "description" metadata.
    title = info.get("title")
    return title if isinstance(title, str) else ""


def download_share(shared_text, cache_root, native_quickjs="", instagram_cookie_header=""):
    """Return a JSON result. Keep successful cache files until delivery is confirmed."""
    try:
        link = parse_share_text(shared_text)
    except ValueError:
        return json.dumps({"status": "unsupported"})

    try:
        root = Path(cache_root).resolve(strict=True)
        if not root.is_dir() or not root.is_absolute():
            return json.dumps({"status": "invalid_cache"})
    except (OSError, TypeError, ValueError):
        return json.dumps({"status": "invalid_cache"})

    directory = root / f"relay-{uuid4().hex}"
    directory.mkdir(mode=0o700, exist_ok=False)
    failures = []

    try:
        authenticated = (_instagram_cookies(instagram_cookie_header)
                         if link.platform == "instagram" else {})
        engines = preferred_engines(link)
        if authenticated and link.platform == "instagram":
            # Reels can expose only a thumbnail through authenticated REST
            # even when a playable video with original sound is available.
            # Preserve the video-first behavior, then fall back to REST.
            engines = (("yt-dlp", "instagram-rest") if link.kind == "reel"
                       else ("instagram-rest", "yt-dlp"))
        for engine in engines:
            try:
                download_order = None
                body = ""
                music_seen = False
                animations = []
                music_candidate = None
                if engine in {"instagram-rest", "x-syndication", "x-fxtwitter"}:
                    if engine == "x-syndication":
                        media = download_x_post(link.url, directory)
                    elif engine == "x-fxtwitter":
                        media = download_x_fxtwitter(link.url, directory)
                    else:
                        from mediarelay_instagram import download_instagram_post
                        media = download_instagram_post(
                            link.url, directory, authenticated)
                    download_order = media["files"]
                    music_seen = media.get("music_seen") is True
                    music_candidate = media.get("music")
                    animations = media.get("animations", [])
                    body = media.get("text", "")
                    if not isinstance(body, str) or len(body) > 20000:
                        raise TransferFailure("text_too_long")
                else:
                    quickjs = _native_quickjs(native_quickjs)
                    if quickjs:
                        body = _video_download(link.url, directory, quickjs)
                    else:
                        body = _video_download(link.url, directory)
                    if not isinstance(body, str):
                        body = ""
                    if len(body) > 20000:
                        raise TransferFailure("text_too_long")
                try:
                    files = _validated_files(
                        directory, download_order,
                        max_items=(INSTAGRAM_MAX_ITEMS
                                   if link.platform == "instagram" else MAX_ITEMS))
                    # The metadata may label only actual verified MP4 files from
                    # the same download. Reject foreign/duplicate paths.
                    if (not isinstance(animations, list)
                            or len(animations) > len(files)
                            or any(not isinstance(path, str) for path in animations)):
                        raise TransferFailure("invalid_animation")
                    animation_paths = [Path(path).resolve() for path in animations]
                    if (len(set(animation_paths)) != len(animation_paths)
                            or any(p.suffix.lower() != ".mp4" or p not in files
                                   for p in animation_paths)):
                        raise TransferFailure("invalid_animation")
                except TransferFailure as failure:
                    if str(failure) == "no_media" and link.platform == "x" and body.strip():
                        return json.dumps({
                            "status": "text_ready", "source": link.url, "text": body,
                        })
                    raise
                # Fetch optional soundtrack after image validation so the
                # auxiliary audio file cannot corrupt the ordered media list.
                music_file = None
                if (engine == "instagram-rest" and len(files) == 1
                        and files[0].suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
                        and isinstance(music_candidate, dict)):
                    from mediarelay_instagram import download_music_audio
                    room = MAX_TOTAL_BYTES - sum(p.stat().st_size for p in files)
                    if room > 1024:
                        try:
                            candidate = Path(download_music_audio(
                                music_candidate, directory, room))
                            if (candidate.is_file() and not candidate.is_symlink()
                                    and candidate.resolve().parent == directory
                                    and candidate.suffix.lower() == ".mp4"
                                    and 0 < candidate.stat().st_size <= room):
                                music_file = candidate
                        except Exception:
                            # Missing or expired track: retain the real photo.
                            pass
                return json.dumps({
                    "status": "ready",
                    "source": link.url,
                    "platform": link.platform,
                    "engine": engine,
                    "text": body,
                    "animations": [str(p) for p in files if p in animation_paths],
                    "music_omitted": (
                        link.platform == "instagram" and music_seen
                        and music_file is None
                        and all(p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
                                for p in files)
                    ),
                    **({
                        "music_file": str(music_file),
                        "music_start_ms": music_candidate["start_ms"],
                        "music_duration_ms": music_candidate["duration_ms"],
                    } if music_file is not None else {}),
                    "files": [str(p) for p in files],
                    "cache_dir": str(directory),
                    "total_bytes": (
                        sum(p.stat().st_size for p in files)
                        + (music_file.stat().st_size if music_file else 0)
                    ),
                })
            except Exception as exc:
                # Never return extractor messages: URLs may contain signed query strings.
                failures.append(
                    "text_too_long" if str(exc) == "text_too_long"
                    else "too_large" if str(exc) == "too_large"
                    else "unavailable"
                )
                shutil.rmtree(directory, ignore_errors=True)
                directory.mkdir(mode=0o700, exist_ok=False)
        return json.dumps({
            "status": (
                "text_limit" if "text_too_long" in failures
                else "size_limit" if "too_large" in failures else "unavailable"
            ),
            "platform": link.platform,
        })
    finally:
        if not any(directory.iterdir()):
            directory.rmdir()



def download_manual_video(shared_text, manual_root, native_quickjs=""):
    """Explicit user action only. No Telegram, no playback, one bounded private file."""
    try:
        link = parse_share_text(shared_text)
        root = Path(manual_root).resolve(strict=True)
        if (not root.is_dir() or root.name != "manual-share"
                or any(root.iterdir())):
            return json.dumps({"status": "already_prepared"})
    except ValueError:
        return json.dumps({"status": "unsupported"})
    except (OSError, TypeError):
        return json.dumps({"status": "unavailable"})

    directory = root / f"relay-{uuid4().hex}"
    try:
        directory.mkdir(mode=0o700, exist_ok=False)
    except OSError:
        return json.dumps({"status": "unavailable"})
    prepared = False
    try:
        _video_download(
            link.url, directory, _native_quickjs(native_quickjs),
            max_bytes=MANUAL_MAX_BYTES
        )
        files = _validated_files(directory, max_bytes=MANUAL_MAX_BYTES)
        if len(files) != 1 or files[0].suffix.lower() not in {".mp4", ".webm"}:
            raise TransferFailure("invalid_video")
        if files[0].stat().st_size <= 0:
            raise TransferFailure("invalid_video")
        prepared = True
        return json.dumps({"status": "ready", "bytes": files[0].stat().st_size})
    except Exception as exc:
        # Source URLs may contain signed query strings; never return raw exceptions.
        return json.dumps({"status":
                           "size_limit" if str(exc) == "too_large" else "unavailable"})
    finally:
        if not prepared:
            shutil.rmtree(directory, ignore_errors=True)
