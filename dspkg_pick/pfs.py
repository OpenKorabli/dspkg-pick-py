"""ISFP v2 resource tables and package codecs."""
import zlib
from dataclasses import dataclass
from struct import unpack_from

import mmh3
import ooz


@dataclass(frozen=True, slots=True)
class Entry:
    volume: str
    offset: int
    codec: int
    compressed: int
    crc: int
    size: int


def parse_index(data):
    magic, version, checksum, endian = unpack_from("<4sII2xH", data)
    if (magic, version, endian) != (b"ISFP", 0x02000000, 0):
        raise ValueError("Unsupported PFS index")
    if mmh3.hash(data[16:], signed=False) != checksum:
        raise ValueError("Invalid index checksum")
    counts = unpack_from("<III", data, 16)
    offsets = unpack_from("<qqq", data, 32)

    def rows(table, width):
        start = 16 + offsets[table]
        end = start + counts[table] * width
        if counts[table] and (start < 56 or end > len(data)):
            raise ValueError("Invalid index table")
        return range(start, end, width)

    def name(pos):
        length, delta = unpack_from("<I4xq", data, pos)
        start = pos + delta
        if start < 0 or start + length > len(data):
            raise ValueError("Invalid index string")
        return data[start:start + length].rstrip(b"\0").decode().replace("\\", "/")

    volumes = {unpack_from("<Q", data, p + 16)[0]: name(p) for p in rows(2, 24)}
    nodes = {}
    for p in rows(0, 32):
        key, parent = unpack_from("<QQ", data, p + 16)
        nodes[key] = name(p), parent
    for p in rows(1, 48):
        key, vol, off, info, length, crc, size = unpack_from("<QQQQIII", data, p)
        parts, seen = [], set()
        while key in nodes:
            if key in seen:
                raise ValueError("Cyclic resource path")
            seen.add(key)
            component, parent = nodes[key]
            if component:
                parts.append(component)
            if parent == key:
                break
            key = parent
        if not parts:
            raise ValueError("Missing resource path")
        yield "/".join(reversed(parts)), Entry(volumes[vol], off, info >> 32, length, crc, size)


def _blocks(raw):
    count, = unpack_from("<I", raw, 4)
    pos = 8 + count * 4
    for i in range(count):
        desc, = unpack_from("<I", raw, 8 + i * 4)
        end = pos + (desc & 65535) + 1
        flag = (desc >> 16) & 3
        if end > len(raw) or flag > 1:
            raise ValueError("Invalid BlockDeflate chunk")
        yield zlib.decompress(raw[pos:end], -15) if flag else raw[pos:end]
        pos = end


def _oodle(raw, size):
    length, = unpack_from("<Q", raw)
    header, payload = raw[8:8 + length], raw[8 + length:]
    count, step = unpack_from("<ii", header, 24) if length >= 48 else (0, 0)
    if count <= 0 or (count == 1 and length < 52):
        return ooz.decompress(payload, size)
    if count == 1:
        step = size
    if step <= 0 or not (count - 1) * step < size <= count * step or length < 48 + count * 4:
        raise ValueError("Invalid Oodle chunk table")
    out = bytearray()
    pos = 0
    for i in range(count):
        compressed, = unpack_from("<I", header, 48 + i * 4)
        if not compressed or pos + compressed > len(payload):
            raise ValueError("Invalid Oodle chunk length")
        out.extend(ooz.decompress(payload[pos:pos + compressed], min(step, size - len(out))))
        pos += compressed
    return bytes(out)


def decode(raw, entry, verify=True):
    if len(raw) != entry.compressed:
        raise ValueError("Truncated resource")
    if entry.codec == 0:
        result = raw
    elif entry.codec == 1:
        result = zlib.decompress(raw, -15)
    elif entry.codec == 2:
        result = b"".join(_blocks(raw))
    elif 3 <= entry.codec <= 7:
        result = _oodle(raw, entry.size)
    else:
        raise ValueError(f"Unknown codec {entry.codec}")
    if len(result) != entry.size or (verify and zlib.crc32(result) != entry.crc):
        raise ValueError("Resource size or CRC32 mismatch")
    return result
