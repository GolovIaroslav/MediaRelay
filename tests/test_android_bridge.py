"""Host bridge contract; runtime validation on Android is still required."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import json
import sys
import unittest

BRIDGE_DIR = Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
sys.path.insert(0, str(BRIDGE_DIR))
sys.path.insert(0, str(BRIDGE_DIR.parents[3] / "probes"))

import mediarelay_bridge


class AndroidBridgeTests(unittest.TestCase):
    def test_android_build_never_bundles_gallery_dl(self):
        gradle = (Path(__file__).resolve().parents[1] /
                  "app/build.gradle.kts").read_text()
        self.assertNotIn('install("gallery-dl', gradle)
        self.assertIn('install("requests==2.34.2")', gradle)

    def test_extractors_load_offline(self):
        report = json.loads(mediarelay_bridge.capabilities())
        self.assertEqual(report["status"], "imports_ok")
        self.assertEqual(report["yt_dlp_version"], "2026.10.26")
        self.assertEqual(report["extractor_backends"], {
            "instagram": "instagram-rest", "x": "x-syndication", "youtube": "yt-dlp",
        })
        self.assertEqual(report["recognized"], {
            "instagram": True, "x": True, "youtube": True
        })


    def test_share_validation_canonicalizes(self):
        report = json.loads(mediarelay_bridge.classify_share(
            "Check https://www.instagram.com/reel/DB9abc_1234/?igsh=tracker"
        ))
        self.assertEqual(report, {
            "supported": True, "platform": "instagram", "kind": "reel",
            "url": "https://www.instagram.com/reel/DB9abc_1234/"
        })

    def test_share_validation_rejects_spoofing(self):
        for bad in (
            "https://x.com.evil.example/user/status/604341487988576256",
            "http://www.youtube.com/watch?v=jNQXAC9IVRw",
            "https://www.instagram.com/random/"
        ):
            with self.subTest(link=bad):
                self.assertEqual(json.loads(mediarelay_bridge.classify_share(bad)), {
                    "supported": False
                })

    def test_offline_quickjs_probe_reports_only_safe_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "libqjs.so"
            binary.write_bytes(b"dummy")
            binary.chmod(0o700)
            with patch("yt_dlp.YoutubeDL") as ydl:
                ydl.return_value.__enter__.return_value._js_runtimes = {
                    "quickjs": SimpleNamespace(
                        info=SimpleNamespace(supported=True, version="2026-06-04")
                    )
                }
                report = json.loads(mediarelay_bridge.probe_yt_dlp_quickjs(str(binary)))
            self.assertEqual(report["status"], "supported")
            self.assertEqual(report["quickjs_version"], "2026-06-04")
            self.assertEqual(report["ejs_version"], "0.8.0")
            self.assertNotIn(str(binary), json.dumps(report))
            self.assertEqual(
                ydl.call_args.args[0]["js_runtimes"],
                {"quickjs": {"path": str(binary)}}
            )

    def test_offline_quickjs_probe_denies_non_executable_or_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "libqjs.so"
            binary.write_bytes(b"dummy")
            binary.chmod(0o600)
            with patch("yt_dlp.YoutubeDL") as ydl:
                report = json.loads(mediarelay_bridge.probe_yt_dlp_quickjs(str(binary)))
            self.assertEqual(report, {"status": "missing_native_runtime"})
            ydl.assert_not_called()

    def test_offline_quickjs_probe_redacts_runtime_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "libqjs.so"
            binary.write_bytes(b"dummy")
            binary.chmod(0o700)
            with patch("yt_dlp.YoutubeDL", side_effect=OSError("private_key=SECRET")):
                payload = mediarelay_bridge.probe_yt_dlp_quickjs(str(binary))
            self.assertEqual(json.loads(payload), {"status": "runtime_unavailable"})
            self.assertNotIn("SECRET", payload)
            self.assertNotIn(str(binary), payload)

    def test_ejs_probe_executes_installed_scripts_from_tempfile(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "libqjs.so"
            binary.write_bytes(b"temporary test stub")
            binary.chmod(0o700)
            seen = []

            def fake_process(argv, **kwargs):
                self.assertEqual(argv[:2], [str(binary), "--script"])
                script = Path(argv[2])
                seen.append(script)
                source = script.read_text()
                self.assertIn("Object.assign(globalThis, lib)", source)
                self.assertGreater(len(source), 140000)
                self.assertEqual(kwargs["timeout"], 12)
                return SimpleNamespace(
                    returncode=0, stdout="MEDIARELAY_EJS_OFFLINE_OK\n",
                    stderr=""
                )

            with patch("subprocess.run", side_effect=fake_process) as run:
                report = json.loads(mediarelay_bridge.probe_ejs_script_execution(str(binary)))
            self.assertEqual(report, {"status": "scripts_executed"})
            self.assertEqual(run.call_count, 1)
            self.assertEqual(len(seen), 1)
            self.assertFalse(seen[0].exists(), "EJS test script leaked to temp storage")

    def test_ejs_probe_redacts_failure_and_cleans_file(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "libqjs.so"
            binary.write_bytes(b"stub")
            binary.chmod(0o700)
            files = []

            def failed_process(argv, **kwargs):
                files.append(Path(argv[2]))
                return SimpleNamespace(
                    returncode=1, stderr="private?token=SECRET",
                    stdout=""
                )

            with patch("subprocess.run", side_effect=failed_process):
                report = mediarelay_bridge.probe_ejs_script_execution(str(binary))
            self.assertEqual(json.loads(report), {"status": "script_execution_failed"})
            self.assertNotIn("SECRET", report)
            self.assertEqual(len(files), 1)
            self.assertFalse(files[0].exists())

    def test_mock_telegram_upload_uses_only_fake_network_and_cleans_files(self):
        with tempfile.TemporaryDirectory() as directory:
            report = mediarelay_bridge.probe_mock_telegram_upload(directory)
            self.assertEqual(json.loads(report), {
                "status": "mock_upload_pass", "album": "PASS",
                "media_no_caption": "PASS", "text_after_media": "PASS",
                "gif_as_animation": "PASS"
            })
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertNotIn("123456789:", report)

    def test_youtube_android_acceptance_cannot_pass_if_download_fails(self):
        source = (
            Path(__file__).resolve().parents[1] /
            "app/src/androidTest/java/dev/mediarelay/HeadlessBridgeInstrumentation.kt"
        ).read_text()
        branch = source.split("if (downloadYouTube) {", 1)[1].split("if (downloadX) {", 1)[0]
        self.assertIn('check(status == "ready")', branch)
        self.assertIn('result.putString("youtube_status", status)', branch)

    def test_report_contains_no_paths_or_credentials(self):
        result = json.loads(mediarelay_bridge.capabilities())
        self.assertEqual(set(result), {
            "status", "python_version", "yt_dlp_version",
            "extractor_backends", "recognized"
        })


if __name__ == "__main__":
    unittest.main()
