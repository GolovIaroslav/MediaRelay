"""Bounded, single-item download API for a future Android worker.

This module never sends to Telegram, reads account credentials, or saves to a gallery.
Only pass an Android application-private cache directory from trusted Kotlin code.
"""

from collections import defaultdict
from pathlib import Path
import json
import os
import re
import shutil
from threading import Lock
from uuid import uuid4

from share_intake import parse_share_text, preferred_engines

MAX_TOTAL_BYTES = 48 * 1024 * 1024
MANUAL_MAX_BYTES = 192 * 1024 * 1024
MAX_ITEMS = 10
_GALLERY_LOCK = Lock()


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


def _validated_files(directory, download_order=None, max_bytes=MAX_TOTAL_BYTES):
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    if not files:
        raise TransferFailure("no_media")
    if len(files) > MAX_ITEMS:
        raise TransferFailure("too_many_files")
    total = 0
    for item in files:
        if item.is_symlink() or not item.resolve().is_relative_to(directory.resolve()):
            raise TransferFailure("unsafe_file")
        total += item.stat().st_size
        if total > max_bytes:
            raise TransferFailure("too_large")
    if download_order is not None and len(files) > 1:
        # gallery-dl's after hook follows the extractor's URL order.
        actual = {item.resolve(): item for item in files}
        ordered = [Path(name).resolve() for name in download_order]
        if len(ordered) != len(files) or len(set(ordered)) != len(files) or set(ordered) != set(actual):
            raise TransferFailure("unverified_order")
        files = [actual[path] for path in ordered]
    return files


def _gallery_download(url, directory, per_file_cap, item_cap, instagram_cookies=None):
    from gallery_dl import config, job

    with _GALLERY_LOCK:
        config.clear()
        try:
            config.set(("extractor",), "base-directory", str(directory))
            config.set(("extractor",), "directory", [])
            config.set(("extractor",), "file-range", f"1-{item_cap}")
            config.set(("extractor",), "filesize-max", per_file_cap)
            config.set(("extractor",), "timeout", 15)
            config.set(("extractor",), "retries", 1)
            config.set(("extractor",), "sleep", 0)
            config.set(("extractor", "twitter"), "text-tweets", True)
            if instagram_cookies and "www.instagram.com/" in url:
                config.set(("extractor", "instagram"), "cookies", instagram_cookies)
            downloaded = []
            animations = []
            body = []
            music_seen = []
            def remember_post(pathfmt):
                metadata = pathfmt.kwdict
                # Instagram publishes the original caption as "description";
                # X exposes the post body as "content" (not image alt text).
                value = (metadata.get("description") if "instagram.com" in url
                         else metadata.get("content"))
                if isinstance(value, str) and value.strip() and not body:
                    body.append(value)
                # Instagram's extractor exposes these only when music metadata exists.
                if metadata.get("audio_title") or metadata.get("audio_artist"):
                    music_seen.append(True)

            def remember_download(pathfmt):
                downloaded.append(pathfmt.path)
                # Twitter serves animated GIFs as silent MP4. The extension
                # alone cannot distinguish a GIF from an ordinary X video.
                if ("x.com" in url and pathfmt.kwdict.get("type") == "animated_gif"
                        and Path(pathfmt.path).suffix.lower() == ".mp4"):
                    animations.append(pathfmt.path)

            task = job.DownloadJob(url)
            # Capture source metadata and finalized files in the same extraction pass.
            task.hooks = defaultdict(list)
            task.register_hooks({
                "post": remember_post,
                "after": remember_download,
            })
            status = task.run()
        finally:
            config.clear()

    if status:
        raise TransferFailure("extractor_failed")
    return {
        "files": downloaded, "text": body[0] if body else "",
        "music_seen": bool(music_seen), "animations": animations,
    }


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
        if authenticated and link.kind == "reel":
            engines = ("gallery-dl", "yt-dlp")
        if authenticated and link.platform == "instagram" and link.kind in {
                "reel", "photo_or_post"}:
            # Instagram's REST API responds with media even when gallery-dl's
            # extractor fails. Use the authenticated, bounded fallback before
            # yt-dlp, which has no access to the WebView session.
            engines = ("gallery-dl", "instagram-rest", "yt-dlp")
        for engine in engines:
            try:
                download_order = None
                body = ""
                music_seen = False
                animations = []
                if engine in {"gallery-dl", "instagram-rest"}:
                    # Instagram's original video variants can exceed 12 MiB.
                    # The old per-file cap silently skipped otherwise valid
                    # Reels. The existing 48 MiB total cap still applies to
                    # the completed private download/album.
                    cap = (MAX_TOTAL_BYTES if link.platform == "instagram"
                           else 12 * 1024 * 1024)
                    count = MAX_ITEMS if (
                        link.platform == "instagram" and link.kind != "reel"
                    ) else 4
                    if engine == "instagram-rest":
                        from mediarelay_instagram import download_instagram_post
                        gallery = download_instagram_post(
                            link.url, directory, authenticated)
                    elif authenticated:
                        gallery = _gallery_download(link.url, directory, cap, count, authenticated)
                    else:
                        gallery = _gallery_download(link.url, directory, cap, count)
                    if isinstance(gallery, dict):
                        download_order = gallery["files"]
                        music_seen = gallery.get("music_seen") is True
                        animations = gallery.get("animations", [])
                        if link.platform in {"x", "instagram"}:
                            body = gallery.get("text", "")
                    else:
                        download_order = gallery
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
                    files = _validated_files(directory, download_order)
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
                return json.dumps({
                    "status": "ready",
                    "source": link.url,
                    "platform": link.platform,
                    "engine": engine,
                    "text": body,
                    "animations": [str(p) for p in files if p in animation_paths],
                    "music_omitted": (
                        link.platform == "instagram" and music_seen
                        and all(p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
                                for p in files)
                    ),
                    "files": [str(p) for p in files],
                    "cache_dir": str(directory),
                    "total_bytes": sum(p.stat().st_size for p in files),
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
