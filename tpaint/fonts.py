"""Fonts as tcod tilesets.

Faces come from these places (see `faces()`):
    - Classic Console Neue (fonts/clacon2.ttf, MIT) - bundled, always available
    - BIOS / ROM fonts: IBM VGA 8x16 and 9x16, EGA, CGA, MDA, BIOS, Toshiba, ATI, Amstrad, Epson,
      Tandy - pixel-exact .FON bitmaps from VileR's Ultimate Oldschool PC Font Pack
      (fonts/oldschool, CC BY-SA 4.0, https://int10h.org/oldschool-pc-fonts/)
    - Dot Matrix: printer-style faces made here by redrawing a ROM font as round ink dots
      (FX-80 style and NLQ style - Epson's own printer ROM isn't included; see fonfile.dot_matrix)
    - Windows' own bitmap fonts, read from C:/Windows/Fonts: Fixedsys (8x15, 10x20) and
      Terminal (8x12 and the DOS-box sizes)
    - monospace TrueType fonts installed on Windows (Consolas, Lucida Console, Courier New, ...)
    - anything you drop into the `fonts/` folder next to the program:
        .ttf / .otf   TrueType fonts, any size        (Pillow, else tcod.tileset.load_truetype_font)
        .fon / .fnt   Windows bitmap fonts             (fonfile.read_fon)
        .bdf          bitmap fonts                     (tcod.tileset.load_bdf)
        .png          16x16 CP437 tile sheets, like roguelike / Dwarf Fortress fonts
                      (tcod.tileset.load_tilesheet)

Bitmap faces (.fon, dot matrix, .bdf, .png) come in their own pixel size and only scale up by
whole numbers (1x-4x, nearest neighbour), so their pixels never get smeared.

TrueType faces render at any cell height in SIZES (cell width = height / 2). Classic Console
goes through tcod's own TrueType loader (at 16 it renders at its native 16x32 and keeps every
other pixel - lossless for that pixel font). Other TrueType faces are rasterised with Pillow
(FreeType), scaled so the font's line height and character width fill the cell - tcod's loader
fits every glyph's bounding box instead, which makes most system fonts tiny.
Glyphs a face is missing are copied from Classic Console so the editor's UI symbols always
show. In TrueType faces block elements and box-drawing lines are drawn procedurally so they
always join; bitmap faces keep their own.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tcod
import tcod.tileset

from .fonfile import FntFont, dot_matrix, read_fon

DEFAULT_FACE = "Classic Console"
SIZES = [10, 12, 14, 16, 18, 20, 24, 28, 32, 40]   # cell heights for TrueType faces
DEFAULT_SIZE = 16
SCALES = [1, 2, 3, 4]                              # whole-number zoom for bitmap faces
LEGACY = {"8x16": 16, "12x24": 24, "16x32": 32}     # old settings values
UI_GLYPHS = "⇧⇄↔·•■□▪▫▲►▼◄←→↑↓◉○"        # symbols the editor's own UI draws beyond CP437

# installed Windows monospace fonts worth offering (file name -> face name)
SYSTEM_FONTS = {"consola.ttf": "Consolas", "lucon.ttf": "Lucida Console", "cour.ttf": "Courier New",
                "CascadiaMono.ttf": "Cascadia Mono", "CascadiaCode.ttf": "Cascadia Code",
                "DejaVuSansMono.ttf": "DejaVu Sans Mono", "LiberationMono-Regular.ttf": "Liberation Mono",
                "SourceCodePro-Regular.ttf": "Source Code Pro", "JetBrainsMono-Regular.ttf": "JetBrains Mono",
                "FiraCode-Regular.ttf": "Fira Code", "Inconsolata-Regular.ttf": "Inconsolata",
                "MiriamMonoCLM-Book.ttf": "Miriam Mono"}
# Windows bitmap fonts: file -> what to call it (the size comes from the file itself)
WINDOWS_BITMAP = {"vgafix.fon": "Fixedsys", "8514fix.fon": "Fixedsys", "vgaoem.fon": "Terminal",
                  "8514oem.fon": "Terminal", "dosapp.fon": "Terminal"}
# user-installed fonts are scanned too, but only ones that look like terminal / mono fonts
PIXEL_HINTS = ("437", "term", "pixel", "px", "vga", "dos", "bitmap", "fixed")   # draw these without smoothing
MONO_HINTS = ("mono", "term", "437", "console", "consol", "vga", "dos", "code", "pixel", "px", "fixed", "ibm")
BITMAP_KINDS = ("fon", "dots", "bdf", "png")


def resource(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base.joinpath(*parts)


FONT_PATH = resource("fonts", "clacon2.ttf")
OLDSCHOOL_DIR = resource("fonts", "oldschool")
HOME = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
USER_FONT_DIR = HOME / "fonts"          # drop .ttf / .otf / .fon / .bdf / .png tile sheets here

BOX = {"─": (1, 1, 0, 0), "│": (0, 0, 1, 1), "┌": (0, 1, 0, 1), "┐": (1, 0, 0, 1), "└": (0, 1, 1, 0),
       "┘": (1, 0, 1, 0), "├": (0, 1, 1, 1), "┤": (1, 0, 1, 1), "┬": (1, 1, 0, 1), "┴": (1, 1, 1, 0),
       "┼": (1, 1, 1, 1), "═": (2, 2, 0, 0), "║": (0, 0, 2, 2), "╔": (0, 2, 0, 2), "╗": (2, 0, 0, 2),
       "╚": (0, 2, 2, 0), "╝": (2, 0, 2, 0), "╠": (0, 2, 2, 2), "╣": (2, 0, 2, 2), "╦": (2, 2, 0, 2),
       "╩": (2, 2, 2, 0), "╬": (2, 2, 2, 2), "╞": (0, 2, 1, 1), "╡": (2, 0, 1, 1), "╥": (1, 1, 0, 2),
       "╨": (1, 1, 2, 0), "╤": (2, 2, 0, 1), "╧": (2, 2, 1, 0), "╟": (0, 1, 2, 2), "╢": (1, 0, 2, 2),
       "╒": (0, 2, 0, 1), "╓": (0, 1, 0, 2), "╕": (2, 0, 0, 1), "╖": (1, 0, 0, 2), "╘": (0, 2, 1, 0),
       "╙": (0, 1, 2, 0), "╛": (2, 0, 1, 0), "╜": (1, 0, 2, 0), "╪": (2, 2, 1, 1), "╫": (1, 1, 2, 2)}


def box_glyph(w: int, h: int, left: int, right: int, up: int, down: int) -> np.ndarray:
    a = np.zeros((h, w), np.uint8)
    cx, cy = w // 2, h // 2
    tv, th = max(1, w // 8), max(1, h // 16)
    dv, dh = max(1, round(w / 6)), max(1, round(h / 8))
    vx = [cx] if max(up, down) < 2 else [cx - dv, cx + dv]
    hy = [cy] if max(left, right) < 2 else [cy - dh, cy + dh]
    x_in, x_out = min(vx), max(vx) + tv
    y_in, y_out = min(hy), max(hy) + th
    for weight, horiz, start in ((left, True, True), (right, True, False), (up, False, True), (down, False, False)):
        if not weight:
            continue
        lines = [cy] if weight == 1 else [cy - dh, cy + dh]
        cols = [cx] if weight == 1 else [cx - dv, cx + dv]
        if horiz:
            x0, x1 = (0, x_out if (up or down) else cx + tv) if start else (x_in if (up or down) else cx, w)
            for y in lines:
                a[y:y + th, x0:x1] = 255
        else:
            y0, y1 = (0, y_out if (left or right) else cy + th) if start else (y_in if (left or right) else cy, h)
            for x in cols:
                a[y0:y1, x:x + tv] = 255
    return a


# ---------------------------------------------------------------------- the face registry

@dataclass
class Face:
    name: str
    kind: str              # "clacon" | "ttf" | "fon" | "dots" | "bdf" | "png"
    path: Path
    index: int = 0         # which font inside a multi-size .FON (dots: which style)
    group: str = ""        # heading in the font picker

    @property
    def bitmap(self) -> bool:
        return self.kind in BITMAP_KINDS


_FACES: dict[str, Face] | None = None
_FON_CACHE: dict = {}


def fon_fonts(path: Path) -> list[FntFont]:
    key = str(path)
    if key not in _FON_CACHE:
        try:
            _FON_CACHE[key] = read_fon(path)
        except Exception:                    # a broken file just isn't listed
            _FON_CACHE[key] = []
    return _FON_CACHE[key]


def _fon_label(f: FntFont, alias: str | None = None) -> str:
    name = (alias or f.face).removeprefix("Bm437 ")
    for a, b in (("EpsonMGA", "Epson MGA"), ("ToshibaSat", "Toshiba Sat"), ("CGAthin", "CGA thin")):
        name = name.replace(a, b)
    size = f"{f.width}x{f.height}"
    return name if name.endswith(size) else f"{name} {size}"


def faces(refresh: bool = False) -> dict[str, Face]:
    """Face name -> Face, in the order the font picker lists them."""
    global _FACES
    if _FACES is not None and not refresh:
        return _FACES
    found: dict[str, Face] = {DEFAULT_FACE: Face(DEFAULT_FACE, "clacon", FONT_PATH, group="Classic")}

    def add(face: Face) -> None:
        found.setdefault(face.name, face)

    # BIOS / ROM fonts (bundled), the VGA ones first
    order = ("VGA_8x16", "VGA_9x16", "VGA_8x14", "VGA_9x14", "VGA_9x8", "EGA_8x14", "EGA_9x14", "MDA",
             "CGA.", "CGAthin", "BIOS")
    if OLDSCHOOL_DIR.is_dir():
        files = sorted(OLDSCHOOL_DIR.glob("*.FON"),
                       key=lambda p: (next((i for i, k in enumerate(order) if k in p.stem + "."), 99), p.name))
        for p in files:
            for i, f in enumerate(fon_fonts(p)):
                add(Face(_fon_label(f), "fon", p, i, "BIOS / ROM"))
        cga = OLDSCHOOL_DIR / "Bm437_IBM_CGAthin.FON"
        vga = OLDSCHOOL_DIR / "Bm437_IBM_VGA_8x14.FON"
        if cga.exists():
            add(Face("Dot Matrix FX-80 style", "dots", cga, 0, "Dot matrix printer"))
        if vga.exists():
            add(Face("Dot Matrix NLQ style", "dots", vga, 1, "Dot matrix printer"))
    win = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"
    for fname, alias in WINDOWS_BITMAP.items():
        p = win / fname
        if p.exists():
            for i, f in enumerate(fon_fonts(p)):
                if f.charset in (0, 255):            # Western ANSI or OEM (code page 437)
                    add(Face(_fon_label(f, alias), "fon", p, i, "Windows bitmap"))
    for folder in (win, local):
        for fname, face in SYSTEM_FONTS.items():
            p = folder / fname
            if p.exists():
                add(Face(face, "ttf", p, group="TrueType"))
    user_dirs = [d for d in (local, USER_FONT_DIR) if str(d) and d.is_dir()]
    for folder in user_dirs:
        for p in sorted(folder.iterdir()):
            ext, stem = p.suffix.lower(), p.stem.lower()
            if folder == local and not any(h in stem for h in MONO_HINTS):
                continue
            if p.resolve() == FONT_PATH.resolve():
                continue
            if ext in (".ttf", ".otf"):
                add(Face(nice_name(p), "ttf", p, group="TrueType"))
            elif ext in (".fon", ".fnt"):
                for i, f in enumerate(fon_fonts(p)):
                    if f.charset in (0, 255):
                        add(Face(_fon_label(f), "fon", p, i, "Bitmap (yours)"))
            elif ext in (".bdf", ".png"):
                add(Face(nice_name(p), ext[1:], p, group="Bitmap (yours)"))
    _FACES = found
    return found


def nice_name(p: Path) -> str:
    name = p.stem.replace("_", " ").replace("-", " ")
    for tail in (" Regular", " regular"):
        name = name.removesuffix(tail)
    kind = {".png": " (tiles)", ".bdf": " (bitmap)"}.get(p.suffix.lower(), "")
    return name[:26] + kind


def fixed_size(face: str) -> bool:
    """Bitmap faces come in one pixel size and only scale by whole numbers."""
    f = faces().get(face)
    return f is not None and f.bitmap


# printer dots: an alpha stamp drawn for every pixel of the source ROM font
FX80_DOT = np.array([[70, 190, 70], [190, 255, 190], [70, 190, 70]], np.uint8)
NLQ_DOT = np.array([[255, 150], [150, 60]], np.uint8)


def bitmap_font(face: Face) -> FntFont:
    fonts = fon_fonts(face.path)
    if face.kind == "dots":
        if face.index == 0:            # 9-pin draft look: single-dot CGA strokes, round dots
            return dot_matrix(fonts[0], 3, 4, 4, FX80_DOT, face.name)
        return dot_matrix(fonts[0], 2, 2, 4, NLQ_DOT, face.name)
    return fonts[face.index]


class PilFace:
    """Rasterise one TrueType / OpenType font into w x h cells with Pillow."""

    def __init__(self, path: Path, w: int, h: int, sharp: bool):
        from PIL import ImageFont
        self.w, self.h, self.sharp = w, h, sharp
        probe = ImageFont.truetype(str(path), 100)
        asc, desc = probe.getmetrics()
        scale = min(h / (asc + desc), w / max(1.0, probe.getlength("M")))
        self.font = ImageFont.truetype(str(path), max(4, int(100 * scale)))
        asc, desc = self.font.getmetrics()
        self.top = (h - (asc + desc)) // 2
        self.notdef = self.mask(0x10FFFD)          # what this font draws for a missing glyph

    def mask(self, cp: int) -> np.ndarray:
        from PIL import Image, ImageDraw
        img = Image.new("L", (self.w, self.h), 0)
        draw = ImageDraw.Draw(img)
        if self.sharp:
            draw.fontmode = "1"
        ch = chr(cp)
        x = (self.w - self.font.getlength(ch)) / 2
        draw.text((x, self.top), ch, font=self.font, fill=255)
        return np.asarray(img)

    def tile(self, cp: int) -> np.ndarray | None:
        """RGBA tile, or None when the font doesn't have the glyph."""
        a = self.mask(cp)
        if not a.any() or (self.notdef.any() and np.array_equal(a, self.notdef)):
            return None
        t = np.zeros((self.h, self.w, 4), np.uint8)
        t[..., :3] = 255
        t[..., 3] = a
        return t


# ---------------------------------------------------------------------- tileset builder

def _box_tile(w: int, h: int, arms) -> np.ndarray:
    tile = np.zeros((h, w, 4), np.uint8)
    tile[..., :3] = 255
    tile[..., 3] = box_glyph(w, h, *arms)
    return tile


class FontManager:
    def __init__(self, face: str = DEFAULT_FACE, size: int | None = None, scale: int = 1):
        if face in LEGACY:                                   # FontManager("8x16") etc.
            face, size = DEFAULT_FACE, LEGACY[face]
        self.face = face if face in faces() else DEFAULT_FACE
        self.size = int(size or DEFAULT_SIZE)
        self.scale = max(1, min(SCALES[-1], int(scale or 1)))
        self.big = None              # 16x32 Classic Console when halving it to 8x16
        self.pil = None              # Pillow rasteriser for other TrueType faces
        self.bits: FntFont | None = None   # bitmap font glyphs (.fon / dot matrix)
        self.fallback = None         # Classic Console at this size, for glyphs the face lacks
        self.fb_half = False
        self.done: set[int] = set()
        self.error = ""
        try:
            self.tileset = self.build()
        except Exception as e:       # broken / unsupported font file -> Classic Console
            self.error = f"Couldn't load '{self.face}': {e}"
            self.face, self.size, self.scale = DEFAULT_FACE, DEFAULT_SIZE, 1
            self.tileset = self.build()

    @property
    def info(self) -> Face:
        return faces()[self.face]

    @property
    def name(self) -> str:
        if self.info.bitmap:
            return f"{self.face} {self.scale}x" if self.scale > 1 else self.face
        return f"{self.face} {self.size}"

    def load(self) -> tcod.tileset.Tileset:
        f = self.info
        path = f.path
        if f.kind == "png":
            return self.scaled(tcod.tileset.load_tilesheet(path, 16, 16, tcod.tileset.CHARMAP_CP437))  # tcod
        if f.kind == "bdf":
            return self.scaled(tcod.tileset.load_bdf(path))                                         # tcod
        if f.kind in ("fon", "dots"):
            self.bits = bitmap_font(f)                     # tiles are filled in by `ensure`
            return tcod.tileset.Tileset(self.bits.width * self.scale, self.bits.height * self.scale)
        h = self.size
        w = max(4, h // 2)
        if f.kind == "clacon" and h == 16:
            # pixel font: render at native 16x32, then keep every other pixel in `ensure`
            self.big = tcod.tileset.load_truetype_font(path, 16, 32)
            return tcod.tileset.Tileset(8, 16)
        if f.kind == "ttf":
            try:
                sharp = any(k in path.stem.lower() for k in PIXEL_HINTS)
                self.pil = PilFace(path, w, h, sharp)
                return tcod.tileset.Tileset(w, h)          # tiles are filled in by `ensure`
            except ImportError:                            # no Pillow: tcod's loader still works
                pass
        return tcod.tileset.load_truetype_font(path, w, h)                                 # tcod: TrueType

    def scaled(self, ts: tcod.tileset.Tileset) -> tcod.tileset.Tileset:
        """Whole-number nearest-neighbour zoom of a loaded bitmap tileset."""
        if self.scale == 1:
            return ts
        s = self.scale
        out = tcod.tileset.Tileset(ts.tile_width * s, ts.tile_height * s)
        for cp in set(tcod.tileset.CHARMAP_CP437) | set(range(0x20, 0x7F)):
            t = ts.get_tile(cp)
            if t[..., 3].any():
                out[cp] = np.ascontiguousarray(t.repeat(s, 0).repeat(s, 1))
        return out

    def build(self) -> tcod.tileset.Tileset:
        self.big = self.fallback = self.pil = self.bits = None
        ts = self.load()
        self.tileset = ts
        self.done = set()
        w, h = ts.tile_width, ts.tile_height
        if self.face != DEFAULT_FACE:
            # at 8x16 borrow from the lossless halved 16x32 render, otherwise render at the cell size
            self.fb_half = (w, h) == (8, 16)
            self.fallback = tcod.tileset.load_truetype_font(FONT_PATH, *((16, 32) if self.fb_half else (w, h)))
        bitmap = self.info.bitmap
        if bitmap:
            # keep the font's own line art; only draw the box pieces it doesn't have (Fixedsys...)
            for ch, arms in BOX.items():
                if not self.has(ord(ch)):
                    ts[ord(ch)] = _box_tile(w, h, arms)
                    self.done.add(ord(ch))
        for cp in set(tcod.tileset.CHARMAP_CP437) | set(range(0x20, 0x7F)) | {ord(c) for c in UI_GLYPHS}:
            self.ensure(cp)
        if self.info.kind == "dots":
            # printer dots for letters, but solid blocks stay solid so fills and half-block pixel
            # art still look like what you painted
            tcod.tileset.procedural_block_elements(tileset=ts)
            self.done.update(range(0x2580, 0x25A0))
        if not bitmap:
            tcod.tileset.procedural_block_elements(tileset=ts)              # tcod: exact block glyphs
            for ch, arms in BOX.items():
                ts[ord(ch)] = _box_tile(w, h, arms)
                self.done.add(ord(ch))
            for cp in range(0x2580, 0x25A0):
                self.done.add(cp)
        return ts

    def has(self, cp: int) -> bool:
        if self.bits is not None:
            return cp in self.bits.glyphs
        return bool(self.tileset.get_tile(cp)[..., 3].any())

    def ensure(self, cp: int) -> None:
        """Make sure glyph `cp` has a tile: from the bitmap font, halved from the 16x32 render,
        from Pillow, or borrowed from Classic Console."""
        if cp in self.done:
            return
        self.done.add(cp)
        if self.bits is not None:
            g = self.bits.glyphs.get(cp)
            if g is not None:
                a = g.astype(np.uint8) * 255 if g.dtype == bool else g
                s = self.scale
                tile = np.zeros((a.shape[0] * s, a.shape[1] * s, 4), np.uint8)
                tile[..., :3] = 255
                tile[..., 3] = a.repeat(s, 0).repeat(s, 1)
                self.tileset[cp] = tile
                return
        elif self.big is not None:
            tile = self.big.get_tile(cp)
            if tile[..., 3].any():
                self.tileset[cp] = np.ascontiguousarray(tile[::2, ::2])
            return
        elif self.pil is not None:
            tile = self.pil.tile(cp)
            if tile is not None:
                self.tileset[cp] = tile
                return
        if self.fallback is not None and not self.tileset.get_tile(cp)[..., 3].any():
            tile = self.fallback.get_tile(cp)
            if tile[..., 3].any():
                self.tileset[cp] = np.ascontiguousarray(tile[::2, ::2]) if self.fb_half else tile

    def ensure_all(self, codepoints) -> None:
        for cp in codepoints:
            if cp not in self.done:
                self.ensure(int(cp))
