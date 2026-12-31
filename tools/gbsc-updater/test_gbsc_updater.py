"""Backup e restauracao contra uma GBS simulada: py test_gbsc_updater.py"""
import email.parser
import email.policy
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import gbsc_updater as gu

FILES = {
    "preferencesv2.txt": b"20B00000011101111`0000\x00\x00\x80\x00E",
    "preset_ntsc.A": b"1,\r\n2,\r\n};\r\n",
    "slots.bin": bytes(range(256)) * 9,
}
FIRMWARE = b"\xe9" * (gu.MIN_FW + 5000)


class FakeGbs(BaseHTTPRequestHandler):
    def do_GET(self):
        gbs = self.server
        url = urllib.parse.urlparse(self.path)
        gbs.requests.append(self.path)
        if url.path == "/spiffs/dir":
            self.reply(json.dumps(list(gbs.files)).encode())
        elif url.path == "/spiffs/download":
            if gbs.low_memory_replies:
                gbs.low_memory_replies -= 1
                self.reply(b"false", gbs.low_memory_status)
            else:
                self.reply(gbs.files[urllib.parse.parse_qs(url.query)["file"][0]])
        elif url.path == "/firmware.bin":
            self.reply(FIRMWARE, body=FIRMWARE[: gbs.firmware_sent])
        else:
            self.reply(b"true")

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        head = ("Content-Type: %s\r\n\r\n" % self.headers["Content-Type"]).encode()
        part = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body).get_payload(0)
        self.server.files[part.get_filename()] = part.get_payload(decode=True)
        self.server.requests.append(self.path)
        self.reply(b"true")

    def reply(self, data, status=200, body=None):
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data if body is None else body)

    def log_message(self, *args):
        pass


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.gbs = ThreadingHTTPServer(("127.0.0.1", 0), FakeGbs)
        self.gbs.files = dict(FILES)
        self.gbs.requests = []
        self.gbs.low_memory_replies = 0
        self.gbs.low_memory_status = 200
        self.gbs.firmware_sent = len(FIRMWARE)
        threading.Thread(target=self.gbs.serve_forever, daemon=True).start()
        self.addCleanup(self.gbs.server_close)
        self.addCleanup(self.gbs.shutdown)
        self.ip = "127.0.0.1:%d" % self.gbs.server_address[1]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.data = os.path.join(self.folder, gu.BACKUP_DATA_FILE)
        sleep = mock.patch.object(gu.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def backup(self):
        gu.backup_device(self.ip, self.data, lambda m: None, lambda v: None)

    def test_restore_brings_back_every_file_then_restarts(self):
        self.backup()
        with open(os.path.join(self.folder, gu.BACKUP_INFO_FILE), "w") as f:
            json.dump({"has_firmware": False}, f)
        self.gbs.files = {"preferencesv2.txt": b"outra coisa"}
        self.gbs.requests.clear()
        gu.restore_backup(self.ip, self.folder, lambda m: None, lambda v: None)
        self.assertEqual(self.gbs.files, FILES)
        restart = self.gbs.requests.index("/uc?a")
        self.assertNotIn("/spiffs/upload", self.gbs.requests[restart:])

    def test_low_memory_reply_is_retried(self):
        for status in (200, 503):
            with self.subTest(status=status):
                self.gbs.low_memory_status = status
                self.gbs.low_memory_replies = 2
                self.backup()
                with open(self.data, "rb") as f:
                    self.assertTrue(f.read().endswith(b"".join(FILES.values())))

    def test_low_memory_reply_never_becomes_a_backup(self):
        self.gbs.low_memory_replies = 99
        with self.assertRaises(gu.UpdateError):
            self.backup()
        self.assertFalse(os.path.exists(self.data))

    def test_truncated_firmware_is_refused(self):
        dest = os.path.join(self.folder, "fw.bin")
        url = "http://%s/firmware.bin" % self.ip
        gu.download_github_asset(url, dest, lambda m: None, lambda v: None)
        self.gbs.firmware_sent = gu.MIN_FW + 1000
        with self.assertRaises(gu.UpdateError):
            gu.download_github_asset(url, dest, lambda m: None, lambda v: None)


if __name__ == "__main__":
    unittest.main()
