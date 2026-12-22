import io
import os
import threading
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from struct import pack

import mmh3
import py7zr

from dspkg_pick import GamePicker
from dspkg_pick.pfs import Entry, decode, parse_index


def index():
    body = (pack("<III4xqqq", 1, 1, 1, 40, 72, 120)
            + pack("<I4xqQQ", 4, 104, 1, 0)
            + pack("<QQQQIII4x", 1, 2, 2, 0, 3, zlib.crc32(b"abc"), 3)
            + pack("<I4xqQ", 6, 28, 2) + b"foo\0a.pkg\0")
    return pack("<4sII4x", b"ISFP", 0x02000000, mmh3.hash(body, signed=False)) + body


class TestPick(unittest.TestCase):
    def test_codecs(self):
        compressed = zlib.compress(b"abc")[2:-4]
        for codec, raw in enumerate([b"abc", compressed,
                                     pack("<III", 0, 1, 65535 + len(compressed)) + compressed,
                                     bytes(8) + b"\xcc\x06abc"]):
            entry = Entry("", 0, codec, len(raw), zlib.crc32(b"abc"), 3)
            self.assertEqual(decode(raw, entry), b"abc")
        with self.assertRaises(ValueError):
            list(parse_index(index() + b"!"))

    def test_http(self):
        buf = io.BytesIO()
        with py7zr.SevenZipFile(buf, "w", filters=[{"id": py7zr.FILTER_LZMA2}]) as archive:
            archive.writestr(index(), "bin/12/idx/test.idx")
            archive.writestr(b"loose", "bin/12/res/bar")
            archive.writestr(b"xxabc" + os.urandom(3000000), "res_packages/a.pkg")
        data = buf.getvalue()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                a, b = map(int, self.headers["Range"][6:].split("-"))
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
                self.end_headers()
                self.wfile.write(data[a:b + 1])

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                picker = GamePicker([("client", f"http://127.0.0.1:{server.server_port}")])
                self.assertEqual(picker.extract_files(["Foo", "bar"]), {"Foo": b"abc", "bar": b"loose"})
                self.assertEqual(picker.extract_glob("f*"), {"foo": b"abc"})
                self.assertLess(picker.total_stats["bytes_downloaded"], len(data))
            finally:
                server.shutdown()
