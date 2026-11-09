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


if __name__ == "__main__":
    unittest.main()
