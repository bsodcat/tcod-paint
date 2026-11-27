"""Windows bitmap fonts (.FON / .FNT) -> pixel-exact glyph bitmaps.

A .FON file is a 16-bit "NE" executable whose resources (type 0x8008) are FNT fonts. Each FNT
holds every glyph as columns of bytes: for each 8-pixel-wide strip, one byte per row, bit 7 at
the left. That is how the IBM VGA / EGA / CGA ROM fonts (VileR's Oldschool PC Font Pack, in
fonts/oldschool) and Windows' own Fixedsys and Terminal fonts are stored.

    fonts = read_fon(path)        # [FntFont, ...] one per size inside the file
    f.glyphs                      # {unicode codepoint: bool array (h, w)}
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import tcod.tileset

RT_FONT = 0x8008


@dataclass
class FntFont:
    face: str
    width: int
    height: int
    charset: int
    glyphs: dict = field(default_factory=dict)      # codepoint -> bool (h, w)

    @property
    def label(self) -> str:
        return f"{self.face} {self.width}x{self.height}"


def _decode(code: int, charset: int) -> int | None:
    """Byte code in the font -> Unicode codepoint."""
    if charset == 255:                       # OEM: the PC's code page 437
        return tcod.tileset.CHARMAP_CP437[code]
    try:
        return ord(bytes([code]).decode("cp1252"))
    except UnicodeDecodeError:
        return None


def parse_fnt(data: bytes) -> FntFont | None:
    version = struct.unpack_from("<H", data, 0)[0]
    if version not in (0x200, 0x300):
        return None
    charset = data[85]
    pix_w, pix_h = struct.unpack_from("<HH", data, 86)
    max_w = struct.unpack_from("<H", data, 93)[0]
    first, last = data[95], data[96]
    face_off = struct.unpack_from("<I", data, 105)[0]
    face = data[face_off:data.index(b"\0", face_off)].decode("latin-1") if 0 < face_off < len(data) else "Bitmap"
    table, entry = (118, 4) if version == 0x200 else (148, 6)
    width = pix_w or max_w                   # proportional fonts get centred in the widest cell
    font = FntFont(face.strip() or "Bitmap", width, pix_h, charset)
    for i, code in enumerate(range(first, last + 1)):
        p = table + i * entry
        w = struct.unpack_from("<H", data, p)[0]
        off = struct.unpack_from("<H" if version == 0x200 else "<I", data, p + 2)[0]
        cp = _decode(code, charset)
        if cp is None or w == 0:
            continue
        g = np.zeros((pix_h, width), bool)
        x0 = (width - w) // 2
        for strip in range((w + 7) // 8):
            col = np.frombuffer(data, np.uint8, pix_h, off + strip * pix_h)
            bits = np.unpackbits(col[:, None], axis=1)          # (h, 8), bit 7 first = leftmost
            n = min(8, w - strip * 8)
            g[:, x0 + strip * 8:x0 + strip * 8 + n] = bits[:, :n].astype(bool)
        font.glyphs.setdefault(cp, g)
    return font


def read_fon(path: Path) -> list[FntFont]:
    data = Path(path).read_bytes()
    if path.suffix.lower() == ".fnt":
        f = parse_fnt(data)
        return [f] if f else []
    if data[:2] != b"MZ":
        return []
    ne = struct.unpack_from("<I", data, 0x3C)[0]
    if data[ne:ne + 2] != b"NE":
        return []
    rt = ne + struct.unpack_from("<H", data, ne + 0x24)[0]
    shift = struct.unpack_from("<H", data, rt)[0]
    p = rt + 2
    fonts = []
    while True:
        type_id, count = struct.unpack_from("<HH", data, p)
        if type_id == 0:
            break
        p += 8
        for _ in range(count):
            off, length = struct.unpack_from("<HH", data, p)
            p += 12
            if type_id == RT_FONT:
                f = parse_fnt(data[off << shift:(off << shift) + (length << shift)])
                if f:
                    fonts.append(f)
    return fonts


def dot_matrix(src: FntFont, sx: int, sy: int, pad: int, dot: np.ndarray, name: str) -> FntFont:
    """Re-draw a bitmap font as printer dots: every pixel becomes `dot` (an alpha stamp) in an
    sx * sy block, plus `pad` blank rows split above and below for line spacing."""
    w, h = src.width * sx, src.height * sy + pad
    out = FntFont(name, w, h, src.charset)
    dh, dw = dot.shape
    for cp, g in src.glyphs.items():
        a = np.zeros((h, w), np.uint8)
        ys, xs = np.nonzero(g)
        for y, x in zip(ys, xs):
            y0, x0 = pad // 2 + y * sy, x * sx
            np.maximum(a[y0:y0 + dh, x0:x0 + dw], dot[: h - y0, : w - x0], out=a[y0:y0 + dh, x0:x0 + dw])
        out.glyphs[cp] = a
    return out
