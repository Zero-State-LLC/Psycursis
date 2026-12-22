"""Zero-dependency pure-Python PNG encoder/decoder for System-0 visual grounding."""

from __future__ import annotations

import base64
import struct
import zlib
from pathlib import Path

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_rgb_png(rgb_bytes: bytes, width: int, height: int) -> bytes:
    """Encode raw 8-bit RGB bytes into a valid PNG byte stream."""
    w, h = int(width), int(height)
    if len(rgb_bytes) != w * h * 3:
        raise ValueError(f"Expected {w * h * 3} RGB bytes, got {len(rgb_bytes)}")
    raw = bytearray()
    row_stride = w * 3
    for y in range(h):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgb_bytes[y * row_stride : (y + 1) * row_stride])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return _PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def encode_rgba_png(rgba_bytes: bytes, width: int, height: int) -> bytes:
    """Encode raw 8-bit RGBA bytes into a valid transparent PNG (color type 6)."""
    w, h = int(width), int(height)
    if len(rgba_bytes) != w * h * 4:
        raise ValueError(f"Expected {w * h * 4} RGBA bytes, got {len(rgba_bytes)}")
    raw = bytearray()
    row_stride = w * 4
    for y in range(h):
        raw.append(0)
        raw.extend(rgba_bytes[y * row_stride : (y + 1) * row_stride])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return _PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def decode_png_to_rgb(png_bytes: bytes) -> tuple[bytes, int, int]:
    """Decode an 8-bit RGB (color_type=2) or RGBA (color_type=6) PNG into raw RGB bytes."""
    if not png_bytes.startswith(_PNG_SIG):
        raise ValueError("Invalid PNG signature")
    pos = 8
    width = height = bit_depth = color_type = 0
    idat_parts: list[bytes] = []
    while pos + 8 <= len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        cdata = png_bytes[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", cdata)
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"Unsupported PNG format: bit_depth={bit_depth}, color_type={color_type}")
    bpp = 3 if color_type == 2 else 4
    row_len = width * bpp
    raw = zlib.decompress(b"".join(idat_parts))
    out_rows = bytearray(height * row_len)
    prev = bytearray(row_len)
    offset = 0
    for y in range(height):
        flt = raw[offset]
        offset += 1
        scan = bytearray(raw[offset : offset + row_len])
        offset += row_len
        if flt == 1:  # Sub
            for i in range(bpp, row_len):
                scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
        elif flt == 2:  # Up
            for i in range(row_len):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif flt == 3:  # Average
            for i in range(row_len):
                left = scan[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif flt == 4:  # Paeth
            for i in range(row_len):
                left = scan[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + _paeth(left, up, up_left)) & 0xFF
        out_rows[y * row_len : (y + 1) * row_len] = scan
        prev = scan
    if color_type == 2:
        return bytes(out_rows), width, height
    # Strip alpha channel RGBA -> RGB
    rgb = bytearray(width * height * 3)
    rgb[0::3] = out_rows[0::4]
    rgb[1::3] = out_rows[1::4]
    rgb[2::3] = out_rows[2::4]
    return bytes(rgb), width, height


def load_image_rgb(
    path: str | None = None,
    b64_png: str | None = None,
    raw_rgb: bytes | None = None,
    width: int | None = None,
    height: int | None = None,
) -> tuple[bytes, int, int]:
    """Load RGB bytes from raw bytes, base64 PNG, or a PNG file path."""
    if raw_rgb is not None and width is not None and height is not None:
        return bytes(raw_rgb), int(width), int(height)
    if b64_png:
        payload = b64_png.split(",", 1)[1] if b64_png.startswith("data:") else b64_png
        return decode_png_to_rgb(base64.b64decode(payload))
    if path:
        return decode_png_to_rgb(Path(path).read_bytes())
    raise ValueError("Provide raw_rgb+(width,height), b64_png, or path")
