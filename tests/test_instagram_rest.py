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

    def test_single_post_with_native_video_variant_keeps_video(self):
        page = "https://www.instagram.com/p/AABBBCCDD/"
        photo_url = "https://scontent.cdninstagram.com/photo.jpg"
        metadata = json.dumps({"status": "ok", "items": [{
            "media_type": 2,
            "music_metadata": {"music_info": {"title": "Licensed audio"}},
            "video_versions": [{"url": CDN, "width": 1080, "height": 1080}],
            "image_versions2": {"candidates": [{"url": photo_url}]},
            "caption": {"text": "Post with native video"},
        }]}).encode()

        def get(url, **kwargs):
            if url == API:
                return FakeResponse(metadata)
            self.assertEqual(url, CDN)
            return FakeResponse(MP4)

        with patch.object(instagram.requests, "get", side_effect=get) as requests:
            result = json.loads(downloader.download_share(
                page, str(self.root), "", "sessionid=EXAMPLE_TEST_VALUE"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual([Path(path).suffix for path in result["files"]], [".mp4"])
        self.assertFalse(result["music_omitted"])
        self.assertEqual(requests.call_count, 2)

    def test_photo_music_audio_is_downloaded_into_private_cache(self):
        photo = "https://scontent.cdninstagram.com/photo.jpg"
        audio = "https://scontent.xx.fbcdn.net/v/audio.mp4?token=test"
        meta = json.dumps({"status": "ok", "items": [{
            "image_versions2": {"candidates": [{"url": photo}]},
            "music_metadata": {"music_info": {
                "music_asset_info": {"progressive_download_url": audio},
                "music_consumption_info": {
                    "audio_asset_start_time_in_ms": 49090,
                    "overlap_duration_in_ms": 15000,
                    "should_mute_audio": False,
                },
            }},
        }]}).encode()
        observed = []

        def get(url, **kwargs):
            observed.append(url)
            if url == API:
                return FakeResponse(meta)
            self.assertNotIn("Cookie", kwargs["headers"])
            if url == photo:
                return FakeResponse(b"\xff\xd8PHOTO")
            self.assertEqual(url, audio)
            return FakeResponse(MP4)

        with patch.object(instagram.requests, "get", side_effect=get):
            result = json.loads(downloader.download_share(
                "https://www.instagram.com/p/AABBBCCDD/",
                str(self.root), "", "sessionid=SECRET_SESSION"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual(Path(result["music_file"]).read_bytes(), MP4)
        self.assertEqual(result["music_start_ms"], 49090)
        self.assertEqual(result["music_duration_ms"], 15000)
        self.assertEqual(result["total_bytes"], len(MP4) + len(b"\xff\xd8PHOTO"))
        self.assertNotIn("SECRET_SESSION", json.dumps(result))
        self.assertEqual(observed, [API, photo, audio])

    def test_invalid_music_asset_url_keeps_photo_and_skips_audio(self):
        photo = "https://scontent.cdninstagram.com/photo.jpg"
        meta = json.dumps({"status": "ok", "items": [{
            "image_versions2": {"candidates": [{"url": photo}]},
            "music_metadata": {"music_info": {
                "music_asset_info": {"progressive_download_url":
                    "https://evil.example/audio.mp4"},
                "music_consumption_info": {"overlap_duration_in_ms": 15000},
            }},
        }]}).encode()
        observed = []

        def get(url, **kwargs):
            observed.append(url)
            if url == API:
                return FakeResponse(meta)
            self.assertNotIn("Cookie", kwargs["headers"])
            self.assertEqual(url, photo)
            return FakeResponse(b"\xff\xd8PHOTO")

        with patch.object(instagram.requests, "get", side_effect=get):
            result = json.loads(downloader.download_share(
                "https://www.instagram.com/p/AABBBCCDD/",
                str(self.root), "", "sessionid=SECRET_SESSION"))
        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["music_omitted"])
        self.assertNotIn("music_file", result)
        self.assertEqual(observed, [API, photo])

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

    def test_large_carousels_download_all_items_in_original_order(self):
        page = "https://www.instagram.com/p/AABBBCCDD/"
        for count in (12, 20):
            with self.subTest(count=count):
                photos = [
                    f"https://scontent.cdninstagram.com/photo_{n}.jpg"
                    for n in range(1, count + 1)
                ]
                metadata = json.dumps({"status": "ok", "items": [{
                    "caption": {"text": "Album caption"},
                    "carousel_media": [
                        {"image_versions2": {"candidates": [{"url": photo}]}}
                        for photo in photos
                    ],
                }]}).encode()

                def get(url, **kwargs):
                    if url == API:
                        return FakeResponse(metadata)
                    self.assertNotIn("Cookie", kwargs["headers"])
                    number = photos.index(url) + 1
                    return FakeResponse(b"\xff\xd8" + bytes([number]))

                with patch.object(instagram.requests, "get", side_effect=get):
                    result = json.loads(downloader.download_share(
                        page, str(self.root), "",
                        "sessionid=EXAMPLE_TEST_VALUE"))
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["text"], "Album caption")
                self.assertEqual(len(result["files"]), count)
                self.assertEqual(
                    [Path(f).read_bytes() for f in result["files"]],
                    [b"\xff\xd8" + bytes([n]) for n in range(1, count + 1)],
                )
                for path in self.root.iterdir():
                    if path.is_dir():
                        import shutil
                        shutil.rmtree(path)

    def test_carousel_over_twenty_items_is_rejected_without_network_media(self):
        children = [
            {"image_versions2": {"candidates": [{
                "url": "https://scontent.cdninstagram.com/photo.jpg"
            }]}}
        ] * 21
        metadata = json.dumps({"status": "ok", "items": [{
            "carousel_media": children,
        }]}).encode()
        with patch.object(instagram.requests, "get",
                          return_value=FakeResponse(metadata)) as getter, \
                patch.object(downloader, "_video_download",
                             side_effect=RuntimeError("no video")):
            data = json.loads(downloader.download_share(
                "https://www.instagram.com/p/AABBBCCDD/",
                str(self.root), "", "sessionid=EXAMPLE_TEST_VALUE"))
        self.assertEqual(data["status"], "unavailable")
        self.assertEqual(getter.call_count, 1)


if __name__ == "__main__":
    unittest.main()
