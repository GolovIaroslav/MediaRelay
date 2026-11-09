"""Manifest contract for the share receiver and private background uploader."""

from pathlib import Path
from xml.etree import ElementTree
import unittest

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "app" / "src" / "main" / "AndroidManifest.xml"
ANDROID = "{http://schemas.android.com/apk/res/android}"


class AndroidManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = ElementTree.parse(MANIFEST).getroot()
        cls.application = cls.root.find("application")
        cls.activity = cls.application.find("activity")

    def test_exported_activity(self):
        self.assertEqual(self.activity.get(ANDROID + "name"), ".MainActivity")
        self.assertEqual(self.activity.get(ANDROID + "exported"), "true")

    def test_share_action_with_text_plain(self):
        filters = self.activity.findall("intent-filter")
        self.assertTrue(any(
            any(a.get(ANDROID + "name") == "android.intent.action.SEND" for a in f.findall("action"))
            and any(d.get(ANDROID + "mimeType") == "text/plain" for d in f.findall("data"))
            and any(c.get(ANDROID + "name") == "android.intent.category.DEFAULT" for c in f.findall("category"))
            for f in filters
        ))

    def test_has_launcher_activity(self):
        filters = self.activity.findall("intent-filter")
        self.assertTrue(any(
            any(a.get(ANDROID + "name") == "android.intent.action.MAIN" for a in f.findall("action"))
            and any(c.get(ANDROID + "name") == "android.intent.category.LAUNCHER" for c in f.findall("category"))
            for f in filters
        ))

    def test_only_network_and_foreground_sync_permissions(self):
        permissions = [p.get(ANDROID + "name") for p in self.root.findall("uses-permission")]
        self.assertEqual(set(permissions), {
            "android.permission.INTERNET",
            "android.permission.FOREGROUND_SERVICE",
            "android.permission.FOREGROUND_SERVICE_DATA_SYNC",
        })
        self.assertNotIn("android.permission.RECORD_AUDIO", permissions)

    def test_transfer_service_private_and_data_sync_only(self):
        service = next((node for node in self.application.findall("service")
                        if node.get(ANDROID + "name") == ".TransferService"), None)
        self.assertIsNotNone(service)
        self.assertEqual(service.get(ANDROID + "name"), ".TransferService")
        self.assertEqual(service.get(ANDROID + "exported"), "false")
        self.assertEqual(service.get(ANDROID + "foregroundServiceType"), "dataSync")

    def test_translate_job_requires_privileged_job_scheduler_permission(self):
        jobs = [node for node in self.application.findall("service")
                if node.get(ANDROID + "name") == ".TranslateCommandJob"]
        self.assertEqual(jobs, [])

    def test_fileprovider_not_exported_and_narrow_directory(self):
        providers = self.application.findall("provider")
        self.assertEqual(len(providers), 1)
        provider = providers[0]
        self.assertEqual(provider.get(ANDROID + "name"),
                         "androidx.core.content.FileProvider")
        self.assertEqual(provider.get(ANDROID + "authorities"),
                         "${applicationId}.fileprovider")
        self.assertEqual(provider.get(ANDROID + "exported"), "false")
        self.assertEqual(provider.get(ANDROID + "grantUriPermissions"), "true")
        metadata = provider.find("meta-data")
        self.assertEqual(metadata.get(ANDROID + "name"),
                         "android.support.FILE_PROVIDER_PATHS")
        self.assertEqual(metadata.get(ANDROID + "resource"),
                         "@xml/manual_share_paths")
        root = ElementTree.parse(ROOT / "app/src/main/res/xml/manual_share_paths.xml").getroot()
        self.assertEqual(root.tag, "paths")
        self.assertEqual(len(root), 1)
        self.assertEqual(root[0].tag, "files-path")
        self.assertEqual(root[0].get("path"), "manual-share/")

    def test_app_label_security_defaults(self):
        self.assertEqual(self.application.get(ANDROID + "label"), "@string/app_name")
        self.assertEqual(self.application.get(ANDROID + "allowBackup"), "false")
        self.assertEqual(self.application.get(ANDROID + "usesCleartextTraffic"), "false")

    def test_custom_adaptive_launcher_icon_has_legacy_fallback(self):
        self.assertEqual(self.application.get(ANDROID + "icon"), "@mipmap/ic_launcher")
        self.assertEqual(self.application.get(ANDROID + "roundIcon"), "@mipmap/ic_launcher_round")
        base = ROOT / "app/src/main/res"
        for name in ("ic_launcher", "ic_launcher_round"):
            normal = ElementTree.parse(base / f"mipmap-anydpi/{name}.xml").getroot()
            adaptive = ElementTree.parse(base / f"mipmap-anydpi-v26/{name}.xml").getroot()
            self.assertEqual(normal.tag, "layer-list")
            self.assertEqual(adaptive.tag, "adaptive-icon")
            self.assertEqual([node.tag for node in adaptive],
                             ["background", "foreground", "monochrome"])
        foreground = ElementTree.parse(
            base / "drawable/ic_launcher_foreground.xml").getroot()
        self.assertTrue(foreground.findall("path"))

    def test_instagram_login_is_explicit_and_not_exported(self):
        activities = self.application.findall("activity")
        login = next((a for a in activities if a.get(ANDROID + "name") ==
                      ".InstagramLoginActivity"), None)
        self.assertIsNotNone(login)
        self.assertEqual(login.get(ANDROID + "exported"), "false")
        self.assertEqual(login.findall("intent-filter"), [])


if __name__ == "__main__":
    unittest.main()
