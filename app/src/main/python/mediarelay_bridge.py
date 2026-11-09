"""Offline runtime check: importing the packaged media extractors only."""

import json
import sys
from importlib.metadata import version


def capabilities():
    import mediarelay_instagram
    import mediarelay_x_syndication
    from share_intake import parse_share_text
    from yt_dlp.extractor.youtube import YoutubeIE

    checks = (
        ("instagram", "https://www.instagram.com/p/DbB2nNjkkGb/"),
        ("x", "https://x.com/i/status/604341487988576256"),
        ("youtube", "https://www.youtube.com/watch?v=jNQXAC9IVRw"),
    )
    recognized = {
        name: (
            bool(YoutubeIE.suitable(url))
            if name == "youtube"
            else parse_share_text(url).platform == name
        )
        for name, url in checks
    }
    return json.dumps(
        {
            "status": "imports_ok" if all(recognized.values()) else "extractor_missing",
            "python_version": sys.version.split()[0],
            "yt_dlp_version": version("yt-dlp"),
            "extractor_backends": {
                "instagram": "instagram-rest",
                "x": "x-syndication",
                "youtube": "yt-dlp",
            },
            "recognized": recognized,
        },
        sort_keys=True,
    )


def classify_share(shared_text):
    """Classify only explicitly allowed public post links. Does not make requests."""
    from share_intake import parse_share_text

    try:
        item = parse_share_text(shared_text)
    except ValueError:
        return json.dumps({"supported": False})
    return json.dumps({
        "supported": True,
        "platform": item.platform,
        "kind": item.kind,
        "url": item.url,
    })



def probe_yt_dlp_quickjs(native_path):
    """Offline yt-dlp QuickJS/EJS compatibility check; never returns raw paths."""
    from mediarelay_download import _native_quickjs

    approved = _native_quickjs(native_path)
    if not approved:
        return json.dumps({"status": "missing_native_runtime"})

    try:
        from yt_dlp import YoutubeDL

        with YoutubeDL({
            "quiet": True,
            "no_warnings": True,
            "js_runtimes": {"quickjs": {"path": approved}},
        }) as ydl:
            info = ydl._js_runtimes["quickjs"].info
        if info is None:
            return json.dumps({"status": "runtime_unavailable"})
        if not info.supported:
            return json.dumps({"status": "runtime_unsupported"})
        ejs = version("yt-dlp-ejs")
        return json.dumps({
            "status": "supported",
            "quickjs_version": info.version,
            "ejs_version": ejs,
        })
    except Exception:
        # Do not reveal raw extractor stderr, credentials, Android paths or URLs.
        return json.dumps({"status": "runtime_unavailable"})



def probe_ejs_script_execution(native_path):
    """Offline verification of the EJS resource + temporary-script process path."""
    from mediarelay_download import _native_quickjs

    executable = _native_quickjs(native_path)
    if not executable:
        return json.dumps({"status": "missing_native_runtime"})

    try:
        from yt_dlp_ejs.yt import solver
        library, core = solver.lib(), solver.core()
        if not 3000 < len(library) < 400000 or not 1000 < len(core) < 100000:
            return json.dumps({"status": "scripts_unavailable"})
    except Exception:
        return json.dumps({"status": "scripts_unavailable"})

    # QuickJS's EJS provider executes script files rather than reading stdin.
    # Probe this exact filesystem/subprocess boundary, without media or network.
    import os
    import subprocess
    import tempfile

    script = (
        library + "\nObject.assign(globalThis, lib);\n" + core
        + "\nconsole.log('MEDIARELAY_EJS_OFFLINE_OK');\n"
    )
    filename = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".js", delete=False, encoding="utf-8"
        ) as output:
            filename = output.name
            output.write(script)
        process = subprocess.run(
            [executable, "--script", filename],
            capture_output=True, text=True, timeout=12,
            check=False,
        )
        if (
            process.returncode == 0 and not process.stderr
            and process.stdout.strip() == "MEDIARELAY_EJS_OFFLINE_OK"
        ):
            return json.dumps({"status": "scripts_executed"})
        return json.dumps({"status": "script_execution_failed"})
    except subprocess.TimeoutExpired:
        return json.dumps({"status": "script_timeout"})
    except OSError:
        return json.dumps({"status": "script_io_failed"})
    finally:
        if filename is not None:
            try:
                os.unlink(filename)
            except OSError:
                pass



def probe_mock_telegram_upload(cache_root):
    """Instrument-only transport probe: fake HTTPS, fake token, no real sockets."""
    import socket
    import tempfile
    from pathlib import Path
    from unittest.mock import patch

    import mediarelay_telegram as bot
    import mediarelay_transfer as transfer

    token = "123456789:" + "A" * 32  # Not a real credential.
    chat_id = 12345678
    sample = b"MEDIARELAY_FAKE_VIDEO_PAYLOAD"
    sent = []
    mode = "success"

    class FakeResponse:
        def __init__(self, status, result):
            self.status = status
            self.result = result

        def read(self, max_bytes):
            return json.dumps({"ok": True, "result": self.result}).encode()[:max_bytes]

    class FakeConnection:
        def __init__(self, host, timeout):
            if host != "api.telegram.org":
                raise AssertionError("Unexpected host")
            self.mode = mode
            self.method = ""
            self.path = ""
            self.headers = {}
            self.chunks = []
            self.closed = False
            sent.append(self)

        def request(self, method, path, body, headers):
            self.method, self.path = method, path
            self.headers = dict(headers)
            self.chunks = [bytes(body)]

        def putrequest(self, method, path):
            self.method, self.path = method, path

        def putheader(self, name, value):
            self.headers[name] = value

        def endheaders(self):
            pass

        def send(self, data):
            self.chunks.append(bytes(data))

        def getresponse(self):
            result = (
                [{"message_id": 42}, {"message_id": 43}]
                if self.path.endswith("/sendMediaGroup")
                else {"message_id": 42}
            )
            return FakeResponse(200 if self.mode == "success" else 503, result)

        def close(self):
            self.closed = True

    try:
        with tempfile.TemporaryDirectory(prefix="relay-mock-", dir=cache_root) as directory:
            media = Path(directory) / "sample.mp4"
            media.write_bytes(sample)
            photos = [Path(directory) / f"photo{i}.jpg" for i in range(2)]
            for photo in photos:
                photo.write_bytes(b"MEDIARELAY_FAKE_PHOTO")
            paths = json.dumps([str(photo) for photo in photos])
            with patch("socket.create_connection", side_effect=AssertionError("offline")) as socket_guard, \
                    patch.object(bot.http.client, "HTTPSConnection", FakeConnection):
                good = json.loads(transfer.send_verified_file(
                    token, chat_id, str(media), ""
                ))
                mode = "server_error"
                uncertain = json.loads(transfer.send_verified_file(
                    token, chat_id, str(media), ""
                ))
                mode = "success"
                album_good = json.loads(transfer.send_verified_album(
                    token, chat_id, paths, ""
                ))
                mode = "server_error"
                album_uncertain = json.loads(transfer.send_verified_album(
                    token, chat_id, paths, ""
                ))
                mode = "success"
                text_good = json.loads(transfer.send_verified_text(
                    token, chat_id, "Original text posted after all media"
                ))
                animation_good = json.loads(transfer.send_verified_file(
                    token, chat_id, str(media), "", True
                ))
                socket_guard.assert_not_called()

            if (good != {"status": "sent"}
                    or uncertain != {"status": "delivery_uncertain"}
                    or album_good != {"status": "sent"}
                    or album_uncertain != {"status": "delivery_uncertain"}
                    or text_good != {"status": "sent"}
                    or animation_good != {"status": "sent"}):
                return json.dumps({"status": "mock_failed"})
            if len(sent) != 6 or not all(conn.closed for conn in sent):
                return json.dumps({"status": "mock_failed"})
            for index, conn in enumerate(sent):
                body = b"".join(conn.chunks)
                if (conn.method != "POST"
                        or str(chat_id).encode() not in body
                        or int(conn.headers.get("Content-Length", 0)) != len(body)
                        or b"https://example.invalid/media" in body):
                    return json.dumps({"status": "mock_failed"})
                if index < 4 and (b'name="chat_id"' not in body
                        or b"Original text posted after all media" in body
                        or b"source" in body):
                    return json.dumps({"status": "mock_failed"})
                if index < 2 and (
                    not conn.path.endswith("/sendVideo") or sample not in body
                ):
                    return json.dumps({"status": "mock_failed"})
                if 2 <= index < 4 and (
                    not conn.path.endswith("/sendMediaGroup")
                    or b"MEDIARELAY_FAKE_PHOTO" not in body
                    or b"attach://file0" not in body
                    or b"attach://file1" not in body
                    or b'"caption"' in body
                ):
                    return json.dumps({"status": "mock_failed"})
                if index == 4 and (
                    not conn.path.endswith("/sendMessage")
                    or json.loads(body).get("text") != "Original text posted after all media"
                ):
                    return json.dumps({"status": "mock_failed"})
                if index == 5 and (
                    not conn.path.endswith("/sendAnimation")
                    or b'name="animation"' not in body
                    or sample not in body
                    or b'name="caption"\r\n\r\nOriginal' in body
                ):
                    return json.dumps({"status": "mock_failed"})
        return json.dumps({"status": "mock_upload_pass", "album": "PASS",
                           "media_no_caption": "PASS", "text_after_media": "PASS",
                           "gif_as_animation": "PASS"})
    except Exception:
        # This test never returns tokens, paths, HTTP bodies or exception messages.
        return json.dumps({"status": "mock_failed"})
