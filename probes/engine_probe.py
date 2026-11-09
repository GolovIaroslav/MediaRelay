"""Host-only extraction feasibility probe. Never downloads media or sends messages."""

from __future__ import annotations

import argparse
from importlib.metadata import version
import json
import re
import shutil
import subprocess
import sys
from typing import Any

from gallery_dl import extractor as gallery_extractor
from yt_dlp.extractor.youtube import YoutubeIE

from .share_intake import ShareLink, parse_share_text, preferred_engines

EXAMPLES = (
    "https://www.instagram.com/p/DbB2nNjkkGb/",
    "https://x.com/i/status/604341487988576256",
    "https://www.youtube.com/shorts/jNQXAC9IVRw",
)


def offline_results() -> list[dict[str, Any]]:
    """Check only local Python extractor registration, not remote site availability."""
    results = []
    for url in EXAMPLES:
        link = parse_share_text(url)
        if link.platform == "youtube":
            recognized = YoutubeIE.suitable(link.url)
            name = "YoutubeIE" if recognized else None
        else:
            extractor = gallery_extractor.find(link.url)
            recognized = extractor is not None
            name = type(extractor).__name__ if extractor is not None else None
        results.append({
            "platform": link.platform,
            "kind": link.kind,
            "registered": recognized,
            "extractor": name,
            "preference": preferred_engines(link),
        })
    return results


def _error_text(stderr: str) -> str:
    """Never echo signed source URLs or token-like query strings."""
    sanitized = re.sub(r"https?://\S+", "<url>", stderr)
    return sanitized.strip().splitlines()[-1][:200] if sanitized.strip() else "no metadata available"


def _run(argv: list[str], timeout: int = 55) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return None


def live_metadata(link: ShareLink) -> dict[str, Any]:
    """Opt-in live metadata / direct URL discovery: no file download, no global configs."""
    result: dict[str, Any] = {"platform": link.platform, "downloaded_bytes": 0}
    if link.platform == "youtube":
        args = [
            sys.executable, "-m", "yt_dlp",
            "--ignore-config", "--skip-download", "--dump-single-json",
            "--no-playlist", "--socket-timeout", "10", "--retries", "1",
            "--extractor-retries", "1", "--js-runtimes", "node",
            link.url,
        ]
    else:
        args = [
            sys.executable, "-m", "gallery_dl",
            "--config-ignore", "--get-urls", "--no-colors",
            "-o", "extractor.twitter.text-tweets=true",
            link.url,
        ]
    process = _run(args)
    if process is None:
        return result | {"status": "timeout"}
    if process.returncode != 0:
        return result | {"status": "blocked_or_failed", "reason": _error_text(process.stderr)}
    if link.platform == "youtube":
        try:
            info = json.loads(process.stdout)
            return result | {
                "status": "metadata_ok",
                "id": str(info.get("id", ""))[:80],
                "format_count": len(info.get("formats") or []),
            }
        except (ValueError, TypeError):
            return result | {"status": "invalid_metadata"}
    media_count = sum(1 for line in process.stdout.splitlines() if line.startswith("https://"))
    return result | {"status": "media_urls_ok" if media_count else "no_media_urls", "media_count": media_count}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", metavar="SHARED_URL", help="Opt-in live metadata only, no file download")
    args = parser.parse_args()
    print(json.dumps({
        "probe": "host_only",
        "versions": {p: version(p) for p in ("yt-dlp", "gallery-dl", "yt-dlp-ejs")},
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
        return 0 if report["status"] in {"metadata_ok", "media_urls_ok", "no_media_urls"} else 1
    return 0 if all(item["registered"] for item in offline_results()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
