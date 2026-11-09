"""Offline BotFather pairing contract tests; no Telegram network access."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"))
import mediarelay_pairing as pairing

TOKEN = "123456789:" + "A" * 32


class PairingTests(unittest.TestCase):
    def test_start_checks_bot_and_webhook_without_sending_messages(self):
        with patch.object(pairing, "get_bot_identity", return_value={"username": "TestBot123"}) as identity, \
                patch.object(pairing, "_json_call", return_value={"url": ""}) as query, \
                patch.object(pairing.secrets, "token_urlsafe", return_value="N" * 32), \
                patch.object(pairing.time, "time", return_value=1000):
            payload = json.loads(pairing.begin_pairing(TOKEN))
        self.assertEqual(payload, {"status": "await_start", "username": "TestBot123",
                                   "nonce": "N" * 32, "created_at": 1000})
        identity.assert_called_once_with(TOKEN)
        query.assert_called_once_with(TOKEN, "getWebhookInfo", {})
        self.assertNotIn(TOKEN, json.dumps(payload))

    def test_webhook_rejected_without_deleting_it(self):
        with patch.object(pairing, "get_bot_identity", return_value={"username": "TestBot123"}), \
                patch.object(pairing, "_json_call", return_value={"url": "https://elsewhere.test/hook"}) as query:
            self.assertEqual(json.loads(pairing.begin_pairing(TOKEN)), {"status": "webhook_conflict"})
        self.assertEqual(query.call_count, 1)

    def test_finish_requires_private_sender_and_correct_recent_nonce(self):
        nonce = "N" * 32
        update = {"message": {"chat": {"type": "private", "id": 456},
                              "from": {"id": 456}, "text": "/start " + nonce, "date": 1010}}
        with patch.object(pairing.time, "time", return_value=1020), \
                patch.object(pairing, "_json_call", return_value={"url": ""}) as query, \
                patch.object(pairing, "get_recent_updates", return_value=[update]):
            self.assertEqual(json.loads(pairing.finish_pairing(TOKEN, nonce, 1000)),
                             {"status": "verified", "chat_id": 456})
            self.assertEqual(query.call_args.args, (TOKEN, "getWebhookInfo", {}))
        update["message"]["chat"]["type"] = "group"
        with patch.object(pairing.time, "time", return_value=1020), \
                patch.object(pairing, "_json_call", return_value={"url": ""}), \
                patch.object(pairing, "get_recent_updates", return_value=[update]):
            self.assertEqual(json.loads(pairing.finish_pairing(TOKEN, nonce, 1000)),
                             {"status": "not_found"})

    def test_expiration_does_not_call_telegram(self):
        with patch.object(pairing.time, "time", return_value=2000), \
                patch.object(pairing, "_json_call") as query:
            self.assertEqual(json.loads(pairing.finish_pairing(TOKEN, "N" * 32, 1)),
                             {"status": "expired"})
        query.assert_not_called()

    def test_response_never_exposes_token_on_network_failure(self):
        with patch.object(pairing, "get_bot_identity", side_effect=pairing.TelegramFailure("network_failed")):
            payload = pairing.begin_pairing(TOKEN)
        self.assertEqual(json.loads(payload), {"status": "network_failed"})
        self.assertNotIn(TOKEN, payload)


if __name__ == "__main__":
    unittest.main()
