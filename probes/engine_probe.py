"""Host-only extraction feasibility checks; no media download or Telegram sends."""

from __future__ import annotations

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

from yt_dlp.extractor.youtube import YoutubeIE

from .share_intake import ShareLink, parse_share_text, preferred_engines

APP_PYTHON = Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(APP_PYTHON) not in sys.path:
    sys.path.insert(0, str(APP_PYTHON))
from mediarelay_instagram import _shortcode_media_id
from mediarelay_x_syndication import _metadata as _x_metadata, _TWEET, XFetchFailure

EXAMPLES = (
    "https://www.instagram.com/p/DbB2nNjkkGb/",
    "https://x.com/i/status/604341487988576256",
    "https://www.youtube.com/shorts/jNQXAC9IVRw",
)


def offline_results() -> list[dict[str, Any]]:
    """Confirm the packaged pure-Python entrypoints accept canonical URLs."""
    results = []
    for url in EXAMPLES:
        link = parse_share_text(url)
        if link.platform == "youtube":
            recognized = YoutubeIE.suitable(link.url)
            name = "YoutubeIE"
        elif link.platform == "instagram":
            recognized = _shortcode_media_id(link.url.split("/")[-2]) > 0
            name = "InstagramRest"
        else:
            recognized = _TWEET.fullmatch(link.url) is not None
            name = "XSyndication"
        results.append({
            "platform": link.platform,
            "kind": link.kind,
            "registered": recognized,
            "extractor": name if recognized else None,
            "preference": preferred_engines(link),
        })
    return results


def _error_text(stderr: str) -> str:
    """Redact URLs; downloader error text may include signed query values."""
    sanitized = re.sub(r"https?://\S+", "<url>", stderr)
    return sanitized.strip().splitlines()[-1][:200] if sanitized.strip() else "no metadata available"


def _run(argv: list[str], timeout: int = 55) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return None


def live_metadata(link: ShareLink) -> dict[str, Any]:
    """Opt-in public metadata probe; never downloads the media itself."""
    result: dict[str, Any] = {"platform": link.platform, "downloaded_bytes": 0}
    if link.platform == "x":
        match = _TWEET.fullmatch(link.url)
        if not match:
            return result | {"status": "invalid_metadata"}
        try:
            _, media, _ = _x_metadata(match.group(1))
        except XFetchFailure:
            return result | {"status": "blocked_or_failed", "reason": "embed unavailable"}
        return result | {
            "status": "media_urls_ok" if media else "no_media_urls",
            "media_count": len(media),
        }
    args = [
        sys.executable, "-m", "yt_dlp",
        "--ignore-config", "--skip-download", "--dump-single-json",
        "--no-playlist", "--socket-timeout", "10", "--retries", "1",
        "--extractor-retries", "1",
    ]
    if link.platform == "youtube":
        args.extend(["--js-runtimes", "node"])
    args.append(link.url)
    process = _run(args)
    if process is None:
        return result | {"status": "timeout"}
    if process.returncode != 0:
        return result | {"status": "blocked_or_failed",
                         "reason": _error_text(process.stderr)}
    try:
        data = json.loads(process.stdout)
        return result | {"status": "metadata_ok",
                         "id": str(data.get("id", ""))[:80],
                         "format_count": len(data.get("formats") or [])}
    except (TypeError, ValueError):
        return result | {"status": "invalid_metadata"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", metavar="SHARED_URL",
                        help="Opt-in public metadata only, no file download")
    args = parser.parse_args()
    print(json.dumps({
        "probe": "host_only",
        "versions": {p: version(p) for p in ("yt-dlp", "yt-dlp-ejs")},
        "js_node_available": bool(shutil.which("node")),
        "ffmpeg_available": bool(shutil.which("ffmpeg")),
        "offline": offline_results(),
    }, indent=2))
    if args.live:
        try:
            parsed = parse_share_text(args.live)
        except ValueError as exc:
            parser.error(str(exc))
        report = live_metadata(parsed)
        print(json.dumps({"live": report}, indent=2))
        return 0 if report["status"] in {
            "metadata_ok", "media_urls_ok", "no_media_urls"
        } else 1
    return 0 if all(item["registered"] for item in offline_results()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
