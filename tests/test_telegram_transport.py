"""No-network Bot API tests with a fake HTTPS connection."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "src" / "main" / "python"))
import mediarelay_telegram as bot

TOKEN = "123456789:" + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"
CHAT = 12345678
NONCE = "12345678901234567890123456789012"


class Response:
    def __init__(self, result, status=200):
        self.status = status
        self.payload = json.dumps({"ok": True, "result": result}).encode()

    def read(self, length):
        return self.payload[:length]


class Connection:
    def __init__(self, host, timeout):
        self.host = host
        self.timeout = timeout
        self.method = None
        self.path = None
        self.headers = {}
        self.chunks = []
        self.result = {"message_id": 42}
        self.status = 200
        self.fail_on_send = False
        self.closed = False

    def request(self, method, path, body, headers):
        self.method = method
        self.path = path
        self.chunks.append(body)
        self.headers = headers

    def putrequest(self, method, path):
        self.method = method
        self.path = path

    def putheader(self, name, value):
        self.headers[name] = value

    def endheaders(self):
        pass

    def send(self, data):
        if self.fail_on_send:
            raise OSError("secret?token=SHOULD-NOT-LEAK")
        self.chunks.append(data)

    def getresponse(self):
        return Response(self.result, self.status)

    def close(self):
        self.closed = True


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.connections = []
        def factory(host, timeout):
            conn = Connection(host, timeout)
            self.connections.append(conn)
            return conn
        self.mock = patch.object(bot.http.client, "HTTPSConnection", side_effect=factory)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def test_get_identity_verified(self):
        with patch.object(Connection, "getresponse", lambda self: Response({
            "is_bot": True, "username": "MediaRelay_test_bot"
        })):
            self.assertEqual(bot.get_bot_identity(TOKEN), {
                "username": "MediaRelay_test_bot"
            })
        self.assertEqual(self.connections[0].host, "api.telegram.org")
        self.assertEqual(self.connections[0].method, "POST")
        self.assertTrue(self.connections[0].path.endswith("/getMe"))

    def test_invalid_token_rejected_before_network(self):
        with self.assertRaisesRegex(bot.TelegramFailure, "invalid_token"):
            bot.get_bot_identity("bad token")
        self.assertEqual(self.connections, [])

    def test_pairing_requires_private_recent_start_nonce(self):
        good = {"message": {"chat": {"type": "private", "id": CHAT},
            "from": {"id": CHAT}, "text": "/start " + NONCE, "date": 150}}
        self.assertEqual(bot.find_pairing_chat([good], NONCE, 100), CHAT)
        self.assertIsNone(bot.find_pairing_chat([good], NONCE, 160))
        self.assertIsNone(bot.find_pairing_chat([good], NONCE[::-1], 100))
        group = {"message": good["message"] | {"chat": {"type": "group", "id": CHAT}}}
        self.assertIsNone(bot.find_pairing_chat([group], NONCE, 100))
        impostor = {"message": good["message"] | {"from": {"id": CHAT + 1}}}
        self.assertIsNone(bot.find_pairing_chat([impostor], NONCE, 100))

    def test_get_updates_does_not_clear_webhook(self):
        self.assertEqual(bot.get_recent_updates(TOKEN), {"message_id": 42})
        self.assertTrue(self.connections[0].path.endswith("/getUpdates"))
        self.assertIn('"limit":100', self.connections[0].chunks[0].decode())

    def test_owner_can_register_single_menu_command_in_private_chat(self):
        calls = []
        def mocked_call(token, method, fields):
            self.assertEqual(token, TOKEN)
            calls.append((method, fields))
            if method == "getMyCommands":
                return [{"command": "t"}, {"command": "translate"}]
            if method == "getChatMenuButton":
                return {"type": "commands"}
            return True
        with patch.object(bot, "_json_call", side_effect=mocked_call):
            result = json.loads(bot.setup_private_translate_menu(TOKEN, CHAT))
        self.assertEqual(result, {"status": "configured", "verified": True})
        self.assertEqual([name for name, _ in calls], [
            "setMyCommands", "setMyCommands", "setChatMenuButton",
            "getMyCommands", "getMyCommands", "getChatMenuButton",
        ])
        scopes = [{"type": "default"}, {"type": "chat", "chat_id": CHAT}]
        self.assertEqual([calls[0][1]["scope"], calls[1][1]["scope"]], scopes)
        self.assertEqual([c["command"] for c in calls[0][1]["commands"]],
                         ["t", "translate"])
        self.assertEqual(calls[2][1], {
            "chat_id": CHAT, "menu_button": {"type": "commands"}})
        self.assertEqual([calls[3][1]["scope"], calls[4][1]["scope"]], scopes)
        self.assertEqual(calls[5][1], {"chat_id": CHAT})
        self.assertFalse(any(name == "sendMessage" for name, _ in calls))

    def test_menu_rejects_unverified_inputs_without_network(self):
        for token, chat_id in (("bad", CHAT), (TOKEN, -1),
                               (TOKEN, 0), (TOKEN, "12345678")):
            with self.subTest(chat_id=chat_id):
                with self.assertRaises(bot.TelegramFailure):
                    bot.setup_private_translate_menu(token, chat_id)
        self.assertEqual(self.connections, [])

    def test_second_menu_step_failure_is_reported_and_does_not_send_chat(self):
        methods = []
        def mocked_call(token, method, fields):
            methods.append(method)
            return method != "setChatMenuButton"
        with patch.object(bot, "_json_call", side_effect=mocked_call):
            with self.assertRaisesRegex(bot.TelegramFailure, "menu_rejected"):
                bot.setup_private_translate_menu(TOKEN, CHAT)
        self.assertEqual(methods,
                         ["setMyCommands", "setMyCommands", "setChatMenuButton"])
        self.assertNotIn("sendMessage", methods)

    def test_menu_acknowledgment_is_not_enough_without_readback(self):
        def mocked_call(token, method, fields):
            if method == "getMyCommands":
                return [{"command": "translate"}]
            if method == "getChatMenuButton":
                return {"type": "commands"}
            return True
        with patch.object(bot, "_json_call", side_effect=mocked_call):
            with self.assertRaisesRegex(bot.TelegramFailure, "menu_unverified"):
                bot.setup_private_translate_menu(TOKEN, CHAT)

    def test_send_text_exact_json(self):
        result = bot.send_text(TOKEN, CHAT, "hello")
        self.assertEqual(result, {"status": "sent", "message_id": 42})
        req = self.connections[0]
        self.assertTrue(req.path.endswith("/sendMessage"))
        self.assertEqual(json.loads(req.chunks[0]), {"chat_id": CHAT, "text": "hello"})
        self.assertEqual(int(req.headers["Content-Length"]), len(req.chunks[0]))

    def test_long_unicode_text_is_sent_fully_in_order(self):
        original = ("🙂 é Тест " * 700) + "END"
        reply = bot.send_long_text(TOKEN, CHAT, original)
        self.assertEqual(reply, {"status": "sent", "count": 4})
        texts = [json.loads(conn.chunks[0])["text"] for conn in self.connections]
        self.assertEqual("".join(texts), original)
        self.assertTrue(all(len(part) <= 2000 for part in texts))
        self.assertTrue(all(conn.path.endswith("/sendMessage") for conn in self.connections))
        self.assertTrue(all(conn.closed for conn in self.connections))

    def test_long_text_rejects_oversize_and_blank_before_http(self):
        for text in ("", "   ", "x" * 20481):
            with self.subTest(length=len(text)):
                with self.assertRaisesRegex(bot.TelegramFailure, "invalid_text"):
                    bot.send_long_text(TOKEN, CHAT, text)
        self.assertFalse(self.connections)

    def test_second_text_part_failure_has_no_retry(self):
        def result(conn):
            return Response({"message_id": 42},
                            status=400 if len(self.connections) == 2 else 200)
        with patch.object(Connection, "getresponse", result):
            with self.assertRaisesRegex(bot.TelegramFailure, "partial_send"):
                bot.send_long_text(TOKEN, CHAT, "a" * 4500)
        self.assertEqual(len(self.connections), 2)
        self.assertTrue(all(conn.closed for conn in self.connections))

    def test_uncertain_second_text_part_has_no_retry(self):
        def result(conn):
            return Response({"message_id": 42},
                            status=503 if len(self.connections) == 2 else 200)
        with patch.object(Connection, "getresponse", result):
            with self.assertRaisesRegex(bot.TelegramFailure, "delivery_uncertain"):
                bot.send_long_text(TOKEN, CHAT, "a" * 4500)
        self.assertEqual(len(self.connections), 2)

    def test_send_jpeg_streamed_multipart(self):
        path = Path(self.temp.name) / "photo.jpg"
        path.write_bytes(b"JPEG DATA" * 15000)
        result = bot.send_file(TOKEN, CHAT, str(path), "https://x.com/i/status/1")
        req = self.connections[0]
        self.assertEqual(result["status"], "sent")
        self.assertTrue(req.path.endswith("/sendPhoto"))
        self.assertTrue(req.headers["Content-Type"].startswith("multipart/form-data; boundary="))
        body = b"".join(req.chunks)
        self.assertEqual(int(req.headers["Content-Length"]), len(body))
        self.assertIn(b'name="photo"', body)
        self.assertIn(b'filename="photo.jpg"', body)
        self.assertIn(b"JPEG DATA", body)
        self.assertLessEqual(max(len(chunk) for chunk in req.chunks[1:-1]), 65536)
        self.assertTrue(req.closed)

    def test_mp4_and_gif_method_selection(self):
        for ext, method in ((".mp4", "sendVideo"), (".gif", "sendAnimation"),
                            (".webp", "sendDocument")):
            with self.subTest(ext=ext):
                self.connections.clear()
                path = Path(self.temp.name) / ("sample" + ext)
                path.write_bytes(b"media")
                bot.send_file(TOKEN, CHAT, str(path), "source")
                self.assertTrue(self.connections[0].path.endswith("/" + method))

    def test_animated_gif_mp4_sends_telegram_animation_without_conversion(self):
        file = Path(self.temp.name) / "x-loop.mp4"
        file.write_bytes(b"ORIGINAL_X_MP4")
        result = bot.send_file(TOKEN, CHAT, str(file), "", animated=True)
        self.assertEqual(result["status"], "sent")
        request = self.connections[0]
        self.assertTrue(request.path.endswith("/sendAnimation"))
        data = b"".join(request.chunks)
        self.assertIn(b'name="animation"', data)
        self.assertIn(b"ORIGINAL_X_MP4", data)
        self.assertNotIn(b'https://x.com', data)

    def test_animated_only_allowed_for_mp4(self):
        file = Path(self.temp.name) / "photo.jpg"
        file.write_bytes(b"photo")
        with self.assertRaisesRegex(bot.TelegramFailure, "invalid_animation"):
            bot.send_file(TOKEN, CHAT, str(file), "", animated=True)
        self.assertEqual(self.connections, [])

    def test_album_streams_three_files_with_order_and_one_caption(self):
        paths = []
        for name, data in (("first.jpg", b"FIRST_JPEG" * 8000),
                           ("second.png", b"SECOND_PNG"),
                           ("last.mp4", b"LAST_VIDEO")):
            path = Path(self.temp.name) / name
            path.write_bytes(data)
            paths.append(path)
        sent = [{"message_id": 40 + i} for i in range(3)]
        with patch.object(Connection, "getresponse", lambda conn: Response(sent)):
            response = bot.send_media_group(TOKEN, CHAT, [str(x) for x in paths], "source URL")
        self.assertEqual(response, {"status": "sent", "count": 3})
        req = self.connections[0]
        self.assertTrue(req.path.endswith("/sendMediaGroup"))
        self.assertEqual(req.method, "POST")
        self.assertTrue(req.closed)
        body = b"".join(req.chunks)
        self.assertEqual(int(req.headers["Content-Length"]), len(body))
        self.assertIn(b"FIRST_JPEG", body)
        self.assertIn(b"SECOND_PNG", body)
        self.assertIn(b"LAST_VIDEO", body)
        start = body.index(b'name="media"\r\n\r\n') + len(b'name="media"\r\n\r\n')
        end = body.index(b"\r\n--MediaRelay", start)
        media = json.loads(body[start:end])
        self.assertEqual(media, [
            {"type": "photo", "media": "attach://file0", "caption": "source URL"},
            {"type": "photo", "media": "attach://file1"},
            {"type": "video", "media": "attach://file2"},
        ])
        for i in range(3):
            self.assertIn(f'name="file{i}"'.encode(), body)
        self.assertLessEqual(max(len(chunk) for chunk in req.chunks), 65536)

    def test_album_rejects_invalid_count_and_file_types_before_network(self):
        photo = Path(self.temp.name) / "a.jpg"
        gif = Path(self.temp.name) / "b.gif"
        photo.write_bytes(b"photo")
        gif.write_bytes(b"gif")
        for files, expected in (
            ([str(photo)], "invalid_album"),
            ([str(photo)] * 11, "invalid_album"),
            ([str(photo), str(photo)], "invalid_album"),
            ([str(photo), str(gif)], "unsupported_album"),
        ):
            with self.subTest(files=len(files), expected=expected):
                with self.assertRaisesRegex(bot.TelegramFailure, expected):
                    bot.send_media_group(TOKEN, CHAT, files, "source")
        self.assertFalse(self.connections)

    def test_album_rejects_too_large_photo_and_symlink_before_network(self):
        photo = Path(self.temp.name) / "large.jpg"
        small = Path(self.temp.name) / "small.jpg"
        link = Path(self.temp.name) / "link.jpg"
        with photo.open("wb") as file:
            file.truncate(bot.PHOTO_MAX + 1)
        small.write_bytes(b"small")
        link.symlink_to(small)
        with self.assertRaisesRegex(bot.TelegramFailure, "size_limit"):
            bot.send_media_group(TOKEN, CHAT, [str(photo), str(small)], "")
        with self.assertRaisesRegex(bot.TelegramFailure, "invalid_file"):
            bot.send_media_group(TOKEN, CHAT, [str(link), str(small)], "")
        self.assertFalse(self.connections)

    def test_album_server_error_or_unknown_response_never_retries(self):
        paths = []
        for i in range(2):
            file = Path(self.temp.name) / f"{i}.jpg"
            file.write_bytes(b"JPEG")
            paths.append(str(file))
        with patch.object(Connection, "getresponse", lambda conn: Response({}, status=503)):
            with self.assertRaisesRegex(bot.TelegramFailure, "delivery_uncertain"):
                bot.send_media_group(TOKEN, CHAT, paths, "")
        self.assertEqual(len(self.connections), 1)
        self.assertTrue(self.connections[0].closed)
        self.connections.clear()
        with patch.object(Connection, "getresponse", lambda conn: Response({"message_id": 42})):
            with self.assertRaisesRegex(bot.TelegramFailure, "delivery_uncertain"):
                bot.send_media_group(TOKEN, CHAT, paths, "")
        self.assertEqual(len(self.connections), 1)

    def test_photo_over_10_megabytes_rejected_without_network(self):
        path = Path(self.temp.name) / "large.jpg"
        with path.open("wb") as out:
            out.truncate(bot.PHOTO_MAX + 1)
        with self.assertRaisesRegex(bot.TelegramFailure, "size_limit"):
            bot.send_file(TOKEN, CHAT, str(path), "source")
        self.assertFalse(self.connections)

    def test_exceptions_redacted_as_unknown_delivery(self):
        path = Path(self.temp.name) / "clip.mp4"
        path.write_bytes(b"media")
        with patch.object(Connection, "send", side_effect=OSError("token=SECRET")):
            with self.assertRaises(bot.TelegramFailure) as raised:
                bot.send_file(TOKEN, CHAT, str(path), "source")
        self.assertEqual(str(raised.exception), "delivery_uncertain")
        self.assertNotIn("SECRET", str(raised.exception))

    def test_server_rejects_without_retry(self):
        path = Path(self.temp.name) / "clip.mp4"
        path.write_bytes(b"media")
        with patch.object(Connection, "getresponse", lambda self: Response({}, status=429)):
            with self.assertRaisesRegex(bot.TelegramFailure, "telegram_rejected"):
                bot.send_file(TOKEN, CHAT, str(path), "source")
        self.assertEqual(len(self.connections), 1)

    def test_file_name_is_sanitized(self):
        path = Path(self.temp.name) / "photo space.jpg"
        path.write_bytes(b"media")
        bot.send_file(TOKEN, CHAT, str(path), "caption")
        self.assertIn(b'filename="photo_space.jpg"', b"".join(self.connections[0].chunks))


if __name__ == "__main__":
    unittest.main()
