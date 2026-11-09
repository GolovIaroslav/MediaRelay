"""No-network authenticated Instagram REST fallback and credential boundaries."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "src" / "main" / "python"))
sys.path.insert(0, str(ROOT / "probes"))

import mediarelay_download as downloader
import mediarelay_instagram as instagram

REEL = "https://www.instagram.com/reel/AABBBCCDD/"
API = "https://www.instagram.com/api/v1/media/69810528451/info/"
CDN = "https://scontent.cdninstagram.com/reel.mp4"
SMALL_CDN = "https://scontent.cdninstagram.com/small.mp4"
MP4 = b"\x00\x00\x00\x18ftypisom00000000"


class FakeResponse:
    def __init__(self, data, status=200, length=None):
        self.data = data
        self.status_code = status
        self.headers = {"Content-Length": str(
            len(data) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        pass

    def iter_content(self, chunk_size=8192):
        for start in range(0, len(self.data), chunk_size):
            yield self.data[start:start + chunk_size]


def api(variants, caption="Original Instagram caption"):
    return json.dumps({"status": "ok", "items": [{
        "pk": "69810528451",
        "video_versions": variants,
        "caption": {"text": caption}
    }]}).encode()


class InstagramRestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_shortcode_decode_uses_urlsafe_alphabet(self):
        self.assertEqual(instagram._shortcode_media_id("AABBBCCDD"), 69810528451)
        self.assertEqual(instagram._shortcode_media_id("A-"), 62)
        self.assertEqual(instagram._shortcode_media_id("A_"), 63)

    def test_auth_fallback_downloads_original_mp4_and_caption_without_leaking_cookies(self):
        calls = []
        session = "csrftoken=abc; sessionid=PRIVATE_SESSION"

        def get(url, **kwargs):
            calls.append((url, kwargs))
            if url == API:
                return FakeResponse(api([{"url": CDN, "width": 640, "height": 360}]))
            self.assertEqual(url, CDN)
            return FakeResponse(MP4)

        with patch.object(instagram.requests, "get", side_effect=get):
            report = downloader.download_share(REEL, str(self.root), "", session)
        data = json.loads(report)
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["engine"], "instagram-rest")
        self.assertEqual(data["text"], "Original Instagram caption")
        self.assertEqual(data["total_bytes"], len(MP4))
        self.assertEqual(Path(data["files"][0]).read_bytes(), MP4)
        self.assertEqual(len(calls), 2)
        self.assertIn("PRIVATE_SESSION", calls[0][1]["headers"]["Cookie"])
        self.assertNotIn("Cookie", calls[1][1]["headers"])
        self.assertNotIn("PRIVATE_SESSION", report)

    def test_untrusted_cdn_never_requested(self):
        evil = "https://cdninstagram.com.evil.example.com/video.mp4"
        def get(url, **kwargs):
            self.assertEqual(url, API)
            return FakeResponse(api([{"url": evil, "width": 640, "height": 360}]))
        with patch.object(downloader, "_video_download",
                             side_effect=RuntimeError("fallback unavailable")), \
                patch.object(instagram.requests, "get", side_effect=get) as requests:
            result = json.loads(downloader.download_share(
                REEL, str(self.root), "", "sessionid=PRIVATE_SESSION"))
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(requests.call_count, 1)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_oversized_original_uses_smaller_video_variant(self):
        calls = []
        def get(url, **kwargs):
            calls.append(url)
            if url == API:
                return FakeResponse(api([
                    {"url": CDN, "width": 1920, "height": 1080},
                    {"url": SMALL_CDN, "width": 640, "height": 360}
                ]))
            if url == CDN:
                return FakeResponse(b"", length=49 * 1024 * 1024)
            self.assertEqual(url, SMALL_CDN)
            return FakeResponse(MP4)
        with patch.object(instagram.requests, "get", side_effect=get):
            data = json.loads(downloader.download_share(
                REEL, str(self.root), "", "sessionid=PRIVATE_SESSION"))
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["total_bytes"], len(MP4))
        self.assertEqual(calls, [API, CDN, SMALL_CDN])

    def test_anonymous_fallback_never_uses_rest(self):
        with patch.object(downloader, "_video_download",
                             side_effect=RuntimeError("unavailable")), \
                patch.object(instagram, "download_instagram_post") as rest:
            data = json.loads(downloader.download_share(REEL, str(self.root)))
        self.assertEqual(data["status"], "unavailable")
        rest.assert_not_called()

    def test_photo_music_metadata_is_reported_only_when_present(self):
        image = "https://scontent.cdninstagram.com/photo.jpg"
        page = "https://www.instagram.com/p/AABBBCCDD/"
        for music, expected in (({"music_info": {"title": "Licensed audio"}}, True),
                                ({}, False)):
            with self.subTest(music=bool(music)):
                payload = json.dumps({"status": "ok", "items": [{
                    "caption": {"text": "Original caption"},
                    "music_metadata": music,
                    "image_versions2": {"candidates": [{"url": image}]},
                }]}).encode()
                def get(url, **kwargs):
                    if url == API:
                        self.assertIn("Cookie", kwargs["headers"])
                        return FakeResponse(payload)
                    self.assertEqual(url, image)
                    self.assertNotIn("Cookie", kwargs["headers"])
                    return FakeResponse(b"\xff\xd8TESTPHOTO")
                with patch.object(instagram.requests, "get", side_effect=get):
                    result = json.loads(downloader.download_share(
                        page, str(self.root), "", "sessionid=TEMP_SESSION"))
                self.assertEqual(result["status"], "ready")
                self.assertIs(result["music_omitted"], expected)
                self.assertEqual(result["text"], "Original caption")
                self.assertNotIn("TEMP_SESSION", json.dumps(result))
                for item in self.root.iterdir():
                    if item.is_dir():
                        import shutil
                        shutil.rmtree(item)

    def test_video_url_validation_is_strict(self):
        self.assertTrue(instagram._media_url(CDN))
        for url in ("http://scontent.cdninstagram.com/a.mp4",
                    "https://cdninstagram.com.evil.com/a.mp4",
                    "https://127.0.0.1/a.mp4",
                    "https://user:pass@cdninstagram.com/a.mp4",
                    "https://cdninstagram.com:8443/a.mp4"):
            self.assertFalse(instagram._media_url(url))

    def test_carousel_preserves_source_order_and_post_caption(self):
        first = "https://scontent.cdninstagram.com/first.jpg"
        second = "https://scontent.cdninstagram.com/second.jpg"
        body = json.dumps({
            "status": "ok", "items": [{
                "caption": {"text": "Japanese original post text"},
                "carousel_media": [
                    {"image_versions2": {"candidates": [{"url": first}]}},
                    {"image_versions2": {"candidates": [{"url": second}]}}
                ]
            }]
        }).encode()
        downloads = {first: b"\xff\xd8FIRST", second: b"\xff\xd8SECOND"}

        def get(url, **kwargs):
            if url == API:
                return FakeResponse(body)
            self.assertNotIn("Cookie", kwargs["headers"])
            return FakeResponse(downloads[url])

        with patch.object(instagram.requests, "get", side_effect=get):
            result = json.loads(downloader.download_share(
                REEL, str(self.root), "", "sessionid=PRIVATE_SESSION"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["text"], "Japanese original post text")
        self.assertEqual([Path(p).read_bytes() for p in result["files"]],
                         [downloads[first], downloads[second]])


if __name__ == "__main__":
    unittest.main()
