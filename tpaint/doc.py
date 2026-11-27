"""Documents: what you're drawing, with layers, undo/redo and copy/paste regions.

Two kinds:

TextDoc   one glyph per cell, each with a foreground colour and an optional background colour
          (bgon False = no background = transparent, exported as "no colour").
PixelDoc  half-block pixel art: every console cell shows two square pixels stacked (▀ with
          fg = top pixel, bg = bottom pixel), so the drawing is `w` x `h` pixels where h is
          twice the number of console rows. Pixels are an RGB colour or transparent (on=False).

LAYERS. A document is a stack of layers (index 0 = bottom). Each layer is a dict of arrays
(the FIELDS). The attributes doc.ch / doc.fg / ... are properties that point at the ACTIVE
layer, so every tool edits the active layer without knowing layers exist. What you see and
what gets exported is `flat()`, the visible layers composited:

  text   a layer's background colour covers what's under it; a glyph replaces the glyph
         below but keeps the background below - and a full block '█' counts as background
         too, so symbols drawn on a higher layer sit on top of solid colour painted below.
  pixel  opaque pixels cover the ones below.

All arrays are indexed [x, y] (like tcod's own arrays). Files are .tpaint, a numpy .npz.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

UNDO_LIMIT = 200
MAX_LAYERS = 8
DEFAULT_FG = (230, 230, 230)
BLOCK = ord("█")
SPACE = ord(" ")


@dataclass
class Clip:
    """A rectangular piece of one layer (internal clipboard / floating paste)."""
    kind: str
    arrays: dict
    mask: np.ndarray          # which cells carry content (empty ones paste transparent)

    @property
    def w(self) -> int:
        return self.mask.shape[0]

    @property
    def h(self) -> int:
        return self.mask.shape[1]

    def flipped(self, horizontal: bool) -> "Clip":
        s = (slice(None, None, -1), slice(None)) if horizontal else (slice(None), slice(None, None, -1))
        return Clip(self.kind, {k: v[s].copy() for k, v in self.arrays.items()}, self.mask[s].copy())


def _field(name: str) -> property:
    """doc.<name> -> the active layer's array."""
    def get(self):
        return self.layers[self.active][name]

    def put(self, value):
        self.layers[self.active][name] = value
    return property(get, put)


class Doc:
    kind = "?"
    FIELDS: tuple = ()
    DEFAULT_LAYERS: tuple = ("Layer 1",)

    def __init__(self, w: int, h: int, layers: tuple | None = None):
        self.w, self.h = w, h
        self.path: Path | None = None
        self.dirty = False
        self.legend: dict = {}         # colour -> character, kept from imported masks for export
        self.undo_stack: list = []
        self.redo_stack: list = []
        names = layers or self.DEFAULT_LAYERS
        self.names = list(names)
        self.visible = [True] * len(names)
        self.active = len(names) - 1
        self.layers = [self.new_layer() for _ in names]

    # ------------------------------------------------------------------ basics
    @property
    def name(self) -> str:
        return self.path.stem if self.path else "untitled"

    @property
    def rows(self) -> int:
        """Console rows needed to show the document."""
        return self.h

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.w and 0 <= y < self.h

    def arrays(self) -> dict:
        return {f: getattr(self, f) for f in self.FIELDS}

    def new_layer(self) -> dict:
        raise NotImplementedError

    # ------------------------------------------------------------------ layers
    def add_layer(self, name: str | None = None) -> bool:
        if len(self.layers) >= MAX_LAYERS:
            return False
        self.active += 1
        self.layers.insert(self.active, self.new_layer())
        self.names.insert(self.active, name or f"Layer {len(self.layers)}")
        self.visible.insert(self.active, True)
        return True

    def delete_layer(self) -> bool:
        if len(self.layers) <= 1:
            return False
        for lst in (self.layers, self.names, self.visible):
            del lst[self.active]
        self.active = max(0, self.active - 1)
        return True

    def move_layer(self, by: int) -> bool:
        j = self.active + by
        if not 0 <= j < len(self.layers):
            return False
        for lst in (self.layers, self.names, self.visible):
            lst[self.active], lst[j] = lst[j], lst[self.active]
        self.active = j
        return True

    def merge_down(self) -> bool:
        if self.active == 0:
            return False
        below = self.active - 1
        self.layers[below] = self.composite([self.layers[below], self.layers[self.active]])
        for lst in (self.layers, self.names, self.visible):
            del lst[self.active]
        self.active = below
        return True

    def composite(self, layers: list[dict]) -> dict:
        raise NotImplementedError

    def flat(self) -> "Doc":
        """A one-layer document of the visible layers, composited - what you see/export."""
        out = type(self)(self.w, self.h, layers=("flat",))
        shown = [l for l, v in zip(self.layers, self.visible) if v]
        out.layers = [self.composite(shown) if shown else out.new_layer()]
        out.legend = self.legend
        out.path = self.path
        return out

    # ------------------------------------------------------------------ undo
    def snapshot(self):
        return (self.w, self.h, [{f: a.copy() for f, a in l.items()} for l in self.layers],
                list(self.names), list(self.visible), self.active)

    def restore(self, snap) -> None:
        self.w, self.h, layers, names, visible, active = snap
        self.layers = [{f: a.copy() for f, a in l.items()} for l in layers]
        self.names, self.visible, self.active = list(names), list(visible), active

    def checkpoint(self) -> None:
        """Call before every change."""
        self.undo_stack.append(self.snapshot())
        if len(self.undo_stack) > UNDO_LIMIT:
            del self.undo_stack[0]
        self.redo_stack.clear()
        self.dirty = True

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(self.snapshot())
        self.restore(self.undo_stack.pop())
        self.dirty = True
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(self.snapshot())
        self.restore(self.redo_stack.pop())
        self.dirty = True
        return True

    # ------------------------------------------------------------------ regions
    def content(self) -> np.ndarray:
        """Bool mask of cells that hold something on the active layer."""
        raise NotImplementedError

    def bounds(self) -> tuple[int, int, int, int] | None:
        """(x0, y0, x1, y1) inclusive box round everything drawn on any layer, or None."""
        keep = self.active
        mask = np.zeros((self.w, self.h), bool)
        for i in range(len(self.layers)):
            self.active = i
            mask |= self.content()
        self.active = keep
        xs, ys = np.nonzero(mask)
        if not len(xs):
            return None
        return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())

    def copy(self, x0: int, y0: int, x1: int, y1: int) -> Clip:
        s = (slice(x0, x1 + 1), slice(y0, y1 + 1))
        return Clip(self.kind, {f: getattr(self, f)[s].copy() for f in self.FIELDS}, self.content()[s].copy())

    def clear(self, x0: int, y0: int, x1: int, y1: int) -> None:
        raise NotImplementedError

    def paste(self, clip: Clip, x: int, y: int, transparent: bool = True) -> None:
        if clip.kind != self.kind:
            return
        for cx in range(clip.w):
            tx = x + cx
            if not 0 <= tx < self.w:
                continue
            for cy in range(clip.h):
                ty = y + cy
                if not 0 <= ty < self.h or (transparent and not clip.mask[cx, cy]):
                    continue
                for f in self.FIELDS:
                    getattr(self, f)[tx, ty] = clip.arrays[f][cx, cy]

    def resize(self, w: int, h: int, ox: int = 0, oy: int = 0) -> None:
        """New size for every layer; the old picture is placed at (ox, oy) in the new one."""
        keep = self.active
        olds = []
        for i in range(len(self.layers)):
            self.active = i
            olds.append(self.copy(0, 0, self.w - 1, self.h - 1))
        self.w, self.h = w, h
        if self.kind == "pixel":
            self.h += self.h % 2
        self.layers = [self.new_layer() for _ in olds]
        for i, old in enumerate(olds):
            self.active = i
            self.paste(old, ox, oy, transparent=False)
        self.active = keep

    def blank(self) -> None:
        self.layers[self.active] = self.new_layer()

    def colours(self) -> list[tuple]:
        """Distinct colours used, most common first."""
        raise NotImplementedError

    # ------------------------------------------------------------------ files
    def save(self, path: Path) -> None:
        meta = {"kind": self.kind, "w": self.w, "h": self.h, "names": self.names, "visible": self.visible,
                "active": self.active, "legend": [[list(k), v] for k, v in self.legend.items()]}
        arrays = {f"L{i}_{f}": a for i, l in enumerate(self.layers) for f, a in l.items()}
        with open(path, "wb") as f:
            np.savez_compressed(f, meta=np.array(json.dumps(meta)), **arrays)
        self.path = Path(path)
        self.dirty = False

    @staticmethod
    def load(path: Path) -> "Doc":
        with np.load(path, allow_pickle=False) as z:
            meta = json.loads(str(z["meta"]))
            cls = TextDoc if meta["kind"] == "text" else PixelDoc
            names = meta.get("names") or ["Layer 1"]
            doc = cls(meta["w"], meta["h"], layers=tuple(names))
            if "names" in meta:
                doc.layers = [{f: z[f"L{i}_{f}"].copy() for f in cls.FIELDS} for i in range(len(names))]
                doc.visible = list(meta.get("visible", [True] * len(names)))
                doc.active = min(meta.get("active", 0), len(names) - 1)
            else:                                    # files saved before layers existed
                doc.layers = [{f: z[f].copy() for f in cls.FIELDS}]
                doc.active = 0
        doc.legend = {tuple(k): v for k, v in meta.get("legend", [])}
        doc.path = Path(path)
        return doc


class TextDoc(Doc):
    kind = "text"
    FIELDS = ("ch", "fg", "bg", "bgon")
    DEFAULT_LAYERS = ("Colour", "Symbols")
    ch, fg, bg, bgon = _field("ch"), _field("fg"), _field("bg"), _field("bgon")

    def new_layer(self) -> dict:
        fg = np.zeros((self.w, self.h, 3), np.uint8)
        fg[...] = DEFAULT_FG
        return {"ch": np.full((self.w, self.h), SPACE, np.int32), "fg": fg,
                "bg": np.zeros((self.w, self.h, 3), np.uint8), "bgon": np.zeros((self.w, self.h), bool)}

    def composite(self, layers: list[dict]) -> dict:
        out = self.new_layer()
        for l in layers:
            glyph = l["ch"] != SPACE
            block = l["ch"] == BLOCK
            # background colour (and solid blocks) cover what's below
            out["ch"][l["bgon"]] = SPACE
            out["bg"][l["bgon"]] = l["bg"][l["bgon"]]
            out["bgon"] |= l["bgon"]
            out["bg"][block] = l["fg"][block]
            out["bgon"] |= block
            # glyphs replace the glyph below, keeping the background below
            out["ch"][glyph] = l["ch"][glyph]
            out["fg"][glyph] = l["fg"][glyph]
        return out

    def content(self) -> np.ndarray:
        return (self.ch != SPACE) | self.bgon

    def put(self, xs, ys, glyph: int | None, fg, bg, bgon: bool | None) -> None:
        """Paint cells; None for a part means "leave it as it is"."""
        if glyph is not None:
            self.ch[xs, ys] = glyph
        if fg is not None:
            self.fg[xs, ys] = fg
        if bgon is not None:
            self.bgon[xs, ys] = bgon
            if bgon and bg is not None:
                self.bg[xs, ys] = bg

    def erase(self, xs, ys) -> None:
        self.ch[xs, ys] = SPACE
        self.fg[xs, ys] = DEFAULT_FG
        self.bgon[xs, ys] = False

    def clear(self, x0, y0, x1, y1) -> None:
        s = (slice(x0, x1 + 1), slice(y0, y1 + 1))
        self.ch[s] = SPACE
        self.fg[s] = DEFAULT_FG
        self.bgon[s] = False

    def same_as(self, x: int, y: int) -> np.ndarray:
        """Cells identical to (x, y) on the active layer - what a flood fill spreads over."""
        return (self.ch == self.ch[x, y]) & (self.bgon == self.bgon[x, y]) & \
            ((self.fg == self.fg[x, y]).all(-1) | (self.ch == SPACE)) & \
            ((self.bg == self.bg[x, y]).all(-1) | ~self.bgon)

    def colours(self) -> list[tuple]:
        counts: dict = {}
        for l in self.layers:
            for c in l["fg"][l["ch"] != SPACE].tolist() + l["bg"][l["bgon"]].tolist():
                c = tuple(c)
                counts[c] = counts.get(c, 0) + 1
        return sorted(counts, key=lambda c: -counts[c])


class PixelDoc(Doc):
    kind = "pixel"
    FIELDS = ("rgb", "on")
    DEFAULT_LAYERS = ("Back", "Front")
    rgb, on = _field("rgb"), _field("on")

    def __init__(self, w: int, h: int, layers: tuple | None = None):
        super().__init__(w, h + (h % 2), layers)       # always an even number of pixel rows

    @property
    def rows(self) -> int:
        return (self.h + 1) // 2

    def new_layer(self) -> dict:
        return {"rgb": np.zeros((self.w, self.h, 3), np.uint8), "on": np.zeros((self.w, self.h), bool)}

    def composite(self, layers: list[dict]) -> dict:
        out = self.new_layer()
        for l in layers:
            out["rgb"][l["on"]] = l["rgb"][l["on"]]
            out["on"] |= l["on"]
        return out

    def content(self) -> np.ndarray:
        return self.on.copy()

    def put(self, xs, ys, colour) -> None:
        if colour is None:
            self.on[xs, ys] = False
        else:
            self.on[xs, ys] = True
            self.rgb[xs, ys] = colour

    def clear(self, x0, y0, x1, y1) -> None:
        self.on[x0:x1 + 1, y0:y1 + 1] = False

    def same_as(self, x: int, y: int) -> np.ndarray:
        if not self.on[x, y]:
            return ~self.on
        return self.on & (self.rgb == self.rgb[x, y]).all(-1)

    def colours(self) -> list[tuple]:
        counts: dict = {}
        for l in self.layers:
            for c in l["rgb"][l["on"]].tolist():
                c = tuple(c)
                counts[c] = counts.get(c, 0) + 1
        return sorted(counts, key=lambda c: -counts[c])
