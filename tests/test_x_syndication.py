"""Offline tests for the standalone public X embed extractor."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "src" / "main" / "python"))
import mediarelay_x_syndication as x

ID = "604341487988576256"
POST = f"https://x.com/i/status/{ID}"
PHOTO = "https://pbs.twimg.com/media/Example_photo.jpg"
VIDEO = "https://video.twimg.com/ext_tw_video/123/pu/vid/640x360/file.mp4"
JPEG = b"\xff\xd8PUBLIC_TEST_IMAGE"
MP4 = b"\x00\x00\x00\x18ftypisomVIDEO"


class Response:
    def __init__(self, body, code=200, size=None):
        self.body = body
        self.status_code = code
        self.headers = {"Content-Length": str(len(body) if size is None else size)}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, chunk_size=8192):
        for start in range(0, len(self.body), chunk_size):
            yield self.body[start:start + chunk_size]


def post(details, text="Original post text", identity=ID):
    return json.dumps({
        "__typename": "Tweet", "id_str": identity, "text": text,
        "mediaDetails": details,
    }).encode()


class XEmbedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_album_and_animation_follow_metadata_order(self):
        details = [
            {"type": "photo", "media_url_https": PHOTO},
            {"type": "animated_gif", "video_info": {
                "variants": [{"content_type": "application/x-mpegURL",
                              "url": "https://video.twimg.com/playlist.m3u8"},
                             {"content_type": "video/mp4", "url": VIDEO}]}},
            {"type": "photo",
             "media_url_https": "https://pbs.twimg.com/media/second.png"},
        ]
        calls = []

        def get(url, **kwargs):
            calls.append((url, kwargs))
            if "tweet-result" in url:
                return Response(post(details))
            self.assertNotIn("Cookie", kwargs["headers"])
            self.assertFalse(kwargs["allow_redirects"])
            if "file.mp4" in url:
                return Response(MP4)
            return Response(JPEG)

        with patch.object(x.requests, "get", side_effect=get):
            result = x.download_x_post(POST, self.root)
        self.assertEqual(result["text"], "Original post text")
        self.assertEqual([Path(p).name for p in result["files"]],
                         ["1.jpg", "2.mp4", "3.jpg"])
        self.assertEqual(result["animations"], [result["files"][1]])
        self.assertEqual([Path(p).read_bytes() for p in result["files"]],
                         [JPEG, MP4, JPEG])
        self.assertEqual(calls[0][1]["params"]["token"], "0")
        self.assertEqual(calls[0][1]["params"]["id"], ID)
        self.assertTrue(calls[1][0].endswith("?name=orig"))
        self.assertTrue(calls[3][0].endswith("?name=orig"))

    def test_high_bitrate_oversize_falls_back_to_smaller_mp4(self):
        small = "https://video.twimg.com/ext_tw_video/123/pu/vid/320x180/small.mp4"
        details = [{"type": "video", "video_info": {"variants": [
            {"content_type": "video/mp4", "bitrate": 350000, "url": small},
            {"content_type": "video/mp4", "bitrate": 900000, "url": VIDEO},
        ]}}]
        observed = []

        def get(url, **kwargs):
            observed.append(url)
            if "tweet-result" in url:
                return Response(post(details))
            if url == VIDEO:
                return Response(b"", size=x.MAX_BYTES + 1)
            self.assertEqual(url, small)
            return Response(MP4)

        with patch.object(x.requests, "get", side_effect=get):
            result = x.download_x_post(POST, self.root)
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual(Path(result["files"][0]).read_bytes(), MP4)
        self.assertEqual(observed[-2:], [VIDEO, small])

    def test_text_only_tweet_requires_no_media_requests(self):
        with patch.object(x.requests, "get", return_value=Response(post([]))) as get:
            result = x.download_x_post(POST, self.root)
        self.assertEqual(result["files"], [])
        self.assertEqual(result["text"], "Original post text")
        self.assertEqual(get.call_count, 1)

    def test_long_note_reference_never_delivers_embed_teaser(self):
        # X's public embed may contain only a teaser and a note_tweet ID.
        post_body = json.loads(post([], text="First sentence only"))
        post_body["note_tweet"] = {"id": "ONLY_REFERENCE_ID"}
        with patch.object(x.requests, "get",
                          return_value=Response(json.dumps(post_body).encode())) as get:
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)
        self.assertEqual(get.call_count, 1)

    def test_unified_card_photo_is_media_not_text_only(self):
        # A public X post can attach a photo to a unified_card rather than
        # mediaDetails. Card media must be delivered as a separate file.
        unified = {
            "type": "image_website",
            "components": ["media_1", "details_1"],
            "component_objects": {
                "media_1": {"type": "media", "data": {"id": "3_12345678"}},
                "details_1": {"type": "details", "data": {}},
            },
            "media_entities": {
                "3_12345678": {"type": "photo",
                               "media_url_https": PHOTO},
            },
        }
        body = json.dumps({
            "__typename": "Tweet", "id_str": ID,
            "text": "Card with original photo",
            "card": {"name": "unified_card", "binding_values": {
                "unified_card": {
                    "type": "STRING",
                    "string_value": json.dumps(unified),
                },
            }},
        }).encode()
        calls = []

        def get(url, **kwargs):
            calls.append(url)
            if "tweet-result" in url:
                return Response(body)
            self.assertEqual(url, PHOTO + "?name=orig")
            return Response(JPEG)

        with patch.object(x.requests, "get", side_effect=get):
            output = x.download_x_post(POST, self.root)
        self.assertEqual(output["text"], "Card with original photo")
        self.assertEqual([Path(path).name for path in output["files"]],
                         ["1.jpg"])
        self.assertEqual(Path(output["files"][0]).read_bytes(), JPEG)
        self.assertEqual(len(calls), 2)

    def test_invalid_unified_card_media_reference_forces_fallback(self):
        malformed = {
            "components": ["media_1"],
            "component_objects": {
                "media_1": {"type": "media", "data": {"id": "3_missing"}},
            },
            "media_entities": {
                "3_real": {"type": "photo", "media_url_https": PHOTO},
            },
        }
        body = json.dumps({
            "__typename": "Tweet", "id_str": ID, "text": "Attached photo",
            "card": {"name": "unified_card", "binding_values": {
                "unified_card": {
                    "type": "STRING", "string_value": json.dumps(malformed),
                },
            }},
        }).encode()
        with patch.object(x.requests, "get",
                          return_value=Response(body)) as get:
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)
        self.assertEqual(get.call_count, 1)

    def test_missing_media_details_with_video_metadata_requires_fallback(self):
        # X sometimes omits mediaDetails while still flagging a video. A
        # text-only result would silently discard the actual attached media.
        body = json.dumps({
            "__typename": "Tweet", "id_str": ID,
            "text": "Post with video", "video": {"variants": [
                {"contentType": "video/mp4", "url": VIDEO},
            ]},
        }).encode()
        with patch.object(x.requests, "get", return_value=Response(body)):
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)

    def test_rejects_untrusted_media_hosts_before_request(self):
        for url in (
            "https://pbs.twimg.com.evil.test/media/photo.jpg",
            "https://127.0.0.1/media/photo.jpg",
            "http://pbs.twimg.com/media/photo.jpg",
            "https://user:pw@pbs.twimg.com/media/photo.jpg",
            "https://pbs.twimg.com:8443/media/photo.jpg",
            "https://pbs.twimg.com/avatars/photo.jpg",
        ):
            with self.subTest(url=url):
                self.assertIsNone(x._verified_url(url, "image"))
        self.assertIsNone(x._verified_url(
            "https://video.twimg.com/ext_tw_video/a/../secret.mp4", "video"))
        self.assertIsNone(x._verified_url(
            "https://evil.test/movie.mp4", "video"))

    def test_unexpected_redirect_never_followed(self):
        with patch.object(x.requests, "get",
                          return_value=Response(post([]), code=302)) as get:
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_wrong_post_identity_is_rejected(self):
        with patch.object(x.requests, "get",
                          return_value=Response(post([], identity="123456789"))):
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)

    def test_too_many_items_rejected_before_download(self):
        details = [{"type": "photo", "media_url_https": PHOTO}] * (x.MAX_ITEMS + 1)
        with patch.object(x.requests, "get",
                          return_value=Response(post(details))) as get:
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)
        self.assertEqual(get.call_count, 1)

    def test_media_signature_rejected_and_temp_file_removed(self):
        with patch.object(x.requests, "get", side_effect=[
            Response(post([{"type": "photo", "media_url_https": PHOTO}])),
            Response(b"not-an-image"),
        ]):
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_max_metadata_size_checked_before_json_decode(self):
        with patch.object(x.requests, "get",
                          return_value=Response(b"{}", size=x.MAX_METADATA + 1)):
            with self.assertRaisesRegex(x.XFetchFailure, "unavailable"):
                x.download_x_post(POST, self.root)


if __name__ == "__main__":
    unittest.main()
