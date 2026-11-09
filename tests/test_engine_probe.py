"""No-network phase-0 engine integration and command policy checks."""

import subprocess
import unittest
from unittest.mock import patch

from probes.engine_probe import _error_text, live_metadata, offline_results
from probes.share_intake import parse_share_text


class EngineProbeTests(unittest.TestCase):
    def test_registered_extractors(self):
        data = offline_results()
        self.assertEqual([x["platform"] for x in data], ["instagram", "x", "youtube"])
        self.assertTrue(all(x["registered"] for x in data))
        self.assertEqual(data[-1]["extractor"], "YoutubeIE")

    @patch("probes.engine_probe._run")
    def test_youtube_uses_no_download_and_ignores_config(self, runner):
        runner.return_value = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout='{"id":"jNQXAC9IVRw","formats":[{},{}]}', stderr="")
        link = parse_share_text("https://youtube.com/watch?v=jNQXAC9IVRw&tracking=secret")
        result = live_metadata(link)
        command = runner.call_args.args[0]
        self.assertIn("--skip-download", command)
        self.assertIn("--ignore-config", command)
        self.assertIn("--no-playlist", command)
        self.assertEqual(command[-1], "https://www.youtube.com/watch?v=jNQXAC9IVRw")
        self.assertEqual(result["format_count"], 2)
        self.assertEqual(result["downloaded_bytes"], 0)

    @patch("probes.engine_probe._run")
    def test_gallery_get_urls_not_download(self, runner):
        runner.return_value = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout="https://cdn.example/img1.jpg\nhttps://cdn.example/img2.jpg\n", stderr="")
        link = parse_share_text("https://x.com/user/status/604341487988576256")
        result = live_metadata(link)
        command = runner.call_args.args[0]
        self.assertIn("--get-urls", command)
        self.assertIn("--config-ignore", command)
        self.assertIn("extractor.twitter.text-tweets=true", command)
        self.assertEqual(result["media_count"], 2)
        self.assertEqual(result["downloaded_bytes"], 0)

    @patch("probes.engine_probe._run")
    def test_login_error_does_not_log_source_url(self, runner):
        runner.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="",
            stderr="[instagram] Redirect to https://www.instagram.com/login/?token=SECRET\n")
        result = live_metadata(parse_share_text("https://instagram.com/p/DbB2nNjkkGb/"))
        self.assertEqual(result["status"], "blocked_or_failed")
        self.assertNotIn("SECRET", result["reason"])
        self.assertNotIn("instagram.com", result["reason"])

    @patch("probes.engine_probe._run", return_value=None)
    def test_timeout_bounded(self, runner):
        result = live_metadata(parse_share_text("https://youtu.be/jNQXAC9IVRw"))
        self.assertEqual(result["status"], "timeout")

    def test_redact_urls(self):
        self.assertEqual(_error_text("Login error https://x.com/a?token=SECRET"), "Login error <url>")


if __name__ == "__main__":
    unittest.main()
