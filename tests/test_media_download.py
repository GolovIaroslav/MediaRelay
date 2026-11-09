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

    @patch.object(transfer, "_gallery_download")
    def test_instagram_authenticated_reel_uses_gallery_first_without_echoing_cookie(self, gallery):
        seen = []
        def fake(*args):
            seen.append(args)
            file = args[1] / "insta.mp4"
            file.write_bytes(b"authenticated video")
            return {"files": [file], "text": "IG text", "music_seen": False,
                    "animations": []}
        gallery.side_effect = fake
        header = "csrftoken=test; sessionid=private_session_value"
        report = transfer.download_share(
            "https://www.instagram.com/reel/AABBBCCDD/", str(self.root),
            "", header
        )
        data = json.loads(report)
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["engine"], "gallery-dl")
        self.assertEqual(seen[0][4], {
            "csrftoken": "test", "sessionid": "private_session_value"
        })
        self.assertNotIn("private_session_value", report)

    @patch.object(transfer, "_gallery_download")
    def test_instagram_reel_over_old_twelve_megabyte_limit_is_accepted(self, gallery):
        def fake(url, directory, size_cap, item_cap):
            self.assertEqual(size_cap, transfer.MAX_TOTAL_BYTES)
            self.assertEqual(item_cap, 4)
            video = directory / "large-reel.mp4"
            with video.open("wb") as stream:
                stream.truncate(13 * 1024 * 1024)
            return {"files": [video], "text": "", "music_seen": False,
                    "animations": []}
        gallery.side_effect = fake
        data = json.loads(transfer.download_share(
            "https://www.instagram.com/reel/AABBBCCDD/", str(self.root)
        ))
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["total_bytes"], 13 * 1024 * 1024)

    @patch.object(transfer, "_gallery_download")
    def test_instagram_cookie_never_leaks_to_x_extractor(self, gallery):
        def fake(*args):
            self.assertEqual(len(args), 4)
            (args[1] / "photo.jpg").write_bytes(b"photo")
        gallery.side_effect = fake
        report = transfer.download_share(
            X_URL, str(self.root), "", "sessionid=IG_PRIVATE"
        )
        self.assertEqual(json.loads(report)["status"], "ready")
        self.assertNotIn("IG_PRIVATE", report)

    @patch.object(transfer, "_gallery_download")
    def test_gallery_result_has_only_private_files(self, gallery):
        def write_image(url, directory, per_file_cap, count):
            (directory / "photo.jpg").write_bytes(b"image")
        gallery.side_effect = write_image
        report = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["engine"], "gallery-dl")
        self.assertEqual(report["total_bytes"], 5)
        self.assertEqual(Path(report["cache_dir"]).parent, self.root)
        self.assertEqual(Path(report["files"][0]).parent, Path(report["cache_dir"]))
        self.assertTrue(Path(report["files"][0]).is_relative_to(self.root))
        self.assertEqual(report["source"], "https://x.com/i/status/604341487988576256")
        self.assertEqual(len(list(self.root.iterdir())), 1)

    @patch.object(transfer, "_gallery_download")
    def test_album_files_follow_extractor_order_not_alphabetical(self, gallery):
        order = ("photo1.jpg", "photo2.jpg", "photo10.jpg")
        def fake_gallery(url, directory, size, limit):
            for name in order:
                (directory / name).write_bytes(name.encode())
            return [directory / name for name in order]
        gallery.side_effect = fake_gallery
        report = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual([Path(f).name for f in report["files"]], list(order))
        self.assertNotEqual(list(order), sorted(order))

    @patch.object(transfer, "_video_download", side_effect=RuntimeError("fallback disabled"))
    @patch.object(transfer, "_gallery_download")
    def test_album_rejects_missing_or_foreign_order_instead_of_guessing(self, gallery, video):
        for observed in ([], ["photo1.jpg"], ["photo1.jpg", "ghost.jpg"],
                         ["photo1.jpg", "photo1.jpg"]):
            with self.subTest(order=observed):
                def fake_gallery(url, directory, size, limit):
                    (directory / "photo1.jpg").write_bytes(b"one")
                    (directory / "photo2.jpg").write_bytes(b"two")
                    return [directory / name for name in observed]
                gallery.side_effect = fake_gallery
                report = json.loads(transfer.download_share(X_URL, str(self.root)))
                self.assertEqual(report["status"], "unavailable")
                self.assertEqual(list(self.root.iterdir()), [])

    def test_gallery_download_registers_after_hook(self):
        from gallery_dl import config, job
        class FakeJob:
            def __init__(self, url):
                self.url = url
            def register_hooks(self, mapping):
                self.hooks = mapping
            def run(self):
                class PathFmt:
                    path = str(self.root / "fake.jpg")
                    kwdict = {"content": "Original full X post"}
                self.hooks["post"](PathFmt())
                self.hooks["after"](PathFmt())
                return 0
        with patch.object(job, "DownloadJob", FakeJob):
            # Bind test cache directory rather than the nested fake instance.
            FakeJob.root = self.root
            ordered = transfer._gallery_download(X_URL, self.root, 2000, 4)
        self.assertEqual(ordered, {
            "files": [str(self.root / "fake.jpg")],
            "text": "Original full X post",
            "music_seen": False,
            "animations": [],
        })
        self.assertIsNone(config.get(("extractor",), "file-range"))

    def test_gallery_hook_marks_only_explicit_music_metadata(self):
        from gallery_dl import job

        class FakeJob:
            def __init__(self, url):
                pass

            def register_hooks(self, hooks):
                self.hooks = hooks

            def run(self):
                class PathFmt:
                    path = "ignored.jpg"
                    kwdict = {"audio_title": "Original track", "description": "Post"}

                self.hooks["post"](PathFmt())
                self.hooks["after"](PathFmt())
                return 0

        with patch.object(job, "DownloadJob", FakeJob):
            report = transfer._gallery_download(
                "https://www.instagram.com/p/DbB2nNjkkGb/", self.root, 4000, 4
            )
        self.assertTrue(report["music_seen"])
        self.assertEqual(report["text"], "Post")

    def test_x_animated_gif_mp4_keeps_verified_animation_metadata(self):
        from gallery_dl import job

        class FakeJob:
            def __init__(self, url):
                pass
            def register_hooks(self, hooks):
                self.hooks = hooks
            def run(self):
                class PathFmt:
                    path = str(self.root / "animated.mp4")
                    kwdict = {"type": "animated_gif", "content": "A looping animation"}
                self.hooks["post"](PathFmt())
                self.hooks["after"](PathFmt())
                return 0

        FakeJob.root = self.root
        with patch.object(job, "DownloadJob", FakeJob):
            data = transfer._gallery_download(X_URL, self.root, 4000, 4)
        self.assertEqual(data["animations"], [str(self.root / "animated.mp4")])
        self.assertEqual(data["text"], "A looping animation")

    @patch.object(transfer, "_gallery_download")
    def test_x_gif_manifest_preserved_without_reencoding(self, gallery):
        def fake(url, directory, per_file_cap, count):
            animation = directory / "clip.mp4"
            animation.write_bytes(b"mp4 bytes")
            return {"files": [animation], "animations": [str(animation)],
                    "text": "GIF post", "music_seen": False}
        gallery.side_effect = fake
        data = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["animations"], data["files"])
        self.assertEqual(Path(data["files"][0]).suffix, ".mp4")

    @patch.object(transfer, "_gallery_download")
    def test_x_rejects_animations_outside_verified_download(self, gallery):
        def fake(url, directory, per_file_cap, count):
            file = directory / "normal.mp4"
            file.write_bytes(b"regular video")
            return {"files": [file], "animations": [str(directory / "other.mp4")],
                    "text": "", "music_seen": False}
        gallery.side_effect = fake
        data = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(data["status"], "unavailable")
        self.assertEqual(list(self.root.iterdir()), [])

    @patch.object(transfer, "_gallery_download")
    def test_instagram_post_description_is_preserved_for_separate_text(self, gallery):
        def fake(url, directory, per_file_cap, count):
            (directory / "picture.jpg").write_bytes(b"photo")
            return {"files": [directory / "picture.jpg"],
                    "text": "Original Instagram caption", "music_seen": False}
        gallery.side_effect = fake
        report = json.loads(transfer.download_share(
            "https://www.instagram.com/p/DbB2nNjkkGb/", str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["text"], "Original Instagram caption")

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

    @patch.object(transfer, "_gallery_download")
    def test_instagram_music_note_only_for_metadata_with_photo(self, gallery):
        def returned_music(url, directory, size, limit):
            (directory / "photo.jpg").write_bytes(b"photo")
            return {"files": [directory / "photo.jpg"], "text": "",
                    "music_seen": True}
        gallery.side_effect = returned_music
        report = json.loads(transfer.download_share(
            "https://www.instagram.com/p/DbB2nNjkkGb/", str(self.root)
        ))
        self.assertEqual(report["status"], "ready")
        self.assertIs(report["music_omitted"], True)
        self.assertEqual([Path(f).suffix for f in report["files"]], [".jpg"])

    @patch.object(transfer, "_gallery_download")
    def test_instagram_does_not_claim_music_loss_without_evidence(self, gallery):
        def returned_photo(url, directory, size, limit):
            (directory / "photo.jpg").write_bytes(b"photo")
            return {"files": [directory / "photo.jpg"], "text": "",
                    "music_seen": False}
        gallery.side_effect = returned_photo
        report = json.loads(transfer.download_share(
            "https://www.instagram.com/p/DbB2nNjkkGb/", str(self.root)
        ))
        self.assertIs(report["music_omitted"], False)

    @patch.object(transfer, "_gallery_download")
    def test_instagram_does_not_label_video_as_omitted_music(self, gallery):
        def returned_video(url, directory, size, limit):
            (directory / "video.mp4").write_bytes(b"video")
            return {"files": [directory / "video.mp4"], "text": "",
                    "music_seen": True}
        gallery.side_effect = returned_video
        report = json.loads(transfer.download_share(
            "https://www.instagram.com/p/DbB2nNjkkGb/", str(self.root)
        ))
        self.assertIs(report["music_omitted"], False)

    @patch.object(transfer, "_gallery_download")
    def test_x_text_only_post_returns_full_text_without_cache_files(self, gallery):
        original = "Пример длинного поста. " * 220
        gallery.return_value = {"files": [], "text": original}
        report = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(report, {
            "status": "text_ready",
            "source": "https://x.com/i/status/604341487988576256",
            "text": original,
        })
        self.assertEqual(list(self.root.iterdir()), [])

    @patch.object(transfer, "_gallery_download")
    def test_x_media_post_retains_text_and_file_order(self, gallery):
        def fake_gallery(url, directory, size, limit):
            for name in ("1.jpg", "2.jpg"):
                (directory / name).write_bytes(b"media")
            return {"files": [directory / "2.jpg", directory / "1.jpg"],
                    "text": "Full original content"}
        gallery.side_effect = fake_gallery
        report = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["text"], "Full original content")
        self.assertEqual([Path(f).name for f in report["files"]], ["2.jpg", "1.jpg"])

    @patch.object(transfer, "_video_download", side_effect=RuntimeError("no fallback"))
    @patch.object(transfer, "_gallery_download")
    def test_oversize_x_text_is_rejected_without_truncation(self, gallery, video):
        gallery.return_value = {"files": [], "text": "x" * 20001}
        result = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(result, {"status": "text_limit", "platform": "x"})
        self.assertEqual(list(self.root.iterdir()), [])

    @patch.object(transfer, "_video_download")
    def test_youtube_chooses_video_engine(self, video):
        video.side_effect = lambda url, directory: (directory / "clip.mp4").write_bytes(b"video")
        report = json.loads(transfer.download_share(YT_URL, str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["engine"], "yt-dlp")
        self.assertEqual(report["total_bytes"], 5)

    @patch.object(transfer, "_video_download")
    @patch.object(transfer, "_gallery_download")
    def test_video_fallback_removes_partial_file(self, gallery, video):
        def fail_after_partial(url, directory, cap, count):
            (directory / "broken.part").write_bytes(b"partial")
            raise RuntimeError("fail https://host?token=SECRET")
        def successful_fallback(url, directory):
            self.assertEqual(list(directory.iterdir()), [])
            (directory / "clip.mp4").write_bytes(b"complete")
        gallery.side_effect = fail_after_partial
        video.side_effect = successful_fallback
        report = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["engine"], "yt-dlp")
        self.assertNotIn("SECRET", json.dumps(report))

    @patch.object(transfer, "_video_download", side_effect=RuntimeError("login token=SECRET"))
    @patch.object(transfer, "_gallery_download", side_effect=RuntimeError("login token=SECRET"))
    def test_failed_extraction_is_redacted_and_clean(self, gallery, video):
        result = json.loads(transfer.download_share(X_URL, str(self.root)))
        self.assertEqual(result, {"status": "unavailable", "platform": "x"})
        self.assertEqual(list(self.root.iterdir()), [])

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

    def test_gallery_restricts_output_and_count(self):
        from gallery_dl import config, job
        with patch.object(job, "DownloadJob") as engine:
            engine.return_value.run.return_value = 0
            transfer._gallery_download(X_URL, self.root, 5 * 1024 * 1024, 4)
            self.assertEqual(engine.call_args.args, (X_URL,))
            self.assertIsNone(config.get(("extractor",), "base-directory"))
            self.assertIsNone(config.get(("extractor",), "file-range"))


if __name__ == "__main__":
    unittest.main()
