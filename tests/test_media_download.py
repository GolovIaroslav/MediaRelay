"""Offline contracts for the bounded Android media-cache downloader."""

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

X_URL = "https://x.com/user/status/604341487988576256"
YT_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


class DownloadContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)



    def test_rejects_untrusted_input_without_writes(self):
        report = json.loads(transfer.download_share(
            "https://twitter.com.evil.test/a/status/604341487988576256", str(self.root)))
        self.assertEqual(report["status"], "unsupported")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_cache_root(self):
        report = json.loads(transfer.download_share(X_URL, str(self.root / "missing")))
        self.assertEqual(report["status"], "invalid_cache")

    def test_instagram_webview_cookies_require_session_and_are_sanitized(self):
        self.assertEqual(transfer._instagram_cookies(
            "csrftoken=csrf; sessionid=abc%3A123; ds_user_id=123"
        ), {"csrftoken": "csrf", "sessionid": "abc%3A123", "ds_user_id": "123"})
        for invalid in ("", "csrftoken=csrf", "sessionid=hello\nCookie:evil",
                        "sessionid=" + "A" * 9000):
            with self.subTest(invalid=invalid[:12]):
                self.assertEqual(transfer._instagram_cookies(invalid), {})













    @patch("yt_dlp.YoutubeDL")
    def test_shorts_uses_original_title_when_description_is_empty(self, youtube):
        downloader = youtube.return_value.__enter__.return_value
        downloader.extract_info.return_value = {
            "title": "Original Shorts caption #tag", "description": ""
        }
        self.assertEqual(
            transfer._video_download("https://www.youtube.com/shorts/ABCDEFGHIJK", self.root),
            "Original Shorts caption #tag"
        )

    @patch("yt_dlp.YoutubeDL")
    def test_yt_dlp_does_not_invent_title_if_metadata_is_missing(self, youtube):
        downloader = youtube.return_value.__enter__.return_value
        downloader.extract_info.return_value = {"description": None, "title": None}
        self.assertEqual(transfer._video_download(YT_URL, self.root), "")

    @patch.object(transfer, "_video_download")
    def test_shorts_description_is_preserved_without_source_link(self, video):
        original = "A Shorts caption with #tags"
        def fake(url, directory):
            (directory / "shorts.mp4").write_bytes(b"video")
            return original
        video.side_effect = fake
        report = json.loads(transfer.download_share(
            "https://youtube.com/shorts/ABCDEFGHIJK", str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["text"], original)
        self.assertNotIn(report["source"], report["text"])

    @patch.object(transfer, "_video_download")
    def test_yt_dlp_post_description_beyond_limit_is_rejected_without_truncation(self, video):
        def fake(url, directory):
            (directory / "clip.mp4").write_bytes(b"media")
            return "A" * 20001
        video.side_effect = fake
        report = json.loads(transfer.download_share(YT_URL, str(self.root)))
        self.assertEqual(report["status"], "text_limit")
        self.assertEqual(list(self.root.iterdir()), [])

    @patch("yt_dlp.YoutubeDL")
    def test_video_metadata_description_returns_actual_post_text(self, youtube):
        downloader = youtube.return_value.__enter__.return_value
        downloader.extract_info.return_value = {"description": "Original video description"}
        result = transfer._video_download(YT_URL, self.root)
        self.assertEqual(result, "Original video description")







    @patch.object(transfer, "_video_download")
    def test_youtube_chooses_video_engine(self, video):
        video.side_effect = lambda url, directory: (directory / "clip.mp4").write_bytes(b"video")
        report = json.loads(transfer.download_share(YT_URL, str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["engine"], "yt-dlp")
        self.assertEqual(report["total_bytes"], 5)



    @patch.object(transfer, "_video_download")
    def test_oversized_media_is_rejected_and_deleted(self, video):
        def write_large(url, directory):
            with (directory / "too_large.mp4").open("wb") as output:
                output.truncate(transfer.MAX_TOTAL_BYTES + 1)
        video.side_effect = write_large
        result = json.loads(transfer.download_share(YT_URL, str(self.root)))
        self.assertEqual(result["status"], "size_limit")
        self.assertEqual(list(self.root.iterdir()), [])

    @patch.object(transfer, "_video_download")
    def test_empty_response_is_failure(self, video):
        result = json.loads(transfer.download_share(YT_URL, str(self.root)))
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_video_selects_smaller_complete_format_before_oversized_best(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            formats = [
                {"format_id": "360", "ext": "mp4", "height": 360,
                 "filesize": 16 * 1024 * 1024, "vcodec": "avc1", "acodec": "mp4a"},
                {"format_id": "audio_missing", "ext": "mp4", "height": 720,
                 "filesize": 8 * 1024 * 1024, "vcodec": "avc1", "acodec": "none"},
                {"format_id": "720", "ext": "mp4", "height": 720,
                 "filesize": 70 * 1024 * 1024, "vcodec": "avc1", "acodec": "mp4a"},
            ]
            picked = list(pick({"formats": formats, "incomplete_formats": False}))
        self.assertEqual([item["format_id"] for item in picked], ["360"])

    def test_video_selects_estimated_in_budget_progressive_before_unknown_size(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            formats = [
                {"format_id": "estimate", "ext": "mp4", "height": 480,
                 "filesize_approx": 24 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "mp4a"},
                {"format_id": "unknown", "ext": "mp4", "height": 1080,
                 "vcodec": "avc1", "acodec": "mp4a"},
            ]
            picked = list(pick({"formats": formats, "incomplete_formats": False}))
        self.assertEqual([item["format_id"] for item in picked], ["estimate"])

    def test_video_can_use_other_progressive_type_with_known_safe_size(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            formats = [
                {"format_id": "webm", "ext": "webm", "height": 480,
                 "filesize": 20 * 1024 * 1024,
                 "vcodec": "vp9", "acodec": "opus"},
                {"format_id": "mp4_big", "ext": "mp4", "height": 1080,
                 "filesize": 100 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "mp4a"},
            ]
            picked = list(pick({"formats": formats, "incomplete_formats": False}))
        self.assertEqual([item["format_id"] for item in picked], ["webm"])

    def test_video_does_not_fall_back_to_known_oversized_progressive(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            formats = [
                {"format_id": "large", "ext": "mp4", "height": 720,
                 "filesize": 90 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "mp4a"},
                {"format_id": "estimate_too_large", "ext": "mp4", "height": 1080,
                 "filesize_approx": 80 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "mp4a"},
            ]
            self.assertEqual(list(pick({
                "formats": formats, "incomplete_formats": False
            })), [])

    def test_video_unknown_size_uses_runtime_byte_limit(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            unknown = {"format_id": "unknown", "ext": "mp4", "height": 360,
                       "vcodec": "avc1", "acodec": "mp4a"}
            selected = list(pick({
                "formats": [unknown], "incomplete_formats": False
            }))
        self.assertEqual(selected, [unknown])
        with patch("yt_dlp.YoutubeDL") as youtube:
            transfer._video_download(YT_URL, self.root)
        opts = youtube.call_args.args[0]
        self.assertEqual(opts["max_filesize"], transfer.MAX_TOTAL_BYTES)
        with self.assertRaisesRegex(transfer.TransferFailure, "too_large"):
            opts["progress_hooks"][0]({
                "status": "downloading",
                "downloaded_bytes": transfer.MAX_TOTAL_BYTES + 1,
            })

    def test_video_accepts_original_240p_with_audio_when_360p_does_not_exist(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            formats = [
                {"format_id": "240", "ext": "mp4", "height": 240,
                 "filesize": 6 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "mp4a"},
                {"format_id": "720_video_only", "ext": "mp4", "height": 720,
                 "filesize": 12 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "none"},
            ]
            picked = list(pick({"formats": formats, "incomplete_formats": False}))
        self.assertEqual([item["format_id"] for item in picked], ["240"])

    def test_video_prefers_360p_to_240p_when_both_within_budget(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            formats = [
                {"format_id": "240", "ext": "mp4", "height": 240,
                 "filesize": 4 * 1024 * 1024, "vcodec": "avc1", "acodec": "mp4a"},
                {"format_id": "360", "ext": "mp4", "height": 360,
                 "filesize_approx": 10 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "mp4a"},
            ]
            picked = list(pick({"formats": formats, "incomplete_formats": False}))
        self.assertEqual([item["format_id"] for item in picked], ["360"])

    def test_video_rejects_silent_and_oversized_240p_fallback(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            pick = ydl.build_format_selector(transfer._bounded_video_format())
            formats = [
                {"format_id": "240_silent", "ext": "mp4", "height": 240,
                 "filesize": 8 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "none"},
                {"format_id": "240_large", "ext": "mp4", "height": 240,
                 "filesize": 70 * 1024 * 1024,
                 "vcodec": "avc1", "acodec": "mp4a"},
            ]
            self.assertEqual(list(pick({
                "formats": formats, "incomplete_formats": False
            })), [])

    @patch.object(transfer, "_video_download")
    def test_manual_video_prepares_one_file_up_to_separate_cap(self, video):
        manual = self.root / "manual-share"
        manual.mkdir()
        def create(url, directory, quickjs, max_bytes):
            self.assertEqual(max_bytes, transfer.MANUAL_MAX_BYTES)
            self.assertEqual(url, YT_URL)
            (directory / "video.mp4").write_bytes(b"MEDIA-ONLY-NO-PLAYBACK")
        video.side_effect = create
        result = json.loads(transfer.download_manual_video(YT_URL, str(manual)))
        self.assertEqual(result, {"status": "ready", "bytes": 22})
        folders = list(manual.iterdir())
        self.assertEqual(len(folders), 1)
        self.assertTrue(folders[0].name.startswith("relay-"))
        self.assertTrue((folders[0] / "video.mp4").is_file())
        self.assertNotIn("file", result)
        video.assert_called_once()

    @patch.object(transfer, "_video_download")
    def test_manual_video_rejects_second_preparation_without_deleting_first(self, video):
        manual = self.root / "manual-share"
        manual.mkdir()
        existing = manual / "relay-00000000000000000000000000000000"
        existing.mkdir()
        saved = existing / "video.mp4"
        saved.write_bytes(b"prior clip")
        result = json.loads(transfer.download_manual_video(YT_URL, str(manual)))
        self.assertEqual(result, {"status": "already_prepared"})
        self.assertEqual(saved.read_bytes(), b"prior clip")
        video.assert_not_called()

    @patch.object(transfer, "_video_download")
    def test_manual_video_size_limit_removes_partial_files(self, video):
        manual = self.root / "manual-share"
        manual.mkdir()
        def fail(url, directory, quickjs, max_bytes):
            with (directory / "too-big.mp4").open("wb") as file:
                file.truncate(transfer.MANUAL_MAX_BYTES + 1)
        video.side_effect = fail
        self.assertEqual(json.loads(transfer.download_manual_video(YT_URL, str(manual))),
                         {"status": "size_limit"})
        self.assertEqual(list(manual.iterdir()), [])

    @patch.object(transfer, "_video_download")
    def test_manual_video_rejects_multiple_files_and_cleans_up(self, video):
        manual = self.root / "manual-share"
        manual.mkdir()
        def many(url, directory, quickjs, max_bytes):
            (directory / "one.mp4").write_bytes(b"one")
            (directory / "two.mp4").write_bytes(b"two")
        video.side_effect = many
        self.assertEqual(json.loads(transfer.download_manual_video(YT_URL, str(manual))),
                         {"status": "unavailable"})
        self.assertEqual(list(manual.iterdir()), [])

    @patch.object(transfer, "_video_download")
    def test_manual_video_rejects_nonvideo_extension(self, video):
        manual = self.root / "manual-share"
        manual.mkdir()
        video.side_effect = lambda url, directory, quickjs, max_bytes: (
            (directory / "document.txt").write_bytes(b"fake")
        )
        self.assertEqual(json.loads(transfer.download_manual_video(YT_URL, str(manual))),
                         {"status": "unavailable"})
        self.assertEqual(list(manual.iterdir()), [])

    @patch.object(transfer, "_video_download", side_effect=RuntimeError("secret=NEVER_LOG"))
    def test_manual_video_redacts_errors_and_does_not_leak_cache(self, video):
        manual = self.root / "manual-share"
        manual.mkdir()
        data = transfer.download_manual_video(YT_URL, str(manual))
        self.assertEqual(json.loads(data), {"status": "unavailable"})
        self.assertNotIn("NEVER_LOG", data)
        self.assertEqual(list(manual.iterdir()), [])

    def test_manual_video_requires_explicit_named_private_directory(self):
        self.assertEqual(json.loads(transfer.download_manual_video(YT_URL, str(self.root))),
                         {"status": "already_prepared"})
        self.assertEqual(json.loads(transfer.download_manual_video(
            "https://evil.example/video", str(self.root / "missing")
        )), {"status": "unsupported"})

    def test_manual_video_yt_dlp_separate_cap_and_audio_preservation(self):
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True}) as ydl:
            selector = ydl.build_format_selector(
                transfer._bounded_video_format(transfer.MANUAL_MAX_BYTES)
            )
            options = [
                {"format_id": "max-48", "ext": "mp4", "height": 360,
                 "filesize": 40 * 1024 * 1024, "vcodec": "avc1", "acodec": "mp4a"},
                {"format_id": "manual", "ext": "mp4", "height": 720,
                 "filesize": 100 * 1024 * 1024, "vcodec": "avc1", "acodec": "mp4a"},
            ]
            picked = list(selector({"formats": options, "incomplete_formats": False}))
        self.assertEqual([item["format_id"] for item in picked], ["manual"])
        with patch("yt_dlp.YoutubeDL") as extractor:
            transfer._video_download(YT_URL, self.root, max_bytes=transfer.MANUAL_MAX_BYTES)
        params = extractor.call_args.args[0]
        self.assertEqual(params["max_filesize"], transfer.MANUAL_MAX_BYTES)
        with self.assertRaisesRegex(transfer.TransferFailure, "too_large"):
            params["progress_hooks"][0]({
                "status": "downloading",
                "downloaded_bytes": transfer.MANUAL_MAX_BYTES + 1,
            })

    @patch("mediarelay_download.shutil.which", return_value="/usr/bin/node")
    def test_youtube_host_runtime_is_explicit(self, node):
        from yt_dlp import YoutubeDL
        with patch("yt_dlp.YoutubeDL") as mock:
            transfer._video_download(YT_URL, self.root)
            options = mock.call_args.args[0]
            self.assertEqual(options["js_runtimes"], {"node": {}})
            self.assertEqual(options["max_filesize"], transfer.MAX_TOTAL_BYTES)
            self.assertEqual(options["noplaylist"], True)

    def test_android_uses_explicit_bundled_quickjs_without_using_node(self):
        binary = self.root / "libqjs.so"
        binary.write_bytes(b"placeholder executable for runtime option test")
        binary.chmod(0o700)
        self.assertEqual(transfer._native_quickjs(str(binary)), str(binary))
        with patch("yt_dlp.YoutubeDL") as mock, \
                patch("mediarelay_download.shutil.which", return_value="/usr/bin/node"):
            transfer._video_download(YT_URL, self.root, str(binary))
            self.assertEqual(mock.call_args.args[0]["js_runtimes"], {
                "quickjs": {"path": str(binary)}
            })

    @patch.object(transfer, "_video_download")
    def test_android_download_passes_only_approved_quickjs_path(self, video):
        binary = self.root / "libqjs.so"
        binary.write_bytes(b"placeholder")
        binary.chmod(0o700)
        video.side_effect = lambda url, directory, runtime: (
            (directory / "clip.mp4").write_bytes(b"video")
        )
        report = json.loads(transfer.download_share(YT_URL, str(self.root), str(binary)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(video.call_args.args[2], str(binary))

    @patch("mediarelay_download.shutil.which", return_value=None)
    def test_untrusted_or_missing_native_runtime_never_enabled(self, node):
        valid = self.root / "libqjs.so"
        valid.write_bytes(b"contents")
        valid.chmod(0o600)
        self.assertIsNone(transfer._native_quickjs(str(valid)))
        self.assertIsNone(transfer._native_quickjs("../libqjs.so"))
        self.assertIsNone(transfer._native_quickjs(str(self.root / "not-qjs")))
        with patch("yt_dlp.YoutubeDL") as mock:
            transfer._video_download(YT_URL, self.root, transfer._native_quickjs(str(valid)))
            self.assertEqual(mock.call_args.args[0]["js_runtimes"], {})

    def test_youtube_one_video_does_not_raise_max_download_limit(self):
        with patch("yt_dlp.YoutubeDL") as mock:
            transfer._video_download(YT_URL, self.root)
            self.assertNotIn("max_downloads", mock.call_args.args[0])

    @patch("mediarelay_download.shutil.which", return_value=None)
    def test_youtube_without_runtime_does_not_claim_node(self, node):
        with patch("yt_dlp.YoutubeDL") as mock:
            transfer._video_download(YT_URL, self.root)
            self.assertEqual(mock.call_args.args[0]["js_runtimes"], {})



if __name__ == "__main__":
    unittest.main()
