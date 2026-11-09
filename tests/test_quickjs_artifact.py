"""Static checks for the pinned offline-bundled Android QuickJS executable."""

import hashlib
from pathlib import Path
import struct
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "app/src/main/jniLibs/arm64-v8a/libqjs.so"
SHA256 = "0bbae441e20be282b3108a372d96609fdb969efe6df6b3a1b48e0bd679ffe695"


class NativeRuntimeContract(unittest.TestCase):
    def test_pinned_small_arm64_pie(self):
        data = BINARY.read_bytes()
        self.assertLess(len(data), 2 * 1024 * 1024)
        self.assertEqual(hashlib.sha256(data).hexdigest(), SHA256)
        self.assertEqual(data[:6], b"\x7fELF\x02\x01")
        self.assertEqual(struct.unpack_from("<H", data, 16)[0], 3)  # ET_DYN
        self.assertEqual(struct.unpack_from("<H", data, 18)[0], 183)  # EM_AARCH64
        self.assertIn(b"/system/bin/linker64", data)

    def test_native_library_extracted_and_license_included(self):
        gradle = (ROOT / "app/build.gradle.kts").read_text()
        self.assertIn("useLegacyPackaging = true", gradle)
        self.assertTrue((ROOT / "third_party/licenses/QuickJS-LICENSE.txt").is_file())

    def test_rebuild_uses_verified_upstream_source_and_no_new_ndk(self):
        script = (ROOT / "scripts/build-android-quickjs.sh").read_text()
        self.assertIn("b376e839b322978313d929fd20663b11ba58b75df5a46c126dd19ea2fa70ad2a", script)
        self.assertIn("sha256sum -c", script)
        self.assertIn('version="2026-06-04"', script)
        self.assertNotIn("sdkmanager", script)


if __name__ == "__main__":
    unittest.main()
