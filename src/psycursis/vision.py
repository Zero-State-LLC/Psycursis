"""Zero-dependency pure-Python PNG encoder/decoder for System-0 visual grounding."""

from __future__ import annotations

import base64
import struct
import zlib
from pathlib import Path

from .native_bridge import png_pack_scanlines, png_unfilter_to_rgb

_PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_PNG_WIDTH = 16384
MAX_PNG_HEIGHT = 16384
MAX_PNG_PIXELS = 67_108_864  # 64 megapixels
MAX_PNG_DECOMPRESSED_BYTES = MAX_PNG_PIXELS * 4 + MAX_PNG_HEIGHT  # ~256 MiB RGBA + filter bytes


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
    packed = png_pack_scanlines(rgb_bytes, w, h, 3)
    if packed is None:
        raw = bytearray()
        row_stride = w * 3
        for y in range(h):
            raw.append(0)  # filter type 0 (None)
            raw.extend(rgb_bytes[y * row_stride : (y + 1) * row_stride])
        packed = bytes(raw)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(packed, level=6)
    return _PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def encode_rgba_png(rgba_bytes: bytes, width: int, height: int) -> bytes:
    """Encode raw 8-bit RGBA bytes into a valid transparent PNG (color type 6)."""
    w, h = int(width), int(height)
    if len(rgba_bytes) != w * h * 4:
        raise ValueError(f"Expected {w * h * 4} RGBA bytes, got {len(rgba_bytes)}")
    packed = png_pack_scanlines(rgba_bytes, w, h, 4)
    if packed is None:
        raw = bytearray()
        row_stride = w * 4
        for y in range(h):
            raw.append(0)
            raw.extend(rgba_bytes[y * row_stride : (y + 1) * row_stride])
        packed = bytes(raw)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(packed, level=6)
    return _PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def decode_png_to_rgb(
    png_bytes: bytes,
    *,
    max_width: int = MAX_PNG_WIDTH,
    max_height: int = MAX_PNG_HEIGHT,
    max_pixels: int = MAX_PNG_PIXELS,
    max_decompressed_bytes: int = MAX_PNG_DECOMPRESSED_BYTES,
) -> tuple[bytes, int, int]:
    """Decode an 8-bit RGB (color_type=2) or RGBA (color_type=6) PNG into raw RGB bytes."""
    if not png_bytes.startswith(_PNG_SIG):
        raise ValueError("Invalid PNG signature")
    pos = 8
    seen_ihdr = False
    width = height = bit_depth = color_type = 0
    idat_parts: list[bytes] = []
    while pos + 8 <= len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        data_end = pos + 8 + length
        if data_end + 4 > len(png_bytes):
            raise ValueError(f"Truncated PNG chunk {ctype!r}")
        cdata = png_bytes[pos + 8 : data_end]
        stored_crc = struct.unpack(">I", png_bytes[data_end : data_end + 4])[0]
        actual_crc = zlib.crc32(ctype + cdata) & 0xFFFFFFFF
        if stored_crc != actual_crc:
            raise ValueError(
                f"CRC mismatch in PNG chunk {ctype!r}: stored=0x{stored_crc:08x}, actual=0x{actual_crc:08x}"
            )
        pos = data_end + 4
        if ctype == b"IHDR":
            if seen_ihdr:
                raise ValueError("Duplicate IHDR chunk")
            if pos != 8 + 12 + 13:
                raise ValueError("IHDR must be the first PNG chunk")
            if len(cdata) != 13:
                raise ValueError(f"Invalid IHDR chunk length: {len(cdata)}")
            width, height, bit_depth, color_type, compression, filter_method, interlace = (
                struct.unpack(">IIBBBBB", cdata)
            )
            if width <= 0 or height <= 0:
                raise ValueError(f"Invalid PNG dimensions: {width}x{height}")
            if width > max_width or height > max_height:
                raise ValueError(
                    f"PNG dimensions {width}x{height} exceed maximum allowed {max_width}x{max_height}"
                )
            if width * height > max_pixels:
                raise ValueError(f"PNG pixel count {width * height} exceeds maximum allowed {max_pixels}")
            if bit_depth != 8 or color_type not in (2, 6):
                raise ValueError(f"Unsupported PNG format: bit_depth={bit_depth}, color_type={color_type}")
            if compression != 0 or filter_method != 0:
                raise ValueError(
                    f"Unsupported PNG compression/filter method: compression={compression}, filter={filter_method}"
                )
            if interlace != 0:
                raise ValueError(f"Unsupported interlaced PNG (interlace={interlace})")
            seen_ihdr = True
        elif ctype == b"IDAT":
            if not seen_ihdr:
                raise ValueError("IDAT encountered before IHDR")
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            break
    if not seen_ihdr:
        raise ValueError("Missing IHDR chunk")
    if not idat_parts:
        raise ValueError("Missing IDAT chunk")

    bpp = 3 if color_type == 2 else 4
    row_len = width * bpp
    expected_raw = height * (1 + row_len)
    if expected_raw > max_decompressed_bytes:
        raise ValueError(
            f"PNG raw image size {expected_raw} exceeds maximum allowed {max_decompressed_bytes} bytes"
        )
    max_decomp = min(max_decompressed_bytes, expected_raw)

    decompressor = zlib.decompressobj()
    raw_parts: list[bytes] = []
    total_out = 0
    try:
        for part in idat_parts:
            remaining = max_decomp - total_out + 1
            chunk = decompressor.decompress(part, remaining)
            total_out += len(chunk)
            if total_out > max_decomp or decompressor.unconsumed_tail:
                raise ValueError(
                    f"PNG decompressed data exceeds maximum allowed size ({max_decomp} bytes)"
                )
            raw_parts.append(chunk)
        tail = decompressor.flush()
    except zlib.error as exc:
        raise ValueError(f"Corrupt PNG zlib stream: {exc}") from exc
    total_out += len(tail)
    if total_out > max_decomp:
        raise ValueError(
            f"PNG decompressed data exceeds maximum allowed size ({max_decomp} bytes)"
        )
    raw_parts.append(tail)
    raw = b"".join(raw_parts)
    if len(raw) < expected_raw:
        raise ValueError(
            f"Truncated PNG image data: expected {expected_raw} bytes, got {len(raw)}"
        )

    native_rgb = png_unfilter_to_rgb(raw, width, height, bpp)
    if native_rgb is not None:
        return native_rgb, width, height

    out_rows = bytearray(height * row_len)
    prev = bytearray(row_len)
    offset = 0
    for y in range(height):
        flt = raw[offset]
        offset += 1
        scan = bytearray(raw[offset : offset + row_len])
        offset += row_len
        if flt == 0:  # None
            pass
        elif flt == 1:  # Sub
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
        else:
            raise ValueError(f"Unsupported PNG filter type: {flt}")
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
