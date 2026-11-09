"""Translation command security and polling contracts, without real network."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "src" / "main" / "python"))

import mediarelay_commands as commands
import mediarelay_telegram as telegram

TOKEN = "123456789:" + "A" * 32
CHAT = 12345678
BOT = "MyPrivateMediaRelayBot"
ENABLED = 1000


def update(number, command="/translate", chat_id=CHAT, from_id=CHAT,
           chat_type="private", date=1001):
    return {
        "update_id": number,
        "message": {
            "text": command,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": from_id},
            "date": date,
        },
    }


class TranslateCommandTests(unittest.TestCase):
    def test_only_exact_fresh_command_in_paired_private_chat(self):
        cases = [
            update(13),
            update(14, "/translate@" + BOT),
            update(15, "/TRANSLATE@" + BOT.lower()),
            update(16, "/translate please"),
            update(17, "/translate@UnknownBot"),
            update(18, from_id=CHAT + 1),
            update(19, chat_id=CHAT + 1),
            update(20, chat_type="group"),
            update(21, date=999),
            update(22, "/start abc"),
            update(23, "/t"),
            update(24, "/t@" + BOT),
            update(25, "/T"),
            update(26, "/t extra"),
            update(27, "/t@WrongBot"),
            update(28, "/t", from_id=CHAT + 1),
        ]
        items = commands.classify_updates(cases, CHAT, BOT, ENABLED)
        self.assertEqual([item["id"] for item in items], list(range(13, 29)))
        self.assertEqual([item["id"] for item in items if item["translate"]],
                         [13, 14, 15, 23, 24, 25])
        self.assertTrue(all(set(item) == {"id", "translate"} for item in items))

    def test_malformed_updates_never_trigger_command(self):
        samples = [None, {}, {"update_id": True, "message": {}},
                   {"update_id": -1, "message": {}}, update(3),
                   {"update_id": 4, "message": {"text": "/translate"}},
                   update(5, date=False)]
        items = commands.classify_updates(samples, CHAT, BOT, ENABLED)
        self.assertEqual([x["id"] for x in items], [3, 4, 5])
        self.assertEqual(sum(item["translate"] for item in items), 1)

    def test_returns_ordered_identifiers_and_no_chat_data(self):
        items = commands.classify_updates(
            [update(8, "PRIVATE OTHER MESSAGE"), update(7),
             update(7), update(9, "/translate")],
            CHAT, BOT, ENABLED)
        self.assertEqual(items, [
            {"id": 7, "translate": True},
            {"id": 8, "translate": False},
            {"id": 9, "translate": True},
        ])
        self.assertNotIn("PRIVATE OTHER MESSAGE", json.dumps(items))

    def test_poll_calls_only_getupdates_with_offset_and_no_webhook_change(self):
        with patch.object(commands, "_json_call", return_value=[update(99)]) as call:
            data = json.loads(commands.poll_commands(TOKEN, 90, CHAT, BOT, ENABLED))
        self.assertEqual(data["updates"], [{"id": 99, "translate": True}])
        call.assert_called_once_with(TOKEN, "getUpdates", {
            "offset": 90, "limit": 25, "timeout": 0,
            "allowed_updates": ["message"],
        })

    def test_invalid_offset_rejected_without_http(self):
        for offset in (-1, True, "12", 2**63):
            with self.subTest(offset=offset):
                with patch.object(commands, "_json_call") as call:
                    with self.assertRaises(telegram.TelegramFailure):
                        commands.poll_commands(TOKEN, offset, CHAT, BOT, ENABLED)
                    call.assert_not_called()

    def test_bounded_long_poll_after_share(self):
        with patch.object(commands, "_json_call", return_value=[]) as call:
            self.assertEqual(json.loads(commands.poll_commands(
                TOKEN, 10, CHAT, BOT, ENABLED, 5))["updates"], [])
            self.assertEqual(call.call_args.args[2]["timeout"], 5)
        for seconds in (-1, 7, "5", True):
            with patch.object(commands, "_json_call") as call:
                with self.assertRaises(telegram.TelegramFailure):
                    commands.poll_commands(TOKEN, 10, CHAT, BOT, ENABLED, seconds)
                call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
