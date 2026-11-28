"""Android downloader dispatch contracts without optional GPL dependencies."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "src" / "main" / "python"))
sys.path.insert(0, str(ROOT / "probes"))

import mediarelay_download as transfer
import mediarelay_instagram as instagram

X = "https://x.com/u/status/604341487988576256"
IG = "https://www.instagram.com/p/AABBBCCDD/"
REEL = "https://www.instagram.com/reel/AABBBCCDD/"


class DownloadDispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Existing tests never contact the fallback API unexpectedly.
        fallback = patch.object(transfer, "download_x_fxtwitter",
                                side_effect=RuntimeError("unavailable"))
        fallback.start()
        self.addCleanup(fallback.stop)

    def test_x_first_party_unavailable_uses_fxtwitter_before_ytdlp(self):
        def failed_first(url, directory):
            (directory / "incomplete.part").write_bytes(b"incomplete")
            raise RuntimeError("private error with token=NEVER_LOG")

        def fallback_success(url, directory):
            self.assertEqual(list(directory.iterdir()), [])
            self.assertEqual(url, "https://x.com/i/status/604341487988576256")
            clip = directory / "1.mp4"
            clip.write_bytes(b"video")
            return {"files": [str(clip)], "text": "Original X text",
                    "animations": [], "music_seen": False}

        with patch.object(transfer, "download_x_post",
                          side_effect=failed_first), \
                patch.object(transfer, "download_x_fxtwitter",
                             side_effect=fallback_success), \
                patch.object(transfer, "_video_download") as ytdlp:
            result = json.loads(transfer.download_share(
                X + "?s=20", str(self.root), "",
                "sessionid=IG_TEST_MARKER"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "x-fxtwitter")
        self.assertEqual(result["text"], "Original X text")
        self.assertEqual(len(result["files"]), 1)
        self.assertNotIn("NEVER_LOG", json.dumps(result))
        self.assertNotIn("IG_TEST_MARKER", json.dumps(result))
        ytdlp.assert_not_called()

    def test_x_fxtwitter_failure_then_yt_dlp_fallback(self):
        def video(url, directory):
            self.assertEqual(list(directory.iterdir()), [])
            (directory / "clip.mp4").write_bytes(b"video")
            return "Public text"

        with patch.object(transfer, "download_x_post",
                          side_effect=RuntimeError("unavailable")), \
                patch.object(transfer, "download_x_fxtwitter",
                             side_effect=RuntimeError("unavailable")), \
                patch.object(transfer, "_video_download", side_effect=video):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result["engine"], "yt-dlp")
        self.assertEqual(result["status"], "ready")

    def test_x_files_stay_in_private_cache_and_follow_media_order(self):
        def extracted(url, directory):
            self.assertEqual(url, "https://x.com/i/status/604341487988576256")
            for name in ("10.jpg", "2.jpg", "1.jpg"):
                (directory / name).write_bytes(name.encode())
            return {"files": [str(directory / n)
                              for n in ("1.jpg", "2.jpg", "10.jpg")],
                    "text": "X caption", "animations": [], "music_seen": False}

        with patch.object(transfer, "download_x_post", side_effect=extracted):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "x-syndication")
        self.assertEqual(result["text"], "X caption")
        self.assertEqual([Path(p).name for p in result["files"]],
                         ["1.jpg", "2.jpg", "10.jpg"])
        self.assertTrue(all(Path(p).is_relative_to(self.root) for p in result["files"]))
        self.assertNotIn("x.com", result["text"])

    def test_x_animated_gif_retains_verified_mp4_marker(self):
        def extracted(url, directory):
            clip = directory / "1.mp4"
            clip.write_bytes(b"fake-mp4")
            return {"files": [str(clip)], "animations": [str(clip)],
                    "text": "Looping image", "music_seen": False}

        with patch.object(transfer, "download_x_post", side_effect=extracted):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["animations"], result["files"])
        self.assertEqual(Path(result["files"][0]).suffix, ".mp4")

    def test_x_rejects_unverified_album_order(self):
        cases = ([], ["1.jpg"], ["1.jpg", "not-in-cache.jpg"],
                 ["1.jpg", "1.jpg"])
        with patch.object(transfer, "_video_download",
                          side_effect=RuntimeError("video unavailable")):
            for order in cases:
                def extracted(url, directory):
                    (directory / "1.jpg").write_bytes(b"ONE")
                    (directory / "2.jpg").write_bytes(b"TWO")
                    return {"files": [str(directory / p) for p in order],
                            "text": "", "animations": [], "music_seen": False}
                with self.subTest(files=order), patch.object(
                    transfer, "download_x_post", side_effect=extracted
                ):
                    result = json.loads(transfer.download_share(X, str(self.root)))
                    self.assertEqual(result["status"], "unavailable")
                    self.assertEqual(list(self.root.iterdir()), [])

    def test_x_rejects_foreign_gif_path(self):
        def extracted(url, directory):
            clip = directory / "1.mp4"
            clip.write_bytes(b"mp4")
            return {"files": [str(clip)],
                    "animations": [str(directory / "secret.mp4")],
                    "text": "", "music_seen": False}

        with patch.object(transfer, "download_x_post", side_effect=extracted), \
                patch.object(transfer, "_video_download",
                             side_effect=RuntimeError("video unavailable")):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_x_text_only_returns_body_without_cache(self):
        text = "Multilingual post. " * 180
        with patch.object(transfer, "download_x_post", return_value={
            "files": [], "animations": [], "text": text, "music_seen": False,
        }):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result["status"], "text_ready")
        self.assertEqual(result["text"], text)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_x_note_teaser_uses_fallback_full_text(self):
        full = "Long-form complete body with paragraphs.\n" * 35
        with patch.object(transfer, "download_x_post",
                          side_effect=RuntimeError("unavailable")), \
                patch.object(transfer, "download_x_fxtwitter", return_value={
                    "files": [], "animations": [], "text": full,
                    "music_seen": False,
                }) as backup:
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result["status"], "text_ready")
        self.assertEqual(result["text"], full)
        backup.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_x_oversized_text_is_rejected_without_truncation(self):
        with patch.object(transfer, "download_x_post", return_value={
            "files": [], "text": "X" * 20001,
        }), patch.object(transfer, "_video_download",
                         side_effect=RuntimeError("unavailable")):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result, {"status": "text_limit", "platform": "x"})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_x_failure_cleans_partial_before_yt_dlp_fallback(self):
        def first(url, directory):
            (directory / "partial.part").write_bytes(b"data")
            raise RuntimeError("URL with private token=DO_NOT_LOG")

        def second(url, directory):
            self.assertEqual(list(directory.iterdir()), [])
            (directory / "movie.mp4").write_bytes(b"full")

        with patch.object(transfer, "download_x_post", side_effect=first), \
                patch.object(transfer, "_video_download", side_effect=second):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "yt-dlp")
        self.assertNotIn("DO_NOT_LOG", json.dumps(result))

    def test_x_both_extractions_failed_do_not_echo_private_values(self):
        with patch.object(transfer, "download_x_post",
                          side_effect=RuntimeError("sessionid=SECRET")), \
                patch.object(transfer, "_video_download",
                             side_effect=RuntimeError("token=SECRET")):
            result = json.loads(transfer.download_share(X, str(self.root)))
        self.assertEqual(result, {"status": "unavailable", "platform": "x"})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_instagram_authenticated_post_uses_rest_with_ephemeral_cookie(self):
        calls = []
        def extracted(url, directory, cookies):
            calls.append((url, cookies))
            photo = directory / "1.jpg"
            photo.write_bytes(b"photo")
            return {"files": [str(photo)], "text": "Original caption",
                    "animations": [], "music_seen": False}

        with patch.object(instagram, "download_instagram_post", side_effect=extracted):
            result = json.loads(transfer.download_share(
                IG, str(self.root), "", "csrftoken=abc; sessionid=SECRETSESSION"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "instagram-rest")
        self.assertEqual(result["text"], "Original caption")
        self.assertEqual(calls[0][1], {
            "csrftoken": "abc", "sessionid": "SECRETSESSION",
        })
        self.assertNotIn("SECRETSESSION", json.dumps(result))

    def test_instagram_rest_album_retains_metadata_order_and_caption(self):
        def extracted(url, directory, cookies):
            for p in ("1.jpg", "10.jpg", "2.jpg"):
                (directory / p).write_bytes(p.encode())
            return {"files": [str(directory / p)
                              for p in ("1.jpg", "2.jpg", "10.jpg")],
                    "text": "Original Insta text", "animations": [],
                    "music_seen": False}
        with patch.object(instagram, "download_instagram_post", side_effect=extracted):
            result = json.loads(transfer.download_share(
                IG, str(self.root), "", "sessionid=VALID"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "instagram-rest")
        self.assertEqual([Path(p).name for p in result["files"]],
                         ["1.jpg", "2.jpg", "10.jpg"])

    def test_anonymous_instagram_reel_uses_video_engine(self):
        def fake_video(url, directory):
            self.assertEqual(url, REEL)
            (directory / "reel.mp4").write_bytes(b"video")
            return "Published caption"
        with patch.object(transfer, "_video_download", side_effect=fake_video):
            result = json.loads(transfer.download_share(REEL, str(self.root)))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "yt-dlp")
        self.assertEqual(result["text"], "Published caption")

    def test_authenticated_reel_prefers_original_video_over_rest_thumbnail(self):
        # The authenticated REST response can expose only a still image for
        # a Reel with music. Try the playable original video first.
        def native_reel(url, directory):
            self.assertEqual(url, REEL)
            (directory / "original.mp4").write_bytes(b"video with original audio")
            return "Reel original caption"

        with patch.object(transfer, "_video_download", side_effect=native_reel) as video, \
                patch.object(instagram, "download_instagram_post") as rest:
            result = json.loads(transfer.download_share(
                REEL, str(self.root), "", "sessionid=TEST_SESSION"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "yt-dlp")
        self.assertEqual([Path(p).suffix for p in result["files"]], [".mp4"])
        video.assert_called_once()
        rest.assert_not_called()

    def test_authenticated_reel_uses_rest_fallback_when_video_unavailable(self):
        def static_fallback(url, directory, cookies):
            self.assertEqual(url, REEL)
            self.assertEqual(cookies["sessionid"], "TEST_SESSION")
            photo = directory / "still.jpg"
            photo.write_bytes(b"jpeg fallback")
            return {"files": [str(photo)], "text": "Original caption",
                    "animations": [], "music_seen": True}

        with patch.object(transfer, "_video_download",
                          side_effect=RuntimeError("video unavailable")) as video, \
                patch.object(instagram, "download_instagram_post",
                             side_effect=static_fallback) as rest:
            result = json.loads(transfer.download_share(
                REEL, str(self.root), "", "sessionid=TEST_SESSION"))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["engine"], "instagram-rest")
        self.assertTrue(result["music_omitted"])
        video.assert_called_once()
        rest.assert_called_once()


if __name__ == "__main__":
    unittest.main()
