"""Seekable range source and partial 7z folder extraction."""
from collections import defaultdict
from io import RawIOBase
from urllib.request import Request, urlopen

import py7zr


class Remote(RawIOBase):
    def __init__(self, url, size, chunk_size):
        if not url.startswith(("https://", "http://")) or chunk_size < 1:
            raise ValueError("Expected HTTP(S) URL and positive chunk size")
        self.url, self.size, self.chunk_size = url, size, chunk_size
        self.pos = self.start = self.requests = self.downloaded = 0
        self.cache = b""
        if not size:
            self._fetch(0, 1)

    def _fetch(self, start, end):
        span = f"bytes={start}-{end - 1}"
        with urlopen(Request(self.url, headers={"Range": span}), timeout=60) as response:
            expected = f"bytes {start}-{end - 1}/"
            header = response.headers.get("Content-Range", "")
            if response.status != 206 or not header.startswith(expected):
                raise OSError("Server did not honor HTTP Range")
            total = int(header[len(expected):])
            if self.size and total != self.size:
                raise OSError("Archive size changed")
            self.size = total
            data = response.read(end - start)
            if len(data) != end - start:
                raise EOFError("Incomplete HTTP range")
        self.cache, self.start = data, start
        self.requests += 1
        self.downloaded += len(data)

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = (0, self.pos, self.size)[whence] + offset
        if pos < 0:
            raise ValueError("Negative offset")
        self.pos = pos
        return pos

    def read(self, size=-1):
        end = self.size if size < 0 else min(self.size, self.pos + size)
        out = bytearray()
        while self.pos < end:
            if not self.start <= self.pos < self.start + len(self.cache):
                self._fetch(self.pos, min(self.size, self.pos + self.chunk_size))
            chunk = self.cache[self.pos - self.start:end - self.start]
            out.extend(chunk)
            self.pos += len(chunk)
        return bytes(out)


class Archive:
    def __init__(self, remote):
        self.remote = remote
        self.files = {}
        with py7zr.SevenZipFile(remote) as archive:
            streams = archive.header.main_streams
            if not streams:
                return
            pack = streams.packinfo
            for i, folder in enumerate(streams.unpackinfo.folders):
                offset = 0
                start = archive.afterheader + pack.packpos + pack.packpositions[i]
                for item in folder.files:
                    path = item.filename.replace("\\", "/").lstrip("/")
                    self.files[path] = (start, pack.packsizes[i], folder, offset, item.uncompressed)
                    offset += item.uncompressed

    def read(self, requests):
        groups = defaultdict(list)
        for key, path, off, length in requests:
            start, packed, folder, base, size = self.files[path]
            if off < 0 or off + length > size:
                raise ValueError(f"Invalid interval in {path}")
            groups[start].append((base + off, base + off + length, key, path))
        result = {}
        for start, spans in groups.items():
            _, packed, folder, _, _ = self.files[spans[0][3]]
            decoder = folder.get_decompressor(packed, reset=True)
            self.remote.seek(start)
            pos = 0
            buffers = {key: bytearray() for _, _, key, _ in spans}
            limit = max(end for _, end, _, _ in spans)
            spans.sort(reverse=True)
            active = []
            while pos < limit:
                before = self.remote.tell()
                block = decoder.decompress(self.remote, min(1048576, limit - pos))
                if not block and self.remote.tell() == before:
                    raise EOFError("Truncated 7z stream")
                stop = pos + len(block)
                while spans and spans[-1][0] < stop:
                    active.append(spans.pop())
                for left, right, key, _ in active:
                    buffers[key].extend(block[max(left - pos, 0):right - pos])
                active = [span for span in active if span[1] > stop]
                pos = stop
            result.update({key: bytes(buf) for key, buf in buffers.items()})
        return result
