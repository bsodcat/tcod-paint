"""Export to / import from Python source, and the system clipboard.

Every export is plain Python you can paste straight into a .py file. Rows are equal-width
strings in double quotes, so columns stay lined up in any monospace editor and you never fight
spacing. Colours become one-character palette keys laid out in rows matching the characters,
plus a dict mapping each key to an (r, g, b) tuple. Each colour export also includes a small
draw_<name>(console, x, y) function, so the art works without this program.

Formats:
    chars        NAME = ["row", ...]                                 (text art, no colour)
    text         NAME_CHARS / NAME_FG / NAME_BG / NAME_PALETTE + draw_name()
    pixels       NAME_PIXELS / NAME_PALETTE + draw_name()             (half-block pixel art)
    mask         NAME = ["row", ...] with one character per colour     (e.g. "#", "=", "w")

Exports always use the visible layers composited together (Doc.flat()).

Import reads any of these back (it finds the assignments with `ast`), or a bare list of
strings, or plain text lines.

The clipboard goes through SDL (tcod.cffi.lib.SDL_SetClipboardText), which needs the window
to exist.
"""
from __future__ import annotations

import ast
import re

import numpy as np

from .doc import PixelDoc, TextDoc

KEYS = ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        "#=*@%&+-~^:;<>!?$()[]{}|/_.,`")
MASK_KEYS = "#=*@%&+-~^:;<>!?$o.xXwWOMNH0123456789abcdefghijklmnopqrstuvyz"


def py_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def ident(name: str) -> str:
    name = re.sub(r"\W+", "_", name.strip()).strip("_") or "ART"
    if name[0].isdigit():
        name = "ART_" + name
    return name.upper()


def rows_block(name: str, rows: list[str], comment: str = "") -> str:
    out = [f"{name} = [" + (f"  # {comment}" if comment else "")]
    out += [f"    {py_str(r)}," for r in rows]
    out.append("]")
    return "\n".join(out)


def palette_block(name: str, keys: dict) -> str:
    out = [f"{name} = {{"]
    for colour, key in keys.items():
        out.append(f"    {py_str(key)}: ({colour[0]}, {colour[1]}, {colour[2]}),")
    out.append("}")
    return "\n".join(out)


def assign_keys(colours: list[tuple], legend: dict | None = None, alphabet: str = KEYS) -> dict:
    """colour -> single character, keeping any legend the art was imported with."""
    keys: dict = {}
    used = set()
    for c in colours:
        if legend and c in legend and legend[c] not in used and legend[c] != " ":
            keys[c] = legend[c]
            used.add(legend[c])
    free = [k for k in alphabet if k not in used]
    for c in colours:
        if c not in keys:
            if not free:
                raise ValueError(f"too many colours ({len(colours)}) - max {len(alphabet)}")
            keys[c] = free.pop(0)
    return keys


def quantise(rgb: np.ndarray, mask: np.ndarray, limit: int) -> np.ndarray:
    """Reduce colours (posterise) until at most `limit` remain."""
    out = rgb.copy()
    for bits in (7, 6, 5, 4, 3, 2):
        if len({tuple(c) for c in out[mask].tolist()}) <= limit:
            break
        step = 256 >> bits
        out = ((rgb // step) * step + step // 2).clip(0, 255).astype(np.uint8)
    return out


def region(doc, region, trim: bool):
    if region is None:
        if trim:
            region = doc.bounds() or (0, 0, 0, 0)
        else:
            region = (0, 0, doc.w - 1, doc.h - 1)
    return region


# ---------------------------------------------------------------------- text art

def text_rows(doc: TextDoc, x0, y0, x1, y1) -> list[str]:
    return ["".join(chr(int(doc.ch[x, y])) for x in range(x0, x1 + 1)) for y in range(y0, y1 + 1)]


def export_chars(doc: TextDoc, name: str, reg=None, trim=True) -> str:
    doc = doc.flat()                       # all visible layers, composited
    x0, y0, x1, y1 = region(doc, reg, trim)
    return rows_block(ident(name), text_rows(doc, x0, y0, x1, y1)) + "\n"


def export_text(doc: TextDoc, name: str, reg=None, trim=True) -> str:
    n = ident(name)
    doc = doc.flat()                       # all visible layers, composited
    x0, y0, x1, y1 = region(doc, reg, trim)
    s = (slice(x0, x1 + 1), slice(y0, y1 + 1))
    ch, fg, bg, bgon = doc.ch[s], doc.fg[s], doc.bg[s], doc.bgon[s]
    used_fg = ch != ord(" ")
    cols = [tuple(c) for c in fg[used_fg].tolist()] + [tuple(c) for c in bg[bgon].tolist()]
    order = list(dict.fromkeys(cols))
    if len(order) > len(KEYS):
        fg = quantise(fg, used_fg, len(KEYS) // 2)
        bg = quantise(bg, bgon, len(KEYS) // 2)
        cols = [tuple(c) for c in fg[used_fg].tolist()] + [tuple(c) for c in bg[bgon].tolist()]
        order = list(dict.fromkeys(cols))
    keys = assign_keys(order, doc.legend)
    w, h = ch.shape
    fg_rows = ["".join(keys[tuple(fg[x, y].tolist())] if used_fg[x, y] else " " for x in range(w)) for y in range(h)]
    bg_rows = ["".join(keys[tuple(bg[x, y].tolist())] if bgon[x, y] else " " for x in range(w)) for y in range(h)]
    chars = ["".join(chr(int(ch[x, y])) for x in range(w)) for y in range(h)]
    parts = [
        f"# {n}: {w} x {h} text art from tcod-paint. FG/BG rows use {n}_PALETTE keys; ' ' = no colour.",
        rows_block(f"{n}_CHARS", chars),
        rows_block(f"{n}_FG", fg_rows),
        rows_block(f"{n}_BG", bg_rows),
        palette_block(f"{n}_PALETTE", keys),
        "",
        f"def draw_{n.lower()}(console, x, y):",
        f'    """Draw {n} with its top-left corner at (x, y) on a tcod console."""',
        f"    for row, line in enumerate({n}_CHARS):",
        f"        for col, ch in enumerate(line):",
        f"            f, b = {n}_FG[row][col], {n}_BG[row][col]",
        f"            if ch == \" \" and b == \" \":",
        f"                continue",
        f"            console.print(x + col, y + row, ch, fg={n}_PALETTE.get(f), bg={n}_PALETTE.get(b))",
    ]
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------- pixel art

def pixel_keys(doc: PixelDoc, rgb, on, alphabet=KEYS):
    order = list(dict.fromkeys(tuple(c) for c in rgb[on].tolist()))
    if len(order) > len(alphabet):
        rgb = quantise(rgb, on, len(alphabet))
        order = list(dict.fromkeys(tuple(c) for c in rgb[on].tolist()))
    return rgb, assign_keys(order, doc.legend, alphabet)


def pixel_rows(rgb, on, keys) -> list[str]:
    w, h = on.shape
    return ["".join(keys[tuple(rgb[x, y].tolist())] if on[x, y] else " " for x in range(w)) for y in range(h)]


def export_pixels(doc: PixelDoc, name: str, reg=None, trim=True) -> str:
    n = ident(name)
    doc = doc.flat()                       # all visible layers, composited
    x0, y0, x1, y1 = region(doc, reg, trim)
    s = (slice(x0, x1 + 1), slice(y0, y1 + 1))
    rgb, keys = pixel_keys(doc, doc.rgb[s], doc.on[s])
    rows = pixel_rows(rgb, doc.on[s], keys)
    w, h = doc.on[s].shape
    parts = [
        f"# {n}: {w} x {h} half-block pixel art from tcod-paint ({w} x {(h + 1) // 2} console cells).",
        f"# One character per pixel, keys in {n}_PALETTE, ' ' = transparent.",
        rows_block(f"{n}_PIXELS", rows),
        palette_block(f"{n}_PALETTE", keys),
        "",
        f"def draw_{n.lower()}(console, x, y):",
        f'    """Draw {n} at cell (x, y): two pixel rows per console row using half blocks."""',
        f"    rows = list({n}_PIXELS)",
        f"    if len(rows) % 2:",
        f"        rows.append(\" \" * len(rows[0]))",
        f"    for r in range(0, len(rows), 2):",
        f"        for col, (top, bot) in enumerate(zip(rows[r], rows[r + 1])):",
        f"            if top != \" \" and bot != \" \":",
        f"                console.print(x + col, y + r // 2, \"▀\", fg={n}_PALETTE[top], bg={n}_PALETTE[bot])",
        f"            elif top != \" \":",
        f"                console.print(x + col, y + r // 2, \"▀\", fg={n}_PALETTE[top])",
        f"            elif bot != \" \":",
        f"                console.print(x + col, y + r // 2, \"▄\", fg={n}_PALETTE[bot])",
    ]
    return "\n".join(parts) + "\n"


def export_mask(doc: PixelDoc, name: str, reg=None, trim=True) -> str:
    """Just the rows, one symbol per colour - the style of a hand-typed sprite like
    BIO-REMNANT's SHIP. The legend is written as comments above it."""
    n = ident(name)
    doc = doc.flat()                       # all visible layers, composited
    x0, y0, x1, y1 = region(doc, reg, trim)
    s = (slice(x0, x1 + 1), slice(y0, y1 + 1))
    rgb, keys = pixel_keys(doc, doc.rgb[s], doc.on[s], MASK_KEYS)
    rows = pixel_rows(rgb, doc.on[s], keys)
    legend = "  ".join(f"'{k}' {c}" for c, k in keys.items())
    return f"# legend: {legend}\n" + rows_block(n, rows) + "\n"


# ---------------------------------------------------------------------- import

def find_assignments(text: str) -> dict:
    """NAME -> literal value for every simple assignment we can evaluate safely."""
    out = {}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, SyntaxError, TypeError):
                pass
        elif isinstance(node, ast.Expr):
            try:
                out.setdefault("_", ast.literal_eval(node.value))
            except (ValueError, SyntaxError, TypeError):
                pass
    return out


def is_rows(v) -> bool:
    return isinstance(v, (list, tuple)) and v and all(isinstance(r, str) for r in v)


AUTO = [(200, 200, 205), (120, 124, 135), (255, 215, 130), (90, 170, 255), (255, 80, 70), (80, 220, 120),
        (230, 160, 60), (170, 110, 230), (70, 210, 220), (250, 250, 250), (150, 90, 60), (60, 60, 70)]


def parse(text: str) -> dict:
    """Work out what was pasted. Returns {"kind": "text"|"pixel"|"rows", ...}."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    found = find_assignments(text)
    for name, v in found.items():
        if name.endswith("_PIXELS") and is_rows(v):
            base = name[: -len("_PIXELS")]
            pal = found.get(base + "_PALETTE", {})
            return {"kind": "pixel", "name": base, "rows": list(v), "palette": pal}
    for name, v in found.items():
        if name.endswith("_CHARS") and is_rows(v):
            base = name[: -len("_CHARS")]
            return {"kind": "text", "name": base, "rows": list(v), "fg": found.get(base + "_FG"),
                    "bg": found.get(base + "_BG"), "palette": found.get(base + "_PALETTE", {})}
    for name, v in found.items():
        if is_rows(v):
            return {"kind": "rows", "name": name if name != "_" else "ART", "rows": list(v)}
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    return {"kind": "rows", "name": "ART", "rows": lines or [""]}


def build(info: dict, as_pixels: bool = False):
    """Turn parse() output into a document."""
    rows = info["rows"]
    w = max(1, max(len(r) for r in rows))
    h = max(1, len(rows))
    rows = [r.ljust(w) for r in rows]
    if info["kind"] == "pixel" or (info["kind"] == "rows" and as_pixels):
        doc = PixelDoc(w, h)
        pal = {k: tuple(v) for k, v in info.get("palette", {}).items()}
        auto = iter(AUTO * 10)
        for ch in sorted({c for r in rows for c in r if c != " "}, key=lambda c: (c not in "#", c)):
            if ch not in pal:
                pal[ch] = next(auto)
        for y, r in enumerate(rows):
            for x, ch in enumerate(r):
                if ch != " ":
                    doc.on[x, y] = True
                    doc.rgb[x, y] = pal[ch]
        doc.legend = {v: k for k, v in pal.items()}
        return doc
    doc = TextDoc(w, h)
    pal = {k: tuple(v) for k, v in (info.get("palette") or {}).items()}
    fg_rows = [r.ljust(w) for r in info.get("fg") or []]
    bg_rows = [r.ljust(w) for r in info.get("bg") or []]
    for y, r in enumerate(rows):
        for x, ch in enumerate(r):
            doc.ch[x, y] = ord(ch)
            if y < len(fg_rows) and fg_rows[y][x] in pal:
                doc.fg[x, y] = pal[fg_rows[y][x]]
            if y < len(bg_rows) and bg_rows[y][x] in pal:
                doc.bgon[x, y] = True
                doc.bg[x, y] = pal[bg_rows[y][x]]
    doc.legend = {v: k for k, v in pal.items()}
    return doc


# ---------------------------------------------------------------------- clipboard

def set_clipboard(text: str) -> bool:
    try:
        from tcod.cffi import lib
        return bool(lib.SDL_SetClipboardText(text.encode("utf-8")))
    except Exception:
        return False


def get_clipboard() -> str:
    try:
        from tcod.cffi import ffi, lib
        p = lib.SDL_GetClipboardText()
        if p == ffi.NULL:
            return ""
        s = ffi.string(p).decode("utf-8", "replace")
        lib.SDL_free(p)
        return s
    except Exception:
        return ""
