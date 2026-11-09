"""Telegram upload facade tests: all outbound HTTP calls replaced by mocks."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"))
import mediarelay_transfer as transfer

TOKEN = "123456789:" + "A" * 32


class TransferTests(unittest.TestCase):
    def test_success_contains_no_credentials_or_recipient_id(self):
        with patch.object(transfer, "send_file", return_value={"status": "sent", "message_id": 77}) as send:
            payload = transfer.send_verified_file(TOKEN, 123, "/private/photo.jpg", "")
        self.assertEqual(json.loads(payload), {"status": "sent"})
        self.assertNotIn(TOKEN, payload)
        send.assert_called_once_with(TOKEN, 123, "/private/photo.jpg", "")

    def test_explicit_animated_mp4_is_forwarded_without_caption(self):
        with patch.object(transfer, "send_file", return_value={"status": "sent"}) as sender:
            report = transfer.send_verified_file(TOKEN, 123, "/private/x.mp4", "", True)
        self.assertEqual(json.loads(report), {"status": "sent"})
        sender.assert_called_once_with(TOKEN, 123, "/private/x.mp4", "", animated=True)

    def test_media_or_album_caption_is_rejected_before_network(self):
        with patch.object(transfer, "send_file") as single, \
                patch.object(transfer, "send_media_group") as album:
            first = json.loads(transfer.send_verified_file(
                TOKEN, 123, "/private/photo.jpg", "forbidden-caption"))
            second = json.loads(transfer.send_verified_album(
                TOKEN, 123, json.dumps(["/a.jpg", "/b.jpg"]), "forbidden-caption"))
        self.assertEqual(first, {"status": "invalid_caption"})
        self.assertEqual(second, {"status": "invalid_caption"})
        single.assert_not_called()
        album.assert_not_called()

    def test_rejected_request_exposes_stable_status_only(self):
        with patch.object(transfer, "send_file", side_effect=transfer.TelegramFailure("telegram_rejected")):
            payload = transfer.send_verified_file(TOKEN, 123, "/private/photo.jpg", "")
        self.assertEqual(json.loads(payload), {"status": "telegram_rejected"})
        self.assertNotIn(TOKEN, payload)

    def test_album_facade_passes_ordered_paths_and_redacts_recipient(self):
        paths = ["/private/first.jpg", "/private/second.mp4"]
        with patch.object(transfer, "send_media_group", return_value={
            "status": "sent", "count": 2
        }) as send:
            report = transfer.send_verified_album(TOKEN, 123, json.dumps(paths), "")
        self.assertEqual(json.loads(report), {"status": "sent"})
        send.assert_called_once_with(TOKEN, 123, paths, "")
        self.assertNotIn(TOKEN, report)
        self.assertNotIn("123", report)

    def test_album_facade_rejects_bad_paths_before_network(self):
        for data in ("not json", "{}", "[1, 2]", '["a"]', '["a","b","c","d","e","f","g","h","i","j","k"]'):
            with self.subTest(data=data):
                with patch.object(transfer, "send_media_group") as sender:
                    report = transfer.send_verified_album(TOKEN, 123, data, "")
                self.assertEqual(json.loads(report), {"status": "invalid_album"})
                sender.assert_not_called()

    def test_album_facade_uncertainty_is_redacted(self):
        paths = json.dumps(["/private/a.jpg", "/private/b.jpg"])
        with patch.object(transfer, "send_media_group", side_effect=OSError("token=" + TOKEN)):
            report = transfer.send_verified_album(TOKEN, 123, paths, "")
        self.assertEqual(json.loads(report), {"status": "delivery_uncertain"})
        self.assertNotIn(TOKEN, report)

    def test_text_facade_preserves_full_content(self):
        body = "🙂 Длинный X текст " * 150
        with patch.object(transfer, "send_long_text", return_value={
            "status": "sent", "count": 2
        }) as send:
            reply = transfer.send_verified_text(TOKEN, 123, body)
        self.assertEqual(json.loads(reply), {"status": "sent"})
        send.assert_called_once_with(TOKEN, 123, body)
        self.assertNotIn(TOKEN, reply)
        self.assertNotIn(body, reply)

    def test_text_facade_partial_and_unknown_are_redacted(self):
        for failure in (transfer.TelegramFailure("partial_send"), OSError("secret=" + TOKEN)):
            with self.subTest(failure=type(failure).__name__):
                with patch.object(transfer, "send_long_text", side_effect=failure):
                    reply = json.loads(transfer.send_verified_text(TOKEN, 123, "text"))
                self.assertEqual(reply["status"],
                                 "partial_send" if isinstance(failure, transfer.TelegramFailure)
                                 else "delivery_uncertain")

    def test_unknown_network_exception_does_not_leak_token(self):
        with patch.object(transfer, "send_file", side_effect=OSError("secret=" + TOKEN)):
            payload = transfer.send_verified_file(TOKEN, 123, "/private/photo.jpg", "")
        self.assertEqual(json.loads(payload), {"status": "delivery_uncertain"})
        self.assertNotIn(TOKEN, payload)


if __name__ == "__main__":
    unittest.main()
