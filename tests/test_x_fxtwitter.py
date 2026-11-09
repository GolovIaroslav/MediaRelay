"""Public X fallback contracts; all network calls are mocked."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "src" / "main" / "python"))

import mediarelay_x_fxtwitter as fallback
from mediarelay_x_syndication import XFetchFailure, _verified_url

ID = "604341487988576256"
POST = f"https://x.com/i/status/{ID}"
PHOTO = "https://pbs.twimg.com/media/Example.jpg?name=large"
VIDEO = "https://video.twimg.com/ext_tw_video/123/pu/vid/640x360/movie.mp4?tag=14"
JPEG = b"\xff\xd8PUBLIC_TEST_IMAGE"
MP4 = b"\x00\x00\x00\x18ftypisomVIDEO"


class Response:
    def __init__(self, body, code=200, declared_length=None):
        self.body = body
        self.status_code = code
        self.headers = {"Content-Length": str(
            len(body) if declared_length is None else declared_length)}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, chunk_size=8192):
        for offset in range(0, len(self.body), chunk_size):
            yield self.body[offset:offset + chunk_size]


def payload(media, text="Original public post", tweet_id=ID):
    return json.dumps({"code": 200, "tweet": {
        "id": tweet_id, "provider": "twitter",
        "text": text, "media": media,
    }}).encode("utf-8")


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def test_video_url_can_include_only_a_numeric_cdn_tag(self):
        self.assertEqual(_verified_url(VIDEO, "video"), VIDEO)
        for candidate in (
            VIDEO + "&token=private",
            VIDEO.replace("tag=14", "tag=secret"),
            VIDEO.replace("tag=14", "tag=14&tag=15"),
            VIDEO.replace("video.twimg.com", "video.twimg.com.evil.test"),
            VIDEO.replace("https://", "http://"),
            VIDEO.replace("?tag=14", "?auth_key=secret"),
        ):
            with self.subTest(candidate=candidate):
                self.assertIsNone(_verified_url(candidate, "video"))

    def test_mixed_media_order_and_gif_are_preserved(self):
        media = {"all": [
            {"type": "photo", "url": PHOTO},
            {"type": "gif", "url": VIDEO, "format": "video/mp4"},
            {"type": "photo",
             "url": "https://pbs.twimg.com/media/Another.jpg?name=small"},
        ]}
        calls = []

        def get(url, **kwargs):
            calls.append((url, kwargs))
            self.assertNotIn("Cookie", kwargs["headers"])
            self.assertFalse(kwargs["allow_redirects"])
            if "api.fxtwitter.com" in url:
                self.assertIn(f"/status/{ID}", url)
                return Response(payload(media))
            if "movie.mp4" in url:
                return Response(MP4)
            return Response(JPEG)

        with patch.object(fallback.requests, "get", side_effect=get):
            result = fallback.download_x_post(POST, self.root)
        self.assertEqual([Path(f).name for f in result["files"]],
                         ["1.jpg", "2.mp4", "3.jpg"])
        self.assertEqual(result["animations"], [result["files"][1]])
        self.assertEqual(result["text"], "Original public post")
        self.assertEqual([Path(f).read_bytes() for f in result["files"]],
                         [JPEG, MP4, JPEG])
        self.assertTrue(calls[1][0].endswith("?name=orig"))
        self.assertEqual(calls[2][0], VIDEO)

    def test_video_download_uses_first_party_cdn_only(self):
        media = {"all": [
            {"type": "video", "url": VIDEO, "format": "video/mp4"},
        ]}
        with patch.object(fallback.requests, "get", side_effect=[
            Response(payload(media)), Response(MP4),
        ]) as getter:
            result = fallback.download_x_post(POST, self.root)
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual(result["animations"], [])
        self.assertEqual(getter.call_args_list[1].args[0], VIDEO)

    def test_media_url_cannot_redirect_to_untrusted_host(self):
        media = {"all": [{"type": "video",
                          "url": "https://evil.test/clip.mp4"}]}
        with patch.object(fallback.requests, "get",
                          return_value=Response(payload(media))) as getter:
            with self.assertRaisesRegex(XFetchFailure, "unavailable"):
                fallback.download_x_post(POST, self.root)
        self.assertEqual(getter.call_count, 1)

    def test_text_only_post_has_no_media_requests(self):
        with patch.object(fallback.requests, "get",
                          return_value=Response(payload({}))) as getter:
            result = fallback.download_x_post(POST, self.root)
        self.assertEqual(result["files"], [])
        self.assertEqual(result["text"], "Original public post")
        self.assertEqual(getter.call_count, 1)

    def test_bad_response_and_wrong_identity_are_rejected(self):
        for bad in (
            Response(payload({}, tweet_id="123456789")),
            Response(json.dumps({"code": 401}).encode()),
            Response(b"{}"),
            Response(payload({}), code=302),
            Response(payload({}), declared_length=fallback.MAX_METADATA + 1),
        ):
            with self.subTest(code=bad.status_code, length=bad.headers):
                with patch.object(fallback.requests, "get", return_value=bad):
                    with self.assertRaisesRegex(XFetchFailure, "unavailable"):
                        fallback.download_x_post(POST, self.root)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_no_mixed_album_order_guessing(self):
        media = {"photos": [{"type": "photo", "url": PHOTO}],
                 "videos": [{"type": "video", "url": VIDEO}]}
        with patch.object(fallback.requests, "get",
                          return_value=Response(payload(media))):
            with self.assertRaisesRegex(XFetchFailure, "unavailable"):
                fallback.download_x_post(POST, self.root)

    def test_reject_large_album_and_text_without_download(self):
        cases = (
            payload({"all": [{"type": "photo", "url": PHOTO}] * 11}),
            payload({}, text="A" * 20001),
        )
        for body in cases:
            with patch.object(fallback.requests, "get",
                              return_value=Response(body)) as getter:
                with self.assertRaises(XFetchFailure):
                    fallback.download_x_post(POST, self.root)
                self.assertEqual(getter.call_count, 1)


if __name__ == "__main__":
    unittest.main()
