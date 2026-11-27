"""The editor: layout, tools, input, drawing.

Screen (the grid fits the window - at least 110 x 44 cells, or 84 x 40 in the simplified view;
"Fit grid to window" off = the classic fixed 160 x 54):

    row 0              menu bar (File Edit View Export Help)
    left               tool bar + tool options + layers (16 wide, 13 simplified)
    middle             the canvas viewport (pans; centred when the canvas fits)
    right              glyphs, colours, palette, RGB sliders, colours used in the art (36 / 33 wide)
    last row           status bar

Either side panel can be hidden with its arrow (or F3 / F4). A hidden panel leaves a one-cell
strip: hover it and the panel slides out over the canvas, move away and it hides again; click
its arrow to pin it open. F2 switches the simplified view (no frames, no blank rows).

Mouse: left paints with the primary (FG) colour / glyph, right with the secondary (in text
art, right erases); middle-drag or wheel pans (Shift+wheel sideways); Alt+click picks colours.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import tcod
import tcod.event
from tcod.event import KeySym, Modifier

from . import pyexport, raster
from .doc import Clip, Doc, PixelDoc, TextDoc
from .fonts import (DEFAULT_FACE, DEFAULT_SIZE, LEGACY, SCALES, SIZES, FontManager, bitmap_font, faces,
                    fixed_size)
from .ui import (ACCENT, BG, DIM, FRAME, HI_BG, HI_FG, PANEL, TEXT, WARN, Choice, Dropdown, FontPicker,
                 Message, NewCanvas, OpenFile, Prompt, box, button, hit, ipos, wheel)

SCREEN_W, SCREEN_H = 160, 54                   # classic fixed grid ("Fit grid to window" off)
MIN_GRID = {False: (110, 44), True: (84, 40)}   # smallest grid for the normal / simplified view

# art/ and exports/ live next to the program (next to the .exe when frozen with PyInstaller)
HOME = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
ART_DIR = HOME / "art"
EXPORT_DIR = HOME / "exports"

TOOLS = [("pencil", "B", "Pencil"), ("cpencil", "P", "Colour pen"), ("eraser", "E", "Eraser"), ("line", "L", "Line"), ("rect", "R", "Rectangle"),
         ("ellipse", "O", "Ellipse"), ("fill", "F", "Fill"), ("picker", "I", "Eyedropper"), ("text", "T", "Text"),
         ("select", "S", "Select")]
TOOL_KEYS = {getattr(KeySym, k): t for t, k, _ in TOOLS}


def default_palette() -> list[tuple]:
    pal = [(int(v), int(v), int(v)) for v in np.linspace(0, 255, 16)]
    import colorsys
    for s, v in ((0.85, 1.0), (0.6, 0.65), (0.45, 0.35)):
        for i in range(16):
            r, g, b = colorsys.hsv_to_rgb(i / 16, s, v)
            pal.append((int(r * 255), int(g * 255), int(b * 255)))
    return pal


class Settings:
    def __init__(self):
        base = Path(os.environ.get("APPDATA", Path.home())) / "tcod-paint"
        base.mkdir(parents=True, exist_ok=True)
        self.path = base / "settings.json"
        self.data = {"font_face": DEFAULT_FACE, "font_size": DEFAULT_SIZE, "font_scale": 1,
                     "palette": default_palette(), "snap_window": True,
                     "trim": True, "pixel_perfect": False, "fullscreen": False, "checker": True,
                     "compact": False, "show_tools": True, "show_panel": True, "fit": True}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            self.data.update(loaded)
            if "font_size" not in loaded and loaded.get("font") in LEGACY:     # settings from v1
                self.data["font_size"] = LEGACY[loaded["font"]]
            self.data["palette"] = [tuple(c) for c in self.data["palette"]][:64]
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v
        try:
            self.path.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError:
            pass


HELP = """TOOLS (hotkey)
  B Pencil      P Colour pen  E Eraser      L Line        R Rectangle   O Ellipse
  F Fill        I Eyedropper  T Text        S Select

  Left button paints with the primary colour (and the selected glyph in text art).
  Right button paints with the secondary colour - in text art it erases.
  Alt + click picks a glyph/colour from the canvas (left -> primary, right -> secondary).
  Shift while drawing a line snaps it to 0/45/90 degrees; Shift with rect/ellipse = square/circle.
  Tab toggles filled shapes.   [ ] brush size.   M mirror left/right, Shift+M mirror top/bottom.

LAYERS
  Text art starts with two layers: "Colour" (bottom) and "Symbols" (top). Paint solid colour
  on the bottom one with the Colour pen (P) - or with full blocks - and draw glyphs on top:
  a glyph keeps whatever colour is underneath it as its background. Pixel art starts with
  "Back" and "Front". Click a layer to draw on it, click its eye to hide it, right-click to
  rename; + - ↑ ↓ add, delete and move; Merge↓ flattens it into the one below.
  Ctrl+Up / Ctrl+Down switch layers. The view and every export use the visible layers combined.

TEXT ART vs PIXEL ART
  Text art: every cell is a glyph + foreground + optional background colour.
  Pixel art: every cell shows two square pixels (the half-block trick: '▀' with fg = top pixel,
  bg = bottom pixel), so you paint in square pixels at double vertical resolution. This is the
  style of the BIO-REMNANT title backdrop.

SELECT, COPY, PASTE
  Drag with Select. Drag inside a selection to move it. Ctrl+C copy, Ctrl+X cut, Del clear,
  Ctrl+A select all, Esc deselect. Ctrl+V pastes as a floating piece that follows the mouse:
  click to drop it (Shift+click to stamp copies), H / V flip it, Esc or right-click cancels.
  Ctrl+C also puts the selection on the system clipboard as Python, and Ctrl+V accepts Python
  or plain text copied from your editor - so you can paste an existing sprite straight in.

EXPORT (Export menu, Ctrl+E = copy the default format)
  Everything is copied as Python you can paste straight into a .py file:
    - rows are equal-width strings in double quotes, so the columns line up and you never
      have to fix spacing; backslashes and quotes are escaped for you
    - colours become one-letter palette keys in rows matching the art, plus a palette dict
    - colour exports include a draw_<name>(console, x, y) function, so the art works anywhere
  Formats: Chars only - full colour text art - pixel rows + palette - pixel mask (one symbol
  per colour, like a hand-typed sprite; symbols from an imported sprite are kept).
  "Trim empty border" crops to the drawn area. The variable name comes from the file name.

IMPORT
  File > Import from clipboard opens any of the export formats, a bare list of strings, or
  plain text as a new canvas. A list of strings can be imported as a pixel mask: each symbol
  gets its own colour, and the symbols are kept when you export again.

VIEW
  F2 simplified view: no frames or blank rows and shorter labels, so the canvas gets more room.
  F3 / F4 hide the tool bar / colour panel (or click the arrow at the top of a panel). A hidden
  panel leaves a thin strip at the edge: point at it and the panel slides out over the canvas,
  move back to the canvas and it tucks away again. Click its arrow to pin it open.
  Fit grid to window (View menu, on by default): the grid grows with the window, so a smaller
  font means more room - with it off the grid is a fixed 160 x 54 scaled to the window.

FONTS (View > Font..., Ctrl+F)
  BIOS / ROM fonts, pixel for pixel: IBM VGA 8x16 and 9x16, VGA 8x14 / 9x14 / 9x8, EGA, MDA,
  CGA, BIOS, Toshiba, ATI, Amstrad, Epson MGA, Tandy (VileR's Oldschool PC Font Pack).
  Dot Matrix FX-80 style and NLQ style printer faces. Windows' own Fixedsys and Terminal bitmap
  fonts. Classic Console, the TrueType monospace fonts on Windows (Consolas, Lucida Console,
  Courier New...) and anything in the fonts/ folder next to the program: .ttf / .otf, .fon /
  .fnt, .bdf and 16x16 CP437 .png tile sheets (the usual roguelike tilesets).
  Bitmap fonts only zoom by whole numbers (1x-4x) so their pixels stay square; TrueType fonts
  come in sizes. Ctrl+= / Ctrl+- step the size or zoom. Missing symbols are borrowed from
  Classic Console. The font only changes the editor's view - exported art is plain characters
  and colours.

WINDOW SCALING (View menu)
  Pixel-perfect scaling: the picture is only ever drawn at a whole-number zoom, and the window
  can't be dragged smaller than 1x, so pixels are never squashed or smeared.
  Snap window size: when you finish resizing the window by hand (or change font / view), it
  snaps to the nearest clean size - whole cells when the grid fits the window, or the nearest
  whole zoom step (1x, 2x, 3x...) of the fixed 160 x 54 grid. Maximised and fullscreen windows
  are left alone.

OTHER KEYS
  Ctrl+N new  Ctrl+O open  Ctrl+S save  Ctrl+Shift+S save as  Ctrl+Z undo  Ctrl+Y redo
  Arrows / middle-drag / wheel pan (Shift+wheel sideways)  Home centre view
  K checker background  X swap colours  PgUp PgDn previous/next glyph  F11 fullscreen
"""


class Editor:
    def __init__(self, context, fonts: FontManager, settings: Settings):
        self.context, self.fonts, self.settings = context, fonts, settings
        self.running = True
        self.doc: Doc = TextDoc(80, 30)
        self.tool = "pencil"
        self.filled = False
        self.size = 1
        self.mirror_x = self.mirror_y = False
        self.apply_glyph = self.apply_fg = self.apply_bg = True
        self.glyph = ord("█")
        self.fg: tuple = (230, 230, 230)
        self.bg: tuple = (40, 60, 90)
        self.fg_none, self.bg_none = False, True
        self.target = "fg"                       # which colour the RGB sliders edit
        self.sw, self.sh = SCREEN_W, SCREEN_H    # grid size: follows the console handed to draw()
        self.peek: str | None = None             # hidden panel sliding out under the mouse
        self.snap_due = False                    # snap the window once a manual resize settles
        self.resized_at = 0.0
        self.min_size = None                     # last window minimum we set
        self.native: dict = {}                   # bitmap face -> native cell size (picker labels)
        self.layout()
        self.off = [0, 0]
        self.center()
        self.sel: tuple | None = None            # (x0, y0, x1, y1) doc coords, inclusive
        self.clip: Clip | None = None
        self.clip_text = ""                      # what we last put on the OS clipboard
        self.floating: Clip | None = None
        self.float_pos = (0, 0)
        self.float_grab = (0, 0)
        self.float_base = None
        self.float_cancel = None
        self.caret: tuple | None = None
        self.caret_fresh = True
        self.drag = None                         # active canvas drag: dict
        self.ui_drag = None
        self.pan_from = None
        self.mpos = (0.0, 0.0)
        self.mcell = (0, 0)
        self.hits: list = []
        self.menu: Dropdown | None = None
        self.menu_name = ""
        self.menu_titles: list = []
        self.dialogs: list = []
        self.status = "Welcome to tcod-paint. F1 for help."
        self.status_t = time.time()
        self.export_name = ""
        self.used_cache = (None, [])
        self.t = 0.0

    # ------------------------------------------------------------------ helpers
    def say(self, text: str) -> None:
        self.status, self.status_t = text, time.time()

    def layout(self) -> None:
        """Work out where the panels and the canvas view go for the current grid size and view."""
        st = self.settings
        self.compact = bool(st["compact"])
        self.tool_w = 13 if self.compact else 16
        self.panel_w = 33 if self.compact else 36
        self.panel_x = self.sw - self.panel_w
        self.view_x = self.tool_w if st["show_tools"] else 1       # hidden panel = 1-cell strip
        right = self.panel_x if st["show_panel"] else self.sw - 1
        self.view_y = 1
        self.view_w, self.view_h = right - self.view_x, self.sh - 2

    def relayout(self) -> None:
        """Re-layout, keeping the art where it is on screen (or centred if it fits)."""
        ox, oy = self.origin()
        self.layout()
        if self.doc.w <= self.view_w and self.doc.rows <= self.view_h:
            self.center()
        else:
            self.off = [ox - self.view_x, oy - self.view_y]

    def grid_size(self, context) -> tuple[int, int]:
        """Console size for the window: tcod's recommended_console_size fits whole cells of the
        current font into the window (never below the minimum the panels need)."""
        if not self.settings["fit"] or context is None:
            return SCREEN_W, SCREEN_H
        try:
            return context.recommended_console_size(*MIN_GRID[bool(self.settings["compact"])])
        except Exception:
            return SCREEN_W, SCREEN_H

    def toggle_compact(self) -> None:
        self.settings["compact"] = not self.settings["compact"]
        self.request_snap()
        self.peek = None
        self.relayout()
        self.say("Simplified view." if self.settings["compact"] else "Full view.")

    def toggle_side(self, side: str) -> None:
        key = "show_" + side
        self.settings[key] = not self.settings[key]
        self.peek = None
        self.relayout()
        name = "Tool bar" if side == "tools" else "Colour panel"
        self.say(f"{name} pinned open." if self.settings[key] else
                 f"{name} hidden - point at the edge strip to slide it out.")

    def peek_rect(self) -> tuple | None:
        if self.peek == "tools":
            return (0, 1, self.tool_w, self.sh - 2)
        if self.peek == "panel":
            return (self.panel_x, 1, self.panel_w, self.sh - 2)
        return None

    def update_peek(self) -> None:
        """Slide a hidden panel out while the mouse is at its edge strip / over it."""
        if self.drag or self.ui_drag or self.pan_from or self.menu or self.dialogs:
            return
        x, y = self.mcell
        st = self.settings
        if 1 <= y < self.sh - 1:
            if x == 0 and not st["show_tools"]:
                self.peek = "tools"
                return
            if x == self.sw - 1 and not st["show_panel"]:
                self.peek = "panel"
                return
        r = self.peek_rect()
        if r and not hit((r[0] - 1, r[1], r[2] + 2, r[3]), (x, y)):
            self.peek = None

    def center(self) -> None:
        self.off = [(self.view_w - self.doc.w) // 2, (self.view_h - self.doc.rows) // 2]
        if self.doc.w > self.view_w:
            self.off[0] = 1
        if self.doc.rows > self.view_h:
            self.off[1] = 1

    def pan(self, dx: int, dy: int) -> None:
        vw, vh = self.view_w, self.view_h
        self.off[0] = max(min(0, vw - self.doc.w) - 10, min(max(0, vw - self.doc.w) + 10, self.off[0] + dx))
        self.off[1] = max(min(0, vh - self.doc.rows) - 5, min(max(0, vh - self.doc.rows) + 5, self.off[1] + dy))

    def origin(self) -> tuple[int, int]:
        return self.view_x + self.off[0], self.view_y + self.off[1]

    def in_view(self, pos) -> bool:
        if pos is None or hit(self.peek_rect(), pos):           # a panel sliding out covers the canvas
            return False
        return self.view_x <= pos[0] < self.view_x + self.view_w and self.view_y <= pos[1] < self.view_y + self.view_h

    def to_doc(self, fx: float, fy: float) -> tuple[int, int]:
        """Screen position (fractional cells) -> doc coords; pixel art uses the half cell."""
        ox, oy = self.origin()
        x = int(np.floor(fx - ox))
        if self.doc.kind == "pixel":
            return x, int(np.floor((fy - oy) * 2))
        return x, int(np.floor(fy - oy))

    def set_doc(self, doc: Doc) -> None:
        self.doc = doc
        self.sel = self.floating = self.caret = None
        self.drag = None
        self.export_name = ""
        self.center()
        self.update_title()

    def update_title(self) -> None:
        w = self.context.sdl_window if self.context else None
        if w is not None:
            try:
                w.title = f"tcod-paint - {self.doc.name}{'*' if self.doc.dirty else ''}  ({self.doc.w}x{self.doc.h} {self.doc.kind})"
            except Exception:
                pass

    def guard(self, action, what: str = "continue") -> None:
        """Run `action`, asking first if there are unsaved changes."""
        if not self.doc.dirty:
            action()
            return
        def pick(k):
            if k == "save":
                self.save(then=action)
            elif k == "discard":
                action()
        self.dialogs.append(Choice("UNSAVED CHANGES", f"'{self.doc.name}' has unsaved changes. Save before you {what}?",
                                   [("Save", "save"), ("Discard", "discard"), ("Cancel", "cancel")], pick))

    @property
    def name(self) -> str:
        return self.export_name or self.doc.name

    # ------------------------------------------------------------------ painting
    def put(self, xs, ys, button: int) -> None:
        d = self.doc
        xs, ys = raster.mirror(xs, ys, d.w, d.h, self.mirror_x, self.mirror_y)
        xs, ys = raster.clip(xs, ys, d.w, d.h)
        if not len(xs):
            return
        if d.kind == "text":
            if self.tool == "cpencil":            # solid colour only: glyphs are left alone
                if button == 2:
                    d.put(xs, ys, None, None, None, False)
                else:
                    d.put(xs, ys, None, None, self.fg, True)
            elif button == 2 or self.tool == "eraser":
                d.erase(xs, ys)
            else:
                d.put(xs, ys, self.glyph if self.apply_glyph else None, self.fg if self.apply_fg else None,
                      self.bg, (not self.bg_none) if self.apply_bg else None)
        else:
            if self.tool == "eraser":
                colour = None
            elif button == 2:
                colour = None if self.bg_none else self.bg
            else:
                colour = None if self.fg_none else self.fg
            d.put(xs, ys, colour)

    def stroke(self, x0, y0, x1, y1, button) -> None:
        lx, ly = raster.line(x0, y0, x1, y1)
        allx, ally = [], []
        for px, py in zip(lx.tolist(), ly.tolist()):
            bx, by = raster.brush(px, py, self.size)
            allx.append(bx)
            ally.append(by)
        self.put(np.concatenate(allx), np.concatenate(ally), button)

    def shape(self, x0, y0, x1, y1, button, mods) -> None:
        shift = bool(mods & Modifier.SHIFT)
        if self.tool == "line":
            if shift:
                x1, y1 = raster.snap45(x0, y0, x1, y1)
            self.stroke(x0, y0, x1, y1, button)
            return
        if shift:
            x1, y1 = raster.square(x0, y0, x1, y1)
        f = raster.rect if self.tool == "rect" else raster.ellipse
        self.put(*f(x0, y0, x1, y1, self.filled), button)

    def pick(self, x: int, y: int, button: int) -> None:
        d = self.doc.flat()                      # pick what you see, across layers
        if not d.in_bounds(x, y):
            return
        if d.kind == "text":
            if button == 1:
                self.glyph = int(d.ch[x, y])
                self.fg = tuple(int(v) for v in d.fg[x, y])
                self.say(f"Picked glyph {chr(self.glyph)!r} and FG {self.fg}")
            else:
                self.bg_none = not bool(d.bgon[x, y])
                self.bg = tuple(int(v) for v in d.bg[x, y])
                self.say("Picked BG " + ("none" if self.bg_none else str(self.bg)))
        else:
            on = bool(d.on[x, y])
            col = tuple(int(v) for v in d.rgb[x, y])
            if button == 1:
                self.fg_none, self.fg = not on, col if on else self.fg
            else:
                self.bg_none, self.bg = not on, col if on else self.bg
            self.say(f"Picked {'transparent' if not on else col}")

    # ------------------------------------------------------------------ canvas mouse
    def canvas_down(self, button: int, mods) -> None:
        d = self.doc
        x, y = self.to_doc(*self.mpos)
        if self.floating is not None:
            if button == 1:
                self.drop_float(keep=bool(mods & Modifier.SHIFT))
            else:
                self.cancel_float()
            return
        if mods & Modifier.ALT or self.tool == "picker":
            self.pick(x, y, button)
            return
        if self.tool == "text":
            if d.kind == "pixel":
                self.say("The text tool is for text art (pixel art has no glyphs).")
                return
            if d.in_bounds(x, y):
                self.caret, self.caret_fresh = [x, y, x], True
                self.say("Type to write. Enter = next line, Esc = done.")
            return
        if self.tool == "select":
            if self.sel and self.sel[0] <= x <= self.sel[2] and self.sel[1] <= y <= self.sel[3] and button == 1:
                self.start_move(x, y)
            else:
                self.drag = {"kind": "select", "start": (x, y)}
                self.sel = None
            return
        if self.tool == "fill":
            if d.in_bounds(x, y):
                d.checkpoint()
                xs, ys = raster.flood(d.same_as(x, y), x, y)
                self.put(xs, ys, button)
                self.update_title()
            return
        d.checkpoint()
        self.update_title()
        if not d.visible[d.active]:
            self.say(f"Layer '{d.names[d.active]}' is hidden - show it to see what you paint.")
        if self.tool in ("pencil", "cpencil", "eraser"):
            self.stroke(x, y, x, y, button)
            self.drag = {"kind": "paint", "last": (x, y), "button": button}
        else:
            self.drag = {"kind": "shape", "start": (x, y), "button": button, "base": d.snapshot()}
            self.shape(x, y, x, y, button, mods)

    def canvas_move(self, mods) -> None:
        x, y = self.to_doc(*self.mpos)
        if self.floating is not None:
            self.float_pos = (x - self.float_grab[0], y - self.float_grab[1])
            self.update_float()
            return
        dr = self.drag
        if not dr:
            return
        if dr["kind"] == "paint":
            lx, ly = dr["last"]
            if (lx, ly) != (x, y):
                self.stroke(lx, ly, x, y, dr["button"])
                dr["last"] = (x, y)
        elif dr["kind"] == "shape":
            self.doc.restore(dr["base"])
            sx, sy = dr["start"]
            self.shape(sx, sy, x, y, dr["button"], mods)
        elif dr["kind"] == "select":
            sx, sy = dr["start"]
            d = self.doc
            x0, y0, x1, y1 = raster.norm(sx, sy, x, y)
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(d.w - 1, x1), min(d.h - 1, y1)
            self.sel = (x0, y0, x1, y1) if x0 <= x1 and y0 <= y1 else None

    def canvas_up(self) -> None:
        if self.drag and self.drag["kind"] == "select" and self.sel:
            x0, y0, x1, y1 = self.sel
            self.say(f"Selected {x1 - x0 + 1} x {y1 - y0 + 1}.  Ctrl+C copy, Ctrl+X cut, drag to move.")
        self.drag = None

    # ------------------------------------------------------------------ floating pieces
    def start_float(self, clip: Clip, pos, grab, cancel_snapshot=None) -> None:
        self.floating = clip
        self.float_pos = pos
        self.float_grab = grab
        self.float_base = self.doc.snapshot()
        self.float_cancel = cancel_snapshot or self.float_base
        self.sel = None
        self.update_float()
        self.say("Floating: click to drop (Shift+click stamps), H/V flip, Esc/right-click cancel.")

    def update_float(self) -> None:
        self.doc.restore(self.float_base)
        self.doc.paste(self.floating, *self.float_pos)

    def drop_float(self, keep: bool = False) -> None:
        clip = self.floating
        x, y = self.float_pos
        if keep:
            self.doc.checkpoint()
            self.float_base = self.doc.snapshot()
            self.float_cancel = self.float_base
            return
        self.floating = None
        self.sel = (max(0, x), max(0, y), min(self.doc.w - 1, x + clip.w - 1), min(self.doc.h - 1, y + clip.h - 1))
        self.say("Dropped.")
        self.update_title()

    def cancel_float(self) -> None:
        if self.floating is None:
            return
        self.doc.restore(self.float_cancel)
        self.floating = None
        self.say("Cancelled.")

    def start_move(self, x: int, y: int) -> None:
        d = self.doc
        x0, y0, x1, y1 = self.sel
        before = d.snapshot()
        d.checkpoint()
        clip = d.copy(x0, y0, x1, y1)
        d.clear(x0, y0, x1, y1)
        self.start_float(clip, (x0, y0), (x - x0, y - y0), cancel_snapshot=before)

    # ------------------------------------------------------------------ edit commands
    def copy(self, cut: bool = False) -> None:
        d = self.doc
        if not self.sel:
            self.say("Nothing selected (S = select tool, Ctrl+A = everything).")
            return
        self.clip = d.copy(*self.sel)
        fmt = "text" if d.kind == "text" else "pixels"
        self.clip_text = self.export(fmt, region=self.sel, to_clipboard=True, quiet=True)
        if cut:
            d.checkpoint()
            d.clear(*self.sel)
        x0, y0, x1, y1 = self.sel
        self.say(f"{'Cut' if cut else 'Copied'} {x1 - x0 + 1} x {y1 - y0 + 1} (also on the clipboard as Python).")
        self.update_title()

    def paste(self) -> None:
        d = self.doc
        text = pyexport.get_clipboard()
        if self.clip is not None and self.clip.kind == d.kind and (not text or text == self.clip_text):
            clip = self.clip
        elif text.strip():
            info = pyexport.parse(text)
            if d.kind == "text" and info["kind"] == "pixel":
                info = dict(info, kind="rows")
            src = pyexport.build(info, as_pixels=d.kind == "pixel")
            if src.kind != d.kind:
                self.say("That clipboard content doesn't fit this kind of canvas.")
                return
            for k, v in src.legend.items():
                d.legend.setdefault(k, v)
            clip = src.copy(0, 0, src.w - 1, src.h - 1)
            if d.kind == "text":
                self.fonts.ensure_all(np.unique(src.ch))
        else:
            self.say("Clipboard is empty.")
            return
        d.checkpoint()
        x, y = self.to_doc(*self.mpos)
        if not d.in_bounds(x, y):
            x, y = 0, 0
        self.start_float(clip, (x, y), (0, 0))

    def select_all(self) -> None:
        self.sel = (0, 0, self.doc.w - 1, self.doc.h - 1)
        self.tool = "select"
        self.say("Selected everything.")

    def delete(self) -> None:
        if self.sel:
            self.doc.checkpoint()
            self.doc.clear(*self.sel)
            self.update_title()

    def undo(self, redo: bool = False) -> None:
        if self.floating is not None:
            self.cancel_float()
            return
        ok = self.doc.redo() if redo else self.doc.undo()
        self.say(("Redo" if redo else "Undo") if ok else "Nothing to " + ("redo" if redo else "undo"))
        self.sel = None if self.sel and not self.doc.in_bounds(self.sel[2], self.sel[3]) else self.sel
        self.update_title()

    def resize_prompt(self) -> None:
        d = self.doc
        def ok(v):
            try:
                w, h = (int(p) for p in v.lower().replace(" ", "").split("x"))
            except ValueError:
                return "Type it like 120x40"
            if not (1 <= w <= 1000 and 1 <= h <= 1000):
                return "1 to 1000 each"
            d.checkpoint()
            d.resize(w, h)
            self.sel = None
            self.center()
            self.update_title()
            return None
        unit = " (height in pixels)" if d.kind == "pixel" else ""
        self.dialogs.append(Prompt("RESIZE CANVAS", f"New size, width x height{unit}:", f"{d.w}x{d.h}", ok,
                                   allowed="0123456789xX "))

    def crop(self, region) -> None:
        if not region:
            self.say("Nothing to crop to.")
            return
        x0, y0, x1, y1 = region
        d = self.doc
        d.checkpoint()
        d.resize(x1 - x0 + 1, y1 - y0 + 1, -x0, -y0)
        self.sel = None
        self.center()
        self.update_title()
        self.say(f"Canvas is now {d.w} x {d.h}.")

    def layer_op(self, op: str) -> None:
        """Add / delete / move / merge layers (undoable)."""
        d = self.doc
        if self.floating is not None:
            self.drop_float()
        d.checkpoint()
        ok = {"add": d.add_layer, "delete": d.delete_layer, "up": lambda: d.move_layer(1),
              "down": lambda: d.move_layer(-1), "merge": d.merge_down}[op]()
        if not ok:
            d.undo_stack.pop()
            self.say({"add": "8 layers is the most.", "delete": "Can't delete the last layer.",
                      "merge": "Nothing below to merge into."}.get(op, "Can't move it further."))
        else:
            self.say({"add": "New layer added above.", "delete": "Layer deleted.", "up": "Layer moved up.",
                      "down": "Layer moved down.", "merge": "Merged into the layer below."}[op])
        self.update_title()

    def select_layer(self, i: int) -> None:
        d = self.doc
        if 0 <= i < len(d.layers):
            if self.floating is not None:
                self.drop_float()
            d.active = i
            self.say(f"Drawing on layer '{d.names[i]}'.")

    def toggle_layer(self, i: int) -> None:
        d = self.doc
        d.visible[i] = not d.visible[i]
        d.dirty = True

    def rename_layer(self, i: int | None = None) -> None:
        d = self.doc
        i = d.active if i is None else i

        def ok(v):
            if v.strip():
                d.names[i] = v.strip()[:12]
                d.dirty = True
        self.dialogs.append(Prompt("RENAME LAYER", "Layer name (12 characters):", d.names[i], ok, w=44))

    def clear_all(self) -> None:
        self.doc.checkpoint()
        self.doc.clear(0, 0, self.doc.w - 1, self.doc.h - 1)
        self.update_title()

    # ------------------------------------------------------------------ files
    def new(self) -> None:
        kind = self.doc.kind
        self.dialogs.append(NewCanvas(lambda k, w, h: self.set_doc(TextDoc(w, h) if k == "text" else PixelDoc(w, h)),
                                      kind, 80 if kind == "text" else 64, 30 if kind == "text" else 32))

    def open(self) -> None:
        ART_DIR.mkdir(exist_ok=True)

        def load(path):
            try:
                self.set_doc(Doc.load(Path(path)))
                if self.doc.kind == "text":
                    self.fonts.ensure_all(np.unique(self.doc.ch))
                self.say(f"Opened {path}")
            except Exception as exc:
                self.dialogs.append(Message("COULDN'T OPEN", f"{path}\n\n{exc}", 70, 12))

        def by_path():
            def ok(v):
                p = Path(v.strip().strip('"'))
                if not p.exists():
                    return "No such file."
                load(p)
            self.dialogs.append(Prompt("OPEN FILE", "Path to a .tpaint file:", str(ART_DIR) + os.sep, ok))
        self.dialogs.append(OpenFile(ART_DIR, load, by_path))

    def save(self, as_new: bool = False, then=None) -> None:
        d = self.doc
        if d.path and not as_new:
            try:
                d.save(d.path)
                self.say(f"Saved {d.path}")
                self.update_title()
                if then:
                    then()
            except OSError as exc:
                self.say(f"Save failed: {exc}")
            return
        ART_DIR.mkdir(exist_ok=True)

        def ok(v):
            v = v.strip()
            if not v:
                return "Give it a name."
            p = Path(v)
            if not p.is_absolute():
                p = ART_DIR / p
            if p.suffix != ".tpaint":
                p = p.with_suffix(".tpaint")
            d.save(p)
            self.say(f"Saved {p}")
            self.update_title()
            if then:
                then()
        self.dialogs.append(Prompt("SAVE AS", f"Name (saved in {ART_DIR.name}{os.sep}) or a full path:", d.name if d.path else "", ok))

    def import_clipboard(self) -> None:
        text = pyexport.get_clipboard()
        if not text.strip():
            self.say("The clipboard is empty - copy some Python or text first.")
            return
        info = pyexport.parse(text)

        def make(as_pixels: bool):
            doc = pyexport.build(info, as_pixels)
            doc.dirty = True
            self.set_doc(doc)
            self.export_name = info.get("name", "")
            if doc.kind == "text":
                self.fonts.ensure_all(np.unique(doc.ch))
            self.say(f"Imported {doc.w} x {doc.h} {doc.kind} art from the clipboard.")

        def go():
            if info["kind"] == "rows":
                self.dialogs.append(Choice(
                    "IMPORT", f"Found {len(info['rows'])} rows of text. Import them as:",
                    [("Text art", "text"), ("Pixel mask (1 char = 1 pixel)", "pixel"), ("Cancel", "cancel")],
                    lambda k: make(k == "pixel")))
            else:
                make(info["kind"] == "pixel")
        self.guard(go, "import")

    def png(self) -> None:
        EXPORT_DIR.mkdir(exist_ok=True)
        d = self.doc

        def ok(v):
            p = Path(v.strip())
            if not p.is_absolute():
                p = EXPORT_DIR / p
            if p.suffix.lower() != ".png":
                p = p.with_suffix(".png")
            con = tcod.console.Console(d.w, d.rows, order="F")
            self.render_doc(con.rgb, 0, 0, d.w, 0, d.rows, checker=False)
            img = self.fonts.tileset.render(con)            # tcod: console -> RGBA numpy image
            write_png(p, img)
            self.say(f"Wrote {p}")
        self.dialogs.append(Prompt("EXPORT PNG", f"File name (in {EXPORT_DIR.name}{os.sep}):", self.name + ".png", ok))

    # ------------------------------------------------------------------ export
    def export(self, fmt: str, region=None, to_clipboard=True, quiet=False) -> str:
        d = self.doc
        trim = self.settings["trim"] and region is None
        fn = {"chars": pyexport.export_chars, "text": pyexport.export_text,
              "pixels": pyexport.export_pixels, "mask": pyexport.export_mask}[fmt]
        try:
            code = fn(d, self.name, region, trim)
        except ValueError as exc:
            self.dialogs.append(Message("EXPORT FAILED", str(exc), 60, 10))
            return ""
        if to_clipboard:
            ok = pyexport.set_clipboard(code)
            if not quiet:
                lines = code.count("\n")
                self.say(f"Copied {lines} lines of Python ({fmt}) to the clipboard." if ok else
                         "Couldn't reach the clipboard - use Export > Save export to file.")
        return code

    def default_format(self) -> str:
        return "text" if self.doc.kind == "text" else "pixels"

    def export_file(self) -> None:
        EXPORT_DIR.mkdir(exist_ok=True)
        fmt = self.default_format()

        def ok(v):
            p = Path(v.strip())
            if not p.is_absolute():
                p = EXPORT_DIR / p
            if p.suffix != ".py":
                p = p.with_suffix(".py")
            code = self.export(fmt, to_clipboard=False)
            p.write_text("# -*- coding: utf-8 -*-\n" + code, encoding="utf-8")
            self.say(f"Wrote {p}")
        self.dialogs.append(Prompt("SAVE EXPORT", f"Python file (in {EXPORT_DIR.name}{os.sep}):",
                                   pyexport.ident(self.name).lower() + ".py", ok))

    def rename_export(self) -> None:
        def ok(v):
            self.export_name = pyexport.ident(v)
        self.dialogs.append(Prompt("VARIABLE NAME", "Name used for the exported Python variables:",
                                   pyexport.ident(self.name), ok))

    # ------------------------------------------------------------------ menus
    def menus(self) -> dict:
        d = self.doc
        text = d.kind == "text"
        has_sel = self.sel is not None
        s = self.settings
        return {
            "File": [("New...", "Ctrl+N", lambda: self.guard(self.new, "start a new canvas"), True),
                     ("Open...", "Ctrl+O", lambda: self.guard(self.open, "open another file"), True),
                     ("Save", "Ctrl+S", self.save, True),
                     ("Save as...", "Ctrl+Shift+S", lambda: self.save(as_new=True), True),
                     None,
                     ("Import from clipboard", "Ctrl+Shift+V", self.import_clipboard, True),
                     ("Export PNG image...", "", self.png, True),
                     None,
                     ("Quit", "Ctrl+Q", self.quit, True)],
            "Edit": [("Undo", "Ctrl+Z", self.undo, bool(d.undo_stack)),
                     ("Redo", "Ctrl+Y", lambda: self.undo(redo=True), bool(d.redo_stack)),
                     None,
                     ("Cut", "Ctrl+X", lambda: self.copy(cut=True), has_sel),
                     ("Copy", "Ctrl+C", self.copy, has_sel),
                     ("Paste", "Ctrl+V", self.paste, True),
                     ("Delete selection", "Del", self.delete, has_sel),
                     ("Select all", "Ctrl+A", self.select_all, True),
                     None,
                     ("Resize canvas...", "", self.resize_prompt, True),
                     ("Crop to selection", "", lambda: self.crop(self.sel), has_sel),
                     ("Trim canvas to the drawing", "", lambda: self.crop(d.bounds()), True),
                     ("Clear layer", "", self.clear_all, True),
                     None,
                     ("New layer", "", lambda: self.layer_op("add"), len(d.layers) < 8),
                     ("Delete layer", "", lambda: self.layer_op("delete"), len(d.layers) > 1),
                     ("Merge layer down", "", lambda: self.layer_op("merge"), d.active > 0),
                     ("Move layer up", "", lambda: self.layer_op("up"), d.active < len(d.layers) - 1),
                     ("Move layer down", "", lambda: self.layer_op("down"), d.active > 0),
                     ("Rename layer...", "", self.rename_layer, True)],
            "View": [(f"Simplified view  {'[on]' if s['compact'] else '[off]'}", "F2", self.toggle_compact, True),
                     (f"Tool bar  {'[pinned]' if s['show_tools'] else '[auto-hide]'}", "F3",
                      lambda: self.toggle_side("tools"), True),
                     (f"Colour panel  {'[pinned]' if s['show_panel'] else '[auto-hide]'}", "F4",
                      lambda: self.toggle_side("panel"), True),
                     (f"Fit grid to window  {'[on]' if s['fit'] else '[off]'}", "", self.toggle_fit, True),
                     None,
                     (f"Font: {self.fonts.name}...", "Ctrl+F", self.font_dialog, True),
                     ("Bigger font / zoom", "Ctrl+=", lambda: self.font_step(1), True),
                     ("Smaller font / zoom", "Ctrl+-", lambda: self.font_step(-1), True),
                     None,
                     (f"Checker background  {'[on]' if s['checker'] else '[off]'}", "K",
                      lambda: s.__setitem__("checker", not s["checker"]), True),
                     ("Centre view", "Home", self.center, True),
                     (f"Pixel-perfect scaling  {'[on]' if s['pixel_perfect'] else '[off]'}", "",
                      self.toggle_pixel_perfect, True),
                     (f"Snap window size  {'[on]' if s['snap_window'] else '[off]'}", "",
                      self.toggle_snap, True),
                     ("Fullscreen", "F11", self.toggle_fullscreen, True)],
            "Export": [("Copy Python: chars only", "", lambda: self.export("chars"), text),
                       ("Copy Python: full colour text art", "Ctrl+E", lambda: self.export("text"), text),
                       ("Copy Python: pixel rows + palette", "Ctrl+E", lambda: self.export("pixels"), not text),
                       ("Copy Python: pixel mask (1 char/colour)", "", lambda: self.export("mask"), not text),
                       ("Copy Python: selection only", "Ctrl+C",
                        lambda: self.export(self.default_format(), region=self.sel), has_sel),
                       None,
                       ("Save export to .py file...", "", self.export_file, True),
                       (f"Variable name: {pyexport.ident(self.name)}...", "", self.rename_export, True),
                       (f"Trim empty border  {'[on]' if s['trim'] else '[off]'}", "",
                        lambda: s.__setitem__("trim", not s["trim"]), True)],
            "Help": [("Keys, tools & export formats", "F1", self.help, True)],
        }

    def open_menu(self, name: str) -> None:
        x = next(x for n, x, _ in self.menu_titles if n == name)
        self.menu = Dropdown(x, 1, self.menus()[name])
        self.menu_name = name

    def help(self) -> None:
        self.dialogs.append(Message("HELP", HELP, min(100, self.sw - 4), min(48, self.sh - 2)))

    def quit(self) -> None:
        self.guard(lambda: setattr(self, "running", False), "quit")

    def set_font(self, face: str, size: int | None = None, scale: int | None = None) -> None:
        fm = FontManager(face, size or self.settings["font_size"], scale or self.settings["font_scale"])
        self.fonts = fm
        self.settings["font_face"] = fm.face
        self.settings["font_size"] = fm.size
        self.settings["font_scale"] = fm.scale
        self.request_snap()
        if self.context:
            self.context.change_tileset(fm.tileset)                  # tcod: hot-swap the font
        if self.doc.kind == "text":
            fm.ensure_all(np.unique(self.doc.ch))
        self.say(fm.error or f"Font: {fm.name}")

    def font_step(self, d: int) -> None:
        if fixed_size(self.fonts.face):            # bitmap fonts: whole-number zoom
            sc = max(SCALES[0], min(SCALES[-1], self.fonts.scale + d))
            self.set_font(self.fonts.face, scale=sc)
            return
        cur = self.fonts.size
        i = min(range(len(SIZES)), key=lambda k: abs(SIZES[k] - cur))
        self.set_font(self.fonts.face, SIZES[max(0, min(len(SIZES) - 1, i + d))])

    def native_size(self, face: str) -> tuple[int, int] | None:
        """A bitmap face's own cell size (for the picker), or None if unknown until loaded."""
        if face not in self.native:
            f = faces()[face]
            try:
                b = bitmap_font(f) if f.kind in ("fon", "dots") else None
                self.native[face] = (b.width, b.height) if b else None
            except Exception:
                self.native[face] = None
        return self.native[face]

    def font_options(self, face: str) -> list:
        if fixed_size(face):
            n = self.native_size(face)
            return [(f"{k}x zoom" + (f"   {n[0] * k} x {n[1] * k}" if n else ""), k) for k in SCALES]
        return [(f"{sz // 2:>2} x {sz:<2}", sz) for sz in SIZES]

    def font_current(self, face: str):
        if fixed_size(face):
            return self.fonts.scale if face == self.fonts.face else self.settings["font_scale"]
        return self.fonts.size if not fixed_size(self.fonts.face) else self.settings["font_size"]

    def font_dialog(self) -> None:
        fs = faces(refresh=True)                                     # picks up fonts dropped in fonts/
        names = [(n, f.group) for n, f in fs.items()]

        def pick(face, value):
            if fixed_size(face):
                self.set_font(face, scale=value)
            else:
                self.set_font(face, size=value)
        self.dialogs.append(FontPicker(names, self.font_options, self.font_current, self.fonts.face, pick))

    def toggle_fit(self) -> None:
        self.settings["fit"] = not self.settings["fit"]
        self.request_snap()
        self.say("The grid now fits the window." if self.settings["fit"] else "Fixed 160 x 54 grid.")

    def toggle_pixel_perfect(self) -> None:
        self.settings["pixel_perfect"] = not self.settings["pixel_perfect"]
        self.request_snap()
        self.say("Pixel-perfect: whole-number zoom only, never smaller than 1x."
                 if self.settings["pixel_perfect"] else "Free scaling.")

    def toggle_snap(self) -> None:
        self.settings["snap_window"] = not self.settings["snap_window"]
        self.request_snap()
        self.say("The window snaps to a clean size after you resize it." if self.settings["snap_window"]
                 else "Window snapping off.")

    def request_snap(self) -> None:
        self.snap_due = bool(self.settings["snap_window"])
        self.resized_at = time.time()

    # ---- the real window (main.py calls window_tick every frame)
    def pixels_needed(self) -> tuple[int, int]:
        """Smallest picture (in pixels) that shows every cell at 1x."""
        ts = self.fonts.tileset
        cols, rows = MIN_GRID[bool(self.settings["compact"])] if self.settings["fit"] else (SCREEN_W, SCREEN_H)
        return cols * ts.tile_width, rows * ts.tile_height

    @staticmethod
    def window_metrics(win) -> tuple[float, tuple[int, int] | None]:
        """(pixels per window unit, usable screen size in window units) via SDL."""
        from tcod.cffi import ffi, lib
        try:
            dens = float(lib.SDL_GetWindowPixelDensity(win.p)) or 1.0
        except Exception:
            dens = 1.0
        try:
            r = ffi.new("SDL_Rect*")
            if lib.SDL_GetDisplayUsableBounds(lib.SDL_GetDisplayForWindow(win.p), r):
                return dens, (int(r.w), int(r.h))
        except Exception:
            pass
        return dens, None

    def window_tick(self, context) -> None:
        win = context.sdl_window if context else None
        if win is None:
            return
        import tcod.sdl.video
        dens, screen = self.window_metrics(win)
        # pixel-perfect: the window may not shrink below 1x (only if 1x fits on the screen)
        need = self.pixels_needed()
        border = (16, 40)                                  # leave room for the title bar / frame
        want = (320, 200)
        if self.settings["pixel_perfect"]:
            nw, nh = int(np.ceil(need[0] / dens)), int(np.ceil(need[1] / dens))
            if screen is None or (nw <= screen[0] - border[0] and nh <= screen[1] - border[1]):
                want = (nw, nh)
        if want != self.min_size:
            try:
                win.min_size = want
                self.min_size = want
            except Exception:
                self.min_size = want
        if not self.snap_due or time.time() - self.resized_at < 0.3:
            return
        self.snap_due = False
        if win.flags & (tcod.sdl.video.WindowFlags.MAXIMIZED | tcod.sdl.video.WindowFlags.FULLSCREEN):
            return
        target = self.snap_target(win.size, dens, screen)
        if target and target != tuple(win.size):
            win.size = target
            self.say(f"Window snapped to {round(target[0] * dens)} x {round(target[1] * dens)} pixels.")

    def snap_target(self, size, dens: float, screen) -> tuple[int, int] | None:
        """Nearest clean window size: whole cells (grid fits the window) or a whole zoom step."""
        ts = self.fonts.tileset
        tw, th = ts.tile_width, ts.tile_height
        pw, ph = size[0] * dens, size[1] * dens
        maxw = (screen[0] - 16) * dens if screen else 1e9
        maxh = (screen[1] - 40) * dens if screen else 1e9
        if self.settings["fit"]:
            mw, mh = MIN_GRID[bool(self.settings["compact"])]
            cols = max(mw, int(round(pw / tw)))
            rows = max(mh, int(round(ph / th)))
            while cols > mw and cols * tw > maxw:
                cols -= 1
            while rows > mh and rows * th > maxh:
                rows -= 1
            tx, ty = cols * tw, rows * th
        else:
            cw, ch = SCREEN_W * tw, SCREEN_H * th
            k = max(1, int(round(min(pw / cw, ph / ch))))
            while k > 1 and (k * cw > maxw or k * ch > maxh):
                k -= 1
            if k == 1 and (cw > maxw or ch > maxh):
                return None                                 # even 1x doesn't fit: leave it be
            tx, ty = k * cw, k * ch
        return int(round(tx / dens)), int(round(ty / dens))

    def toggle_fullscreen(self) -> None:
        on = not self.settings["fullscreen"]
        self.settings["fullscreen"] = on
        w = self.context.sdl_window if self.context else None
        if w is not None:
            try:
                w.fullscreen = on
            except Exception:
                pass

    # ------------------------------------------------------------------ events
    def handle(self, ev) -> None:
        if isinstance(ev, tcod.event.Quit):
            self.quit()
            return
        if isinstance(ev, tcod.event.WindowResized):           # dragged by hand: snap when it settles
            self.request_snap()
            return
        if isinstance(ev, (tcod.event.MouseMotion, tcod.event.MouseButtonDown, tcod.event.MouseButtonUp,
                           tcod.event.MouseWheel)):
            pos = getattr(ev, "position", None)
            if pos is not None and not isinstance(ev, tcod.event.MouseWheel):
                self.mpos = (float(pos[0]), float(pos[1]))
                self.mcell = (int(np.floor(pos[0])), int(np.floor(pos[1])))
        if self.dialogs:
            dlg = self.dialogs[-1]
            if isinstance(ev, tcod.event.KeyDown):
                dlg.key(ev)
            elif isinstance(ev, tcod.event.TextInput):
                dlg.text(ev.text)
            elif isinstance(ev, (tcod.event.MouseMotion, tcod.event.MouseButtonDown, tcod.event.MouseWheel)):
                dlg.mouse(ev)
            if dlg.done and dlg in self.dialogs:
                self.dialogs.remove(dlg)
            return
        if self.menu is not None and self.menu_event(ev):
            return
        if isinstance(ev, tcod.event.KeyDown):
            self.key(ev)
        elif isinstance(ev, tcod.event.TextInput):
            self.typed(ev.text)
        elif isinstance(ev, tcod.event.MouseButtonDown):
            self.mouse_down(ev)
        elif isinstance(ev, tcod.event.MouseMotion):
            self.mouse_move(ev)
        elif isinstance(ev, tcod.event.MouseButtonUp):
            self.mouse_up(ev)
        elif isinstance(ev, tcod.event.MouseWheel):
            pos = self.mcell
            if self.in_view(pos):
                mods = tcod.event.get_modifier_state()
                if mods & Modifier.CTRL:
                    self.size = max(1, min(9, self.size - wheel(ev)))
                elif mods & Modifier.SHIFT:
                    self.pan(wheel(ev) * 4, 0)
                else:
                    self.pan(0, wheel(ev) * 3)
            elif (pos[0] >= self.panel_x and 1 <= pos[1] < 19 and self.doc.kind == "text"
                  and (self.settings["show_panel"] or self.peek == "panel")):
                self.glyph = tcod.tileset.CHARMAP_CP437[(tcod.tileset.CHARMAP_CP437.index(self.glyph)
                                                         if self.glyph in tcod.tileset.CHARMAP_CP437 else 0)
                                                        + wheel(ev) * 16 & 255]

    def menu_event(self, ev) -> bool:
        m = self.menu
        pos = ipos(ev) if not isinstance(ev, tcod.event.KeyDown) else None
        if isinstance(ev, tcod.event.KeyDown):
            names = [n for n, _, _ in self.menu_titles]
            if ev.sym == KeySym.ESCAPE:
                self.menu = None
            elif ev.sym == KeySym.DOWN:
                m.move(1)
            elif ev.sym == KeySym.UP:
                m.move(-1)
            elif ev.sym in (KeySym.LEFT, KeySym.RIGHT):
                i = names.index(self.menu_name) + (1 if ev.sym == KeySym.RIGHT else -1)
                self.open_menu(names[i % len(names)])
            elif ev.sym in (KeySym.RETURN, KeySym.KP_ENTER, KeySym.SPACE):
                self.run_menu(m.cursor)
            return True
        if isinstance(ev, tcod.event.MouseMotion):
            i = m.row_at(pos)
            if i is not None:
                m.cursor = i
            title = self.title_at(pos)
            if title and title != self.menu_name:
                self.open_menu(title)
            return True
        if isinstance(ev, tcod.event.MouseButtonDown):
            i = m.row_at(pos)
            if i is not None:
                self.run_menu(i)
            elif not m.inside(pos):
                title = self.title_at(pos)
                self.menu = None
                if title:
                    return True
            return True
        return isinstance(ev, (tcod.event.MouseButtonUp, tcod.event.MouseWheel, tcod.event.TextInput))

    def run_menu(self, i: int) -> None:
        item = self.menu.items[i]
        self.menu = None
        if item and item[3]:
            item[2]()

    def title_at(self, pos):
        if pos and pos[1] == 0:
            for n, x, w in self.menu_titles:
                if x <= pos[0] < x + w:
                    return n
        return None

    def key(self, ev) -> None:
        sym, mod = ev.sym, ev.mod
        ctrl, shift = bool(mod & Modifier.CTRL), bool(mod & Modifier.SHIFT)
        if self.caret is not None and not ctrl:
            if self.caret_key(ev):
                return
        if sym == KeySym.F11 or (sym == KeySym.RETURN and mod & Modifier.ALT):
            self.toggle_fullscreen()
            return
        if sym == KeySym.F1:
            self.help()
            return
        if sym in (KeySym.F2, KeySym.F3, KeySym.F4):
            {KeySym.F2: self.toggle_compact, KeySym.F3: lambda: self.toggle_side("tools"),
             KeySym.F4: lambda: self.toggle_side("panel")}[sym]()
            return
        if ctrl and sym in (KeySym.EQUALS, KeySym.PLUS, KeySym.KP_PLUS, KeySym.MINUS, KeySym.KP_MINUS):
            self.font_step(1 if sym in (KeySym.EQUALS, KeySym.PLUS, KeySym.KP_PLUS) else -1)
            return
        if ctrl and sym in (KeySym.UP, KeySym.DOWN):
            self.select_layer(self.doc.active + (1 if sym == KeySym.UP else -1))
            return
        if ctrl:
            act = {KeySym.Z: lambda: self.undo(redo=shift), KeySym.Y: lambda: self.undo(redo=True),
                   KeySym.C: self.copy, KeySym.X: lambda: self.copy(cut=True),
                   KeySym.V: self.import_clipboard if shift else self.paste,
                   KeySym.A: self.select_all, KeySym.S: lambda: self.save(as_new=shift),
                   KeySym.O: lambda: self.guard(self.open, "open another file"),
                   KeySym.N: lambda: self.guard(self.new, "start a new canvas"),
                   KeySym.E: lambda: self.export(self.default_format()), KeySym.Q: self.quit,
                   KeySym.F: self.font_dialog}.get(sym)
            if act:
                act()
            return
        if self.floating is not None:
            if sym == KeySym.ESCAPE:
                self.cancel_float()
            elif sym in (KeySym.H, KeySym.V):
                self.floating = self.floating.flipped(sym == KeySym.H)
                self.update_float()
            elif sym in (KeySym.RETURN, KeySym.KP_ENTER):
                self.drop_float()
            return
        if sym in TOOL_KEYS:
            self.tool = TOOL_KEYS[sym]
            self.caret = None
            self.say(next(n for t, _, n in TOOLS if t == self.tool))
        elif sym == KeySym.ESCAPE:
            self.sel, self.drag = None, None
        elif sym == KeySym.DELETE:
            self.delete()
        elif sym == KeySym.TAB:
            self.filled = not self.filled
        elif sym == KeySym.LEFTBRACKET:
            self.size = max(1, self.size - 1)
        elif sym == KeySym.RIGHTBRACKET:
            self.size = min(9, self.size + 1)
        elif sym == KeySym.M:
            if shift:
                self.mirror_y = not self.mirror_y
            else:
                self.mirror_x = not self.mirror_x
        elif sym == KeySym.K:
            self.settings["checker"] = not self.settings["checker"]
        elif sym == KeySym.X:
            self.fg, self.bg = self.bg, self.fg
            self.fg_none, self.bg_none = self.bg_none, self.fg_none
        elif sym == KeySym.HOME:
            self.center()
        elif sym in (KeySym.PAGEUP, KeySym.PAGEDOWN):
            cm = tcod.tileset.CHARMAP_CP437
            i = cm.index(self.glyph) if self.glyph in cm else 0
            self.glyph = cm[(i + (1 if sym == KeySym.PAGEDOWN else -1)) % 256]
        elif sym in (KeySym.LEFT, KeySym.RIGHT, KeySym.UP, KeySym.DOWN):
            step = 8 if shift else 2
            self.pan(*{KeySym.LEFT: (step, 0), KeySym.RIGHT: (-step, 0),
                       KeySym.UP: (0, step), KeySym.DOWN: (0, -step)}[sym])

    def caret_key(self, ev) -> bool:
        c = self.caret
        sym = ev.sym
        if sym == KeySym.ESCAPE:
            self.caret = None
        elif sym in (KeySym.RETURN, KeySym.KP_ENTER):
            c[0], c[1] = c[2], min(self.doc.h - 1, c[1] + 1)
        elif sym == KeySym.BACKSPACE:
            if c[0] > 0:
                c[0] -= 1
                self.doc.checkpoint() if self.caret_fresh else None
                self.caret_fresh = False
                self.doc.erase(np.array([c[0]]), np.array([c[1]]))
        elif sym == KeySym.LEFT:
            c[0] = max(0, c[0] - 1)
        elif sym == KeySym.RIGHT:
            c[0] = min(self.doc.w - 1, c[0] + 1)
        elif sym == KeySym.UP:
            c[1] = max(0, c[1] - 1)
        elif sym == KeySym.DOWN:
            c[1] = min(self.doc.h - 1, c[1] + 1)
        else:
            return sym not in (KeySym.F1, KeySym.F11)   # letters arrive as TextInput
        return True

    def typed(self, text: str) -> None:
        if self.caret is None or self.doc.kind != "text":
            return
        d, c = self.doc, self.caret
        if self.caret_fresh:
            d.checkpoint()
            self.caret_fresh = False
        for ch in text:
            if c[0] >= d.w:
                break
            self.fonts.ensure(ord(ch))
            d.put(np.array([c[0]]), np.array([c[1]]), ord(ch), self.fg, self.bg,
                  (not self.bg_none) if self.apply_bg else None)
            c[0] += 1
        self.update_title()

    def mouse_down(self, ev) -> None:
        pos = self.mcell
        btn = {tcod.event.MouseButton.LEFT: 1, tcod.event.MouseButton.RIGHT: 2,
               tcod.event.MouseButton.MIDDLE: 3}.get(ev.button, 0)
        title = self.title_at(pos)
        if title:
            self.open_menu(title)
            return
        if btn == 3:
            self.pan_from = (pos, tuple(self.off))
            return
        for rect, kind, data in reversed(self.hits):
            if hit(rect, pos):
                self.ui_click(kind, data, btn, pos)
                return
        if hit(self.peek_rect(), pos):           # empty part of a panel sliding over the canvas
            return
        if self.in_view(pos) and btn in (1, 2):
            self.canvas_down(btn, tcod.event.get_modifier_state())

    def mouse_move(self, ev) -> None:
        pos = self.mcell
        if self.pan_from:
            (sx, sy), (ox, oy) = self.pan_from
            self.off = [ox + pos[0] - sx, oy + pos[1] - sy]
            return
        if self.ui_drag:
            kind, data = self.ui_drag
            self.ui_click(kind, data, 1, pos, dragging=True)
            return
        self.update_peek()
        self.canvas_move(tcod.event.get_modifier_state())

    def mouse_up(self, ev) -> None:
        if ev.button == tcod.event.MouseButton.MIDDLE:
            self.pan_from = None
        self.ui_drag = None
        self.canvas_up()

    # ------------------------------------------------------------------ panel clicks
    def ui_click(self, kind: str, data, btn: int, pos, dragging: bool = False) -> None:
        mods = tcod.event.get_modifier_state()
        if kind == "tool":
            self.tool, self.caret = data, None
        elif kind == "toggle":
            setattr(self, data, not getattr(self, data))
        elif kind == "setting":
            self.settings[data] = not self.settings[data]
        elif kind == "size":
            self.size = max(1, min(9, self.size + data))
        elif kind == "glyph":
            x0, y0 = data
            i = (pos[1] - y0) * 16 + (pos[0] - x0) // 2
            if 0 <= i < 256:
                self.glyph = tcod.tileset.CHARMAP_CP437[i]
        elif kind == "swatch":
            if mods & Modifier.SHIFT:
                pal = list(self.settings["palette"])
                pal[data] = self.fg if btn == 1 else self.bg
                self.settings["palette"] = pal
                self.say(f"Palette slot {data + 1} set.")
                return
            col = tuple(self.settings["palette"][data])
            self.set_colour("fg" if btn == 1 else "bg", col)
        elif kind == "used":
            self.set_colour("fg" if btn == 1 else "bg", data)
        elif kind == "target":
            self.target = data
        elif kind == "none":
            if data == "fg":
                self.fg_none = not self.fg_none
            else:
                self.bg_none = not self.bg_none
        elif kind == "swap":
            self.fg, self.bg = self.bg, self.fg
            self.fg_none, self.bg_none = self.bg_none, self.fg_none
        elif kind == "slider":
            x0, w = data[1], data[2]
            v = int(round(max(0, min(w - 1, pos[0] - x0)) / (w - 1) * 255))
            col = list(self.fg if self.target == "fg" else self.bg)
            col[data[0]] = v
            self.set_colour(self.target, tuple(col))
            self.ui_drag = (kind, data)
        elif kind == "hex":
            cur = self.fg if self.target == "fg" else self.bg

            def ok(v):
                v = v.strip().lstrip("#")
                if len(v) != 6:
                    return "Six hex digits, like 7fd1c4"
                self.set_colour(self.target, tuple(int(v[i:i + 2], 16) for i in (0, 2, 4)))
            self.dialogs.append(Prompt("COLOUR", "Hex colour (rrggbb):", "%02x%02x%02x" % cur, ok,
                                       allowed="0123456789abcdefABCDEF#"))
        elif kind == "cmd":
            data()
        elif kind == "layer":
            if btn == 2:
                self.rename_layer(data)
            else:
                self.select_layer(data)
        elif kind == "eye":
            self.toggle_layer(data)
        elif kind == "layerop":
            self.layer_op(data)
        elif kind == "dock":
            self.toggle_side(data)

    def set_colour(self, which: str, col: tuple) -> None:
        if which == "fg":
            self.fg, self.fg_none = col, False
        else:
            self.bg, self.bg_none = col, False

    # ------------------------------------------------------------------ drawing
    def draw(self, con) -> None:
        self.t = time.time()
        self.hits = []
        if (con.width, con.height) != (self.sw, self.sh):     # the grid follows the window size
            self.sw, self.sh = con.width, con.height
            self.relayout()
        con.clear(bg=BG)
        self.draw_canvas(con)
        s = self.settings
        if s["show_tools"] or self.peek == "tools":
            self.draw_toolbar(con)
        else:
            self.draw_strip(con, 0, "►", "tools")
        if s["show_panel"] or self.peek == "panel":
            self.draw_panel(con)
        else:
            self.draw_strip(con, self.sw - 1, "◄", "panel")
        self.draw_menubar(con)
        self.draw_status(con)
        if self.menu:
            self.menu.draw(con)
        for dlg in self.dialogs:
            rgb = con.rgb
            rgb["fg"] = (rgb["fg"] * 0.5).astype("u1")
            rgb["bg"] = (rgb["bg"] * 0.5).astype("u1")
            dlg.draw(con)

    def render_doc(self, rgb, _sx: int, cx0: int, cx1: int, cy0: int, cy1: int, checker: bool) -> None:
        """Write doc cells [cx0:cx1] x [cy0:cy1] (console rows) into an rgb array slice.
        Draws the visible layers composited (Doc.flat)."""
        d = self.doc.flat()
        w, h = cx1 - cx0, cy1 - cy0
        if d.kind == "text":
            if checker:
                gx, gy = np.mgrid[cx0:cx1, cy0:cy1]
                back = np.where((((gx + gy) % 2) == 0)[..., None], (34, 36, 42), (26, 28, 33))
            else:
                back = np.zeros((w, h, 3), np.uint8)
            s = (slice(cx0, cx1), slice(cy0, cy1))
            ch = d.ch[s]
            self.fonts.ensure_all(np.unique(ch))
            rgb["ch"] = ch
            rgb["fg"] = d.fg[s]
            rgb["bg"] = np.where(d.bgon[s][..., None], d.bg[s], back).astype(np.uint8)
        else:
            py0, py1 = cy0 * 2, cy1 * 2
            gx, gy = np.mgrid[cx0:cx1, py0:py1]
            back = np.where((((gx // 1 + gy // 1) % 2) == 0)[..., None], (40, 42, 48), (28, 30, 35)) \
                if checker else np.zeros((w, py1 - py0, 3))
            col = np.where(d.on[cx0:cx1, py0:py1][..., None], d.rgb[cx0:cx1, py0:py1], back).astype(np.uint8)
            rgb["ch"] = ord("▀")
            rgb["fg"] = col[:, 0::2]
            rgb["bg"] = col[:, 1::2]

    def on_screen(self, x: int, y: int) -> bool:
        return self.view_x <= x < self.view_x + self.view_w and self.view_y <= y < self.view_y + self.view_h

    def draw_canvas(self, con) -> None:
        d = self.doc
        con.draw_rect(self.view_x, self.view_y, self.view_w, self.view_h, ord(" "), bg=(10, 11, 14))
        ox, oy = self.origin()
        if self.compact:
            # simplified view: no line frame, just a one-cell tinted margin round the canvas
            x0, y0 = max(self.view_x, ox - 1), max(self.view_y, oy - 1)
            x1 = min(self.view_x + self.view_w, ox + d.w + 1)
            y1 = min(self.view_y + self.view_h, oy + d.rows + 1)
            if x0 < x1 and y0 < y1:
                con.draw_rect(x0, y0, x1 - x0, y1 - y0, ord(" "), bg=(30, 34, 42))
        cx0, cx1 = max(0, self.view_x - ox), min(d.w, self.view_x + self.view_w - ox)
        cy0, cy1 = max(0, self.view_y - oy), min(d.rows, self.view_y + self.view_h - oy)
        if cx0 < cx1 and cy0 < cy1:
            # tcod: console.rgb is a numpy view, so the whole visible canvas is a few array writes
            view = con.rgb[ox + cx0:ox + cx1, oy + cy0:oy + cy1]
            self.render_doc(view, 0, cx0, cx1, cy0, cy1, self.settings["checker"])
        if not self.compact:
            # frame round the canvas
            for x in range(ox - 1, ox + d.w + 1):
                for y in (oy - 1, oy + d.rows):
                    if self.on_screen(x, y):
                        con.print(x, y, "─" if ox <= x < ox + d.w else "·", fg=FRAME)
            for y in range(oy, oy + d.rows):
                for x in (ox - 1, ox + d.w):
                    if self.on_screen(x, y):
                        con.print(x, y, "│", fg=FRAME)
        # selection (marching ants)
        sel = self.sel
        if self.floating is not None:
            x, y = self.float_pos
            sel = (x, y, x + self.floating.w - 1, y + self.floating.h - 1)
        if sel:
            x0, y0, x1, y1 = sel
            if d.kind == "pixel":
                y0, y1 = y0 // 2, y1 // 2
            phase = int(self.t * 6)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    if x in (x0, x1) or y in (y0, y1):
                        sx, sy = ox + x, oy + y
                        if self.on_screen(sx, sy):
                            cell = con.rgb[sx, sy]
                            on = (x + y + phase) % 4 < 2
                            ant = np.array((255, 255, 255) if on else (255, 60, 200))
                            # blend both halves so the outline shows over pixel art too
                            cell["bg"] = (cell["bg"] * 0.35 + ant * 0.65).astype(np.uint8)
                            cell["fg"] = (cell["fg"] * 0.5 + ant * 0.5).astype(np.uint8)
        # hover + caret
        mx, my = self.mcell
        if self.in_view(self.mcell) and not self.dialogs and not self.menu:
            cell = con.rgb[mx, my]
            cell["bg"] = np.clip(cell["bg"].astype(int) + (40, 40, 40), 0, 255)
        if self.caret is not None:
            sx, sy = ox + self.caret[0], oy + self.caret[1]
            if self.on_screen(sx, sy) and int(self.t * 3) % 2:
                con.rgb[sx, sy]["bg"] = (200, 200, 200)
                con.rgb[sx, sy]["fg"] = (0, 0, 0)

    def draw_menubar(self, con) -> None:
        con.draw_rect(0, 0, self.sw, 1, ord(" "), bg=(30, 34, 42))
        x = 1
        self.menu_titles = []
        for name in ("File", "Edit", "View", "Export", "Help"):
            w = len(name) + 2
            open_ = self.menu is not None and self.menu_name == name
            hover = self.mcell[1] == 0 and x <= self.mcell[0] < x + w
            con.print(x, 0, f" {name} ", fg=HI_FG if open_ or hover else TEXT,
                      bg=HI_BG if open_ or hover else (30, 34, 42))
            self.menu_titles.append((name, x, w))
            x += w + (0 if self.compact else 1)
        d = self.doc
        star = "*" if d.dirty else ""
        if self.compact:
            info = f"{d.names[d.active]} · {d.name}{star} · {d.w}x{d.h} "
        else:
            info = (f"layer {d.active + 1}/{len(d.layers)} {d.names[d.active]}  ·  {d.name}{star}"
                    f"  ·  {d.w} x {d.h} {'text' if d.kind == 'text' else 'pixels'} ")
        if self.sw - len(info) - 1 > x:
            con.print(self.sw - len(info) - 1, 0, info, fg=DIM, bg=(30, 34, 42))

    def dock_button(self, con, x: int, y: int, side: str) -> None:
        """The little arrow on a side panel: hide it (auto-hide), or pin it open again while it peeks."""
        pinned = self.settings["show_" + side]
        arrow = ("◄" if pinned else "►") if side == "tools" else ("►" if pinned else "◄")
        hot = hit((x, y, 1, 1), self.mcell)
        con.print(x, y, arrow, fg=HI_FG if hot else ACCENT, bg=HI_BG if hot else PANEL)
        self.hits.append(((x, y, 1, 1), "dock", side))

    def draw_strip(self, con, x: int, arrow: str, side: str) -> None:
        """A hidden panel leaves a 1-cell strip: hover it to peek at the panel, click to pin it."""
        con.draw_rect(x, 1, 1, self.sh - 2, ord(" "), bg=PANEL)
        for y in (1, self.sh // 2):
            con.print(x, y, arrow, fg=ACCENT, bg=PANEL)
        self.hits.append(((x, 1, 1, self.sh - 2), "dock", side))

    def draw_toolbar(self, con) -> None:
        c, tw = self.compact, self.tool_w
        if c:                                   # simplified: no frame, no blank rows, short labels
            con.draw_rect(0, 1, tw, self.sh - 2, ord(" "), bg=PANEL)
            con.print(0, 1, "TOOLS", fg=DIM, bg=PANEL)
            self.dock_button(con, tw - 1, 1, "tools")
            lx, kx, y, gap = 0, 0, 2, 0
        else:
            box(con, 0, 1, tw, self.sh - 2, "TOOLS")
            self.dock_button(con, tw - 3, 1, "tools")
            lx, kx, y, gap = 1, 2, 3, 1
        iw = tw - 2 * lx
        for tool, key, name in TOOLS:
            sel = tool == self.tool
            hot = hit((lx, y, iw, 1), self.mcell)
            bg = HI_BG if sel else ((36, 42, 52) if hot else PANEL)
            con.draw_rect(lx, y, iw, 1, ord(" "), bg=bg)
            con.print(kx, y, key, fg=ACCENT if not sel else HI_FG, bg=bg)
            con.print(kx + 2, y, name[: tw - kx - 2], fg=HI_FG if sel else TEXT, bg=bg)
            self.hits.append(((lx, y, iw, 1), "tool", tool))
            y += 1
        y += gap
        con.print(kx, y, "OPTIONS", fg=ACCENT if not c else DIM, bg=PANEL)
        y += 1
        opts = [("filled", "Filled  Tab"), ("mirror_x", "Mirror X  M"), ("mirror_y", "Mirror Y  ⇧M")]
        if c:
            opts = [("filled", "Filled Tab"), ("mirror_x", "Mirror X M"), ("mirror_y", "Mirror Y ⇧M")]
        if self.doc.kind == "text":
            opts += [("apply_glyph", "Glyph"), ("apply_fg", "FG colour"), ("apply_bg", "BG colour")]
        for attr, label in opts:
            on = getattr(self, attr)
            con.print(kx, y, "■" if on else "□", fg=ACCENT if on else DIM, bg=PANEL)
            con.print(kx + 2, y, label, fg=TEXT, bg=PANEL)
            self.hits.append(((lx, y, iw, 1), "toggle", attr))
            y += 1
        y += gap
        con.print(kx, y, f"Brush {self.size}", fg=TEXT, bg=PANEL)
        self.hits.append((button(con, kx + (7 if c else 8), y, "-"), "size", -1))
        self.hits.append((button(con, kx + (10 if c else 11), y, "+"), "size", 1))
        y += 1 + gap
        con.print(kx, y, "■" if self.settings["checker"] else "□", fg=ACCENT, bg=PANEL)
        con.print(kx + 2, y, "Checker  K" if not c else "Checker K", fg=TEXT, bg=PANEL)
        self.hits.append(((lx, y, iw, 1), "setting", "checker"))
        y += 1
        for row in ((("Undo", self.undo), ("Redo", lambda: self.undo(redo=True))),
                    (("Copy", lambda: self.export(self.default_format())), ("Help", self.help))):
            x = lx
            for label, cmd in row:
                r = button(con, x, y, label, hot=hit((x, y, len(label) + 2, 1), self.mcell))
                self.hits.append((r, "cmd", cmd))
                x += r[2] + 1
            y += 1
        y += gap
        y = self.draw_layers(con, y, lx, iw)
        if c or y >= self.sh - 6:
            return                              # the status bar names the tool; tips need room
        y = self.sh - 6
        tips = {"pencil": "L: primary\nR: secondary\n[ ] size", "eraser": "drag to erase\n[ ] size",
                "cpencil": "solid colour\nunder symbols\nR: remove", "line": "drag\nShift: 45°", "rect": "drag\nShift: square\nTab: filled",
                "ellipse": "drag\nShift: circle\nTab: filled", "fill": "click a region",
                "picker": "L: primary\nR: secondary\n(or Alt+click)", "text": "click, then type\nEnter: newline\nEsc: done",
                "select": "drag a box\ndrag inside: move\nCtrl+C / X / V"}
        for i, line in enumerate(tips[self.tool].split("\n")):
            con.print(2, y + i, line, fg=DIM, bg=PANEL)

    def draw_layers(self, con, y: int, lx: int = 1, iw: int = 14) -> int:
        """Layer list, top layer first. Click a name to draw on it, the eye to show/hide it,
        right-click to rename. Returns the next free row."""
        d = self.doc
        con.print(lx, y, "LAYERS", fg=ACCENT if not self.compact else DIM, bg=PANEL)
        con.print(lx + 7, y, "^↑↓", fg=DIM, bg=PANEL)
        y += 1
        for i in reversed(range(len(d.layers))):
            sel = i == d.active
            hot = hit((lx, y, iw, 1), self.mcell)
            bg = HI_BG if sel else ((36, 42, 52) if hot else PANEL)
            con.draw_rect(lx, y, iw, 1, ord(" "), bg=bg)
            con.print(lx, y, "◉" if d.visible[i] else "○", fg=ACCENT if d.visible[i] else DIM, bg=bg)
            con.print(lx + 2, y, f"{i + 1} {d.names[i]}"[: iw - 2],
                      fg=HI_FG if sel else (TEXT if d.visible[i] else DIM), bg=bg)
            self.hits.append(((lx + 2, y, iw - 2, 1), "layer", i))
            self.hits.append(((lx, y, 2, 1), "eye", i))
            y += 1
        x = lx
        for label, op in (("+", "add"), ("-", "delete"), ("↑", "up"), ("↓", "down")):
            r = button(con, x, y, label, hot=hit((x, y, 3, 1), self.mcell))
            self.hits.append((r, "layerop", op))
            x += 3
        y += 1
        r = button(con, lx, y, "Merge↓", hot=hit((lx, y, 8, 1), self.mcell))
        self.hits.append((r, "layerop", "merge"))
        return y + 1

    def draw_panel(self, con) -> None:
        x0, c = self.panel_x, self.compact
        d = self.doc
        title = "GLYPHS" if d.kind == "text" else "GLYPHS (text art only)"
        if c:
            con.draw_rect(x0, 1, self.panel_w, self.sh - 2, ord(" "), bg=PANEL)
            con.print(x0 + 1, 1, title, fg=DIM, bg=PANEL)
            self.dock_button(con, x0 + self.panel_w - 1, 1, "panel")
            gx = x0 + 1
        else:
            box(con, x0, 1, self.panel_w, 19, title)
            self.dock_button(con, x0 + self.panel_w - 3, 1, "panel")
            gx = x0 + 2
        gy = 2
        cm = tcod.tileset.CHARMAP_CP437
        for i, cp in enumerate(cm):
            x, y = gx + (i % 16) * 2, gy + i // 16
            sel = cp == self.glyph
            hot = self.mcell == (x, y) or self.mcell == (x + 1, y)
            fg = HI_FG if sel else (TEXT if d.kind == "text" else DIM)
            bg = HI_BG if sel else ((40, 46, 58) if hot else PANEL)
            con.print(x, y, chr(cp), fg=fg, bg=bg)
            con.print(x + 1, y, " ", bg=bg)
        if d.kind == "text":
            self.hits.append(((gx, gy, 32, 16), "glyph", (gx, gy)))
        con.print(gx, 18, f"glyph {chr(self.glyph)!r} U+{self.glyph:04X}  PgUp/PgDn"[:32], fg=DIM, bg=PANEL)

        if c:
            con.print(gx, 19, "COLOURS", fg=DIM, bg=PANEL)
            y = 20
        else:
            box(con, x0, 20, self.panel_w, self.sh - 21, "COLOURS")
            y = 21
        for which, col, none, label in (("fg", self.fg, self.fg_none, "PRIMARY  L"),
                                        ("bg", self.bg, self.bg_none, "SECONDARY  R")):
            x = gx if which == "fg" else gx + 17
            if none:
                for i in range(6):
                    for j in range(2):
                        con.print(x + i, y + 1 + j, "░" if (i + j) % 2 else " ", fg=(90, 90, 90), bg=(40, 40, 40))
            else:
                con.draw_rect(x, y + 1, 6, 2, ord(" "), bg=col)
            if d.kind == "text" and which == "fg":
                con.print(x + 2, y + 1, chr(self.glyph), fg=col, bg=None if self.bg_none else self.bg)
            tgt = self.target == which
            con.print(x, y, label, fg=ACCENT if tgt else TEXT, bg=PANEL)
            self.hits.append(((x, y, 15, 3), "target", which))
            self.hits.append((button(con, x + 7, y + 2, "none", on=none), "none", which))
        self.hits.append((button(con, gx + 7, y + 1, "⇄X"), "swap", None))
        if not c:
            con.print(gx, y + 3, "click a swatch to edit it below", fg=DIM, bg=PANEL)
        # palette
        y += 3 if c else 4
        con.print(gx, y, "PALETTE  L/R pick ⇧click=store", fg=DIM, bg=PANEL)
        pal = self.settings["palette"]
        for i, col in enumerate(pal[:64]):
            x, yy = gx + (i % 16) * 2, y + 1 + i // 16
            con.draw_rect(x, yy, 2, 1, ord(" "), bg=tuple(col))
            self.hits.append(((x, yy, 2, 1), "swatch", i))
        # RGB sliders
        y += 5 if c else 6
        cur = self.fg if self.target == "fg" else self.bg
        con.print(gx, y, f"EDITING {'PRIMARY' if self.target == 'fg' else 'SECONDARY'}", fg=ACCENT, bg=PANEL)
        for ci, name in enumerate("RGB"):
            yy = y + 1 + ci
            con.print(gx, yy, name, fg=TEXT, bg=PANEL)
            w = 24
            for i in range(w):
                col = list(cur)
                col[ci] = int(i / (w - 1) * 255)
                con.print(gx + 2 + i, yy, " ", bg=tuple(col))
            k = int(round(cur[ci] / 255 * (w - 1)))
            con.print(gx + 2 + k, yy, "│", fg=(255, 255, 255) if sum(cur) < 400 else (0, 0, 0),
                      bg=None)
            con.print(gx + 27, yy, f"{cur[ci]:>3}", fg=TEXT, bg=PANEL)
            self.hits.append(((gx + 2, yy, w, 1), "slider", (ci, gx + 2, w)))
        y += 4 if c else 5
        self.hits.append((button(con, gx, y, f"#{cur[0]:02x}{cur[1]:02x}{cur[2]:02x} edit"), "hex", None))
        # colours used in the art
        y += 2
        con.print(gx, y, "USED IN THIS ART", fg=DIM, bg=PANEL)
        if self.used_cache[0] != (id(d), len(d.undo_stack), len(d.redo_stack), int(self.t * 2)):
            self.used_cache = ((id(d), len(d.undo_stack), len(d.redo_stack), int(self.t * 2)), d.colours()[:32])
        for i, col in enumerate(self.used_cache[1]):
            x, yy = gx + (i % 16) * 2, y + 1 + i // 16
            con.draw_rect(x, yy, 2, 1, ord(" "), bg=col)
            self.hits.append(((x, yy, 2, 1), "used", col))
        if c:
            return
        # quick help, as much as fits
        y += 4
        lines = ["Ctrl+E  copy as Python",
                 "Ctrl+C  copy selection (+Python)",
                 "Ctrl+V  paste (also Python text)",
                 "Ctrl+⇧V import clipboard",
                 "Alt+click  pick colour",
                 "Middle-drag / wheel  pan",
                 "F2 simplified  F3/F4 hide panels",
                 "F1  full help"]
        for i, line in enumerate(lines):
            if y + i < self.sh - 2:
                con.print(gx, y + i, line, fg=DIM, bg=PANEL)

    def draw_status(self, con) -> None:
        sy = self.sh - 1
        con.draw_rect(0, sy, self.sw, 1, ord(" "), bg=(30, 34, 42))
        d = self.doc
        x, y = self.to_doc(*self.mpos)
        pos = f"{x},{y}" if d.in_bounds(x, y) and self.in_view(self.mcell) else "-"
        extra = ""
        if self.sel:
            x0, y0, x1, y1 = self.sel
            extra = f"  sel {x1 - x0 + 1}x{y1 - y0 + 1}"
        if self.drag and self.drag["kind"] == "shape":
            sx, sy0 = self.drag["start"]
            extra += f"  {abs(x - sx) + 1}x{abs(y - sy0) + 1}"
        mirror = ("  mirror " + ("X" if self.mirror_x else "") + ("Y" if self.mirror_y else "")) \
            if self.mirror_x or self.mirror_y else ""
        left = f" {pos:>9}  {next(n for t, _, n in TOOLS if t == self.tool)}{extra}{mirror}"
        con.print(0, sy, left, fg=TEXT, bg=(30, 34, 42))
        age = time.time() - self.status_t
        if age < 8:
            con.print(44, sy, self.status[: self.sw - 46], fg=WARN if age < 1.5 else TEXT, bg=(30, 34, 42))


def write_png(path: Path, img: np.ndarray) -> None:
    """Minimal PNG writer (RGBA) so PNG export doesn't need Pillow."""
    import struct
    import zlib
    h, w = img.shape[:2]
    raw = b"".join(b"\x00" + np.ascontiguousarray(img[y]).tobytes() for y in range(h))

    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
