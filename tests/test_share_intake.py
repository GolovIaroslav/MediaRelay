"""Offline and deterministic security/UX checks for URLs shared by Android apps."""

import unittest

from probes.share_intake import ShareLink, parse_share_text, preferred_engines


class ShareIntakeTests(unittest.TestCase):
    def test_instagram_reel_in_chat_text(self):
        item = parse_share_text("Look! https://www.instagram.com/reel/DB9abc_1234/?igsh=abcdef.")
        self.assertEqual(item, ShareLink("instagram", "reel", "https://www.instagram.com/reel/DB9abc_1234/"))

    def test_instagram_reels_plural(self):
        self.assertEqual(parse_share_text("https://instagram.com/reels/DB9abc_1234/").kind, "reel")

    def test_instagram_post(self):
        item = parse_share_text("https://www.instagram.com/p/DbB2nNjkkGb/?igsh=track")
        self.assertEqual(item.url, "https://www.instagram.com/p/DbB2nNjkkGb/")

    def test_instagram_story(self):
        item = parse_share_text("https://instagram.com/stories/account.abc/123456789012345678/?utm=1")
        self.assertEqual(item.kind, "story")

    def test_x_status_and_extra_photo_path(self):
        item = parse_share_text("https://mobile.twitter.com/person/status/604341487988576256/photo/1?s=20")
        self.assertEqual(item.url, "https://x.com/i/status/604341487988576256")

    def test_x_i_status(self):
        self.assertEqual(parse_share_text("https://x.com/i/status/604341487988576256").platform, "x")

    def test_youtube_short(self):
        item = parse_share_text("https://m.youtube.com/shorts/jNQXAC9IVRw?feature=share")
        self.assertEqual(item, ShareLink("youtube", "short", "https://www.youtube.com/shorts/jNQXAC9IVRw"))

    def test_youtube_youtu_be(self):
        item = parse_share_text("https://youtu.be/jNQXAC9IVRw?si=tracking")
        self.assertEqual(item.url, "https://www.youtube.com/watch?v=jNQXAC9IVRw")

    def test_youtube_watch_query(self):
        item = parse_share_text("https://www.youtube.com/watch?list=ignore&v=jNQXAC9IVRw&t=30")
        self.assertEqual(item.url, "https://www.youtube.com/watch?v=jNQXAC9IVRw")

    def test_unsupported_first_link_uses_next_supported(self):
        item = parse_share_text("https://example.org/other\nhttps://x.com/user/status/604341487988576256")
        self.assertEqual(item.platform, "x")

    def test_reject_http(self):
        with self.assertRaises(ValueError):
            parse_share_text("http://x.com/i/status/604341487988576256")

    def test_reject_lookalike_host(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://www.youtube.com.evil.example/watch?v=jNQXAC9IVRw")

    def test_reject_evil_subdomain(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://evil.instagram.com/p/DbB2nNjkkGb/")

    def test_reject_host_userinfo_confusion(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://x.com@evil.com/i/status/604341487988576256")

    def test_reject_custom_port(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://x.com:8080/i/status/604341487988576256")

    def test_reject_playlist_page(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://youtube.com/playlist?list=PL12345")

    def test_reject_invalid_video_id(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://youtu.be/123")

    def test_reject_unrecognized_tweet_path(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://x.com/anotheruser")

    def test_reject_raw_text(self):
        with self.assertRaises(ValueError):
            parse_share_text("This is just a text post with no link")

    def test_reject_huge_share_payload(self):
        with self.assertRaises(ValueError):
            parse_share_text("x" * 17000)

    def test_reject_malformed_url(self):
        with self.assertRaises(ValueError):
            parse_share_text("https://x.com:not_a_port/i/status/604341487988576256")

    def test_engine_order(self):
        self.assertEqual(preferred_engines(parse_share_text("https://www.youtube.com/shorts/jNQXAC9IVRw")), ("yt-dlp",))
        self.assertEqual(preferred_engines(parse_share_text("https://www.instagram.com/p/DbB2nNjkkGb/")), ("yt-dlp",))
        self.assertEqual(preferred_engines(parse_share_text("https://www.instagram.com/reel/DbB2nNjkkGb/")), ("yt-dlp",))
        self.assertEqual(preferred_engines(parse_share_text("https://x.com/u/status/604341487988576256")), ("x-syndication", "x-fxtwitter", "yt-dlp"))


if __name__ == "__main__":
    unittest.main()
