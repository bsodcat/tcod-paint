"""Widgets and modal dialogs: drop-down menus, text prompts, the New Canvas form, the file
opener, choices and scrolling messages. Every one works with the mouse (hover + click + wheel)
and the keyboard."""
from __future__ import annotations

import textwrap
from pathlib import Path

import tcod
import tcod.event
from tcod.event import KeySym

BG = (14, 16, 20)
PANEL = (22, 25, 31)
FRAME = (70, 80, 96)
TEXT = (205, 210, 220)
DIM = (110, 118, 130)
HI_BG = (48, 70, 100)
HI_FG = (255, 255, 255)
ACCENT = (120, 190, 255)
WARN = (255, 200, 90)


def box(con, x, y, w, h, title="", fg=FRAME, bg=PANEL, deco="┌─┐│ │└─┘"):
    con.draw_frame(x, y, w, h, clear=True, fg=fg, bg=bg, decoration=deco)   # tcod: framed box
    if title:
        con.print(x + 2, y, f" {title} "[: w - 3], fg=ACCENT, bg=bg)


def button(con, x, y, label, hot=False, on=False, enabled=True) -> tuple:
    text = f"[{label}]"
    fg = HI_FG if hot else (ACCENT if on else (TEXT if enabled else DIM))
    bg = HI_BG if hot else ((40, 60, 80) if on else None)
    con.print(x, y, text, fg=fg, bg=bg)
    return (x, y, len(text), 1)


def hit(rect, pos) -> bool:
    if pos is None or rect is None:
        return False
    x, y, w, h = rect
    return x <= pos[0] < x + w and y <= pos[1] < y + h


def wheel(ev) -> int:
    y = -ev.y if ev.flipped else ev.y
    return -int(y)


def ipos(ev):
    p = getattr(ev, "integer_position", None)
    return None if p is None else (int(p[0]), int(p[1]))


# ---------------------------------------------------------------------- drop-down menu

class Dropdown:
    def __init__(self, x: int, y: int, items: list):
        """items: (label, shortcut, callback, enabled) or None for a separator."""
        self.items = items
        self.x, self.y = x, y
        self.w = max(len(i[0]) + len(i[1]) + 6 for i in items if i) + 2
        self.h = len(items) + 2
        self.cursor = next(i for i, it in enumerate(items) if it and it[3])

    def row_at(self, pos):
        if pos and self.x < pos[0] < self.x + self.w - 1 and self.y < pos[1] < self.y + self.h - 1:
            i = pos[1] - self.y - 1
            if self.items[i] and self.items[i][3]:
                return i
        return None

    def inside(self, pos) -> bool:
        return hit((self.x, self.y, self.w, self.h), pos)

    def move(self, d: int) -> None:
        i = self.cursor
        for _ in range(len(self.items)):
            i = (i + d) % len(self.items)
            if self.items[i] and self.items[i][3]:
                self.cursor = i
                return

    def draw(self, con) -> None:
        box(con, self.x, self.y, self.w, self.h, bg=(28, 32, 40))
        for i, it in enumerate(self.items):
            y = self.y + 1 + i
            if it is None:
                con.print(self.x + 1, y, "─" * (self.w - 2), fg=FRAME, bg=(28, 32, 40))
                continue
            label, short, _, enabled = it
            sel = i == self.cursor
            bg = HI_BG if sel else (28, 32, 40)
            con.draw_rect(self.x + 1, y, self.w - 2, 1, ord(" "), bg=bg)
            con.print(self.x + 2, y, label, fg=(HI_FG if sel else TEXT) if enabled else DIM, bg=bg)
            if short:
                con.print(self.x + self.w - 2 - len(short), y, short, fg=DIM if not sel else HI_FG, bg=bg)


# ---------------------------------------------------------------------- dialogs

class Dialog:
    title = ""
    w, h = 50, 10

    def __init__(self):
        self.done = False
        self.buttons: list = []          # (rect, key)
        self.hot = None

    def rect(self, con) -> tuple[int, int, int, int]:
        return (con.width - self.w) // 2, (con.height - self.h) // 2, self.w, self.h

    def draw(self, con) -> None:
        x, y, w, h = self.rect(con)
        box(con, x, y, w, h, self.title, fg=ACCENT, bg=(24, 28, 36), deco="╔═╗║ ║╚═╝")

    def button_row(self, con, x, y, labels: list[tuple[str, str]]) -> None:
        self.buttons = []
        for label, key in labels:
            r = button(con, x, y, f" {label} ", hot=self.hot == key)
            self.buttons.append((r, key))
            x += r[2] + 2

    def on_button(self, key) -> None:
        pass

    def key(self, ev) -> None:
        if ev.sym == KeySym.ESCAPE:
            self.done = True

    def text(self, s: str) -> None:
        pass

    def mouse(self, ev) -> None:
        pos = ipos(ev)
        if isinstance(ev, tcod.event.MouseMotion):
            self.hot = next((k for r, k in self.buttons if hit(r, pos)), None)
        elif isinstance(ev, tcod.event.MouseButtonDown):
            for r, k in self.buttons:
                if hit(r, pos):
                    self.on_button(k)


class Message(Dialog):
    def __init__(self, title: str, body: str, w: int = 90, h: int = 40):
        super().__init__()
        self.title, self.w, self.h = title, w, h
        self.lines = []
        for para in body.split("\n"):
            self.lines += textwrap.wrap(para, w - 6, replace_whitespace=False) or [""]
        self.scroll = 0

    def draw(self, con) -> None:
        super().draw(con)
        x, y, w, h = self.rect(con)
        view = h - 5
        for i, line in enumerate(self.lines[self.scroll:self.scroll + view]):
            con.print(x + 3, y + 2 + i, line, fg=TEXT, bg=(24, 28, 36))
        if len(self.lines) > view:
            con.print(x + w - 22, y + h - 2, f"{self.scroll + 1}-{min(len(self.lines), self.scroll + view)}"
                                             f"/{len(self.lines)} wheel", fg=DIM, bg=(24, 28, 36))
        self.button_row(con, x + 3, y + h - 2, [("Close", "close")])

    def key(self, ev) -> None:
        view = 30
        if ev.sym in (KeySym.DOWN, KeySym.PAGEDOWN):
            self.scroll = min(max(0, len(self.lines) - 10), self.scroll + (1 if ev.sym == KeySym.DOWN else view))
        elif ev.sym in (KeySym.UP, KeySym.PAGEUP):
            self.scroll = max(0, self.scroll - (1 if ev.sym == KeySym.UP else view))
        elif ev.sym in (KeySym.ESCAPE, KeySym.RETURN, KeySym.KP_ENTER, KeySym.SPACE):
            self.done = True

    def mouse(self, ev) -> None:
        if isinstance(ev, tcod.event.MouseWheel):
            self.scroll = max(0, min(max(0, len(self.lines) - 10), self.scroll + wheel(ev) * 3))
        super().mouse(ev)

    def on_button(self, key) -> None:
        self.done = True


class Prompt(Dialog):
    """One-line text entry. `allowed` limits characters (e.g. digits)."""

    def __init__(self, title: str, label: str, value: str, on_ok, allowed: str | None = None, w: int = 60):
        super().__init__()
        self.title, self.label, self.value, self.on_ok, self.allowed = title, label, value, on_ok, allowed
        self.w, self.h = w, 8
        self.error = ""

    def draw(self, con) -> None:
        super().draw(con)
        x, y, w, h = self.rect(con)
        con.print(x + 3, y + 2, self.label, fg=TEXT, bg=(24, 28, 36))
        con.draw_rect(x + 3, y + 3, w - 6, 1, ord(" "), bg=(8, 10, 14))
        shown = self.value[-(w - 8):]
        con.print(x + 3, y + 3, shown + "█", fg=HI_FG, bg=(8, 10, 14))
        if self.error:
            con.print(x + 3, y + 4, self.error[: w - 6], fg=WARN, bg=(24, 28, 36))
        self.button_row(con, x + 3, y + h - 2, [("OK", "ok"), ("Cancel", "cancel")])

    def accept(self) -> None:
        try:
            result = self.on_ok(self.value)
        except Exception as exc:          # show what went wrong instead of crashing
            result = str(exc)
        if isinstance(result, str) and result:
            self.error = result
        else:
            self.done = True

    def key(self, ev) -> None:
        if ev.sym in (KeySym.RETURN, KeySym.KP_ENTER):
            self.accept()
        elif ev.sym == KeySym.BACKSPACE:
            self.value = self.value[:-1]
        elif ev.sym == KeySym.ESCAPE:
            self.done = True
        elif ev.sym == KeySym.V and ev.mod & tcod.event.Modifier.CTRL:
            from .pyexport import get_clipboard
            self.text(get_clipboard().split("\n")[0])

    def text(self, s: str) -> None:
        if self.allowed is not None:
            s = "".join(c for c in s if c in self.allowed)
        self.value += s
        self.error = ""

    def on_button(self, key) -> None:
        if key == "ok":
            self.accept()
        else:
            self.done = True


class Choice(Dialog):
    def __init__(self, title: str, body: str, options: list[tuple[str, str]], on_pick, w: int = 64):
        super().__init__()
        self.title, self.options, self.on_pick, self.w = title, options, on_pick, w
        self.lines = []
        for para in body.split("\n"):
            self.lines += textwrap.wrap(para, w - 6) or [""]
        self.h = len(self.lines) + 6

    def draw(self, con) -> None:
        super().draw(con)
        x, y, w, h = self.rect(con)
        for i, line in enumerate(self.lines):
            con.print(x + 3, y + 2 + i, line, fg=TEXT, bg=(24, 28, 36))
        self.button_row(con, x + 3, y + h - 2, self.options)

    def on_button(self, key) -> None:
        self.done = True
        if key != "cancel":
            self.on_pick(key)

    def key(self, ev) -> None:
        if ev.sym == KeySym.ESCAPE:
            self.done = True
        elif ev.sym in (KeySym.RETURN, KeySym.KP_ENTER):
            self.on_button(self.options[0][1])


class NewCanvas(Dialog):
    title = "NEW CANVAS"
    w, h = 62, 15

    def __init__(self, on_ok, kind="text", width=80, height=25):
        super().__init__()
        self.on_ok = on_ok
        self.kind = kind
        self.fields = {"width": str(width), "height": str(height)}
        self.focus = "width"
        self.rects: dict = {}

    def draw(self, con) -> None:
        super().draw(con)
        x, y, w, h = self.rect(con)
        bg = (24, 28, 36)
        con.print(x + 3, y + 2, "Type:", fg=TEXT, bg=bg)
        self.rects["text"] = button(con, x + 12, y + 2, " Text art ", on=self.kind == "text", hot=self.hot == "text")
        self.rects["pixel"] = button(con, x + 26, y + 2, " Pixel art (half-block) ", on=self.kind == "pixel",
                                     hot=self.hot == "pixel")
        hint = ("one glyph + colours per cell" if self.kind == "text"
                else "2 square pixels per cell (▀ fg / bg); height is in PIXELS")
        con.print(x + 3, y + 4, hint, fg=DIM, bg=bg)
        for i, (name, label) in enumerate((("width", "Width "), ("height", "Height"))):
            yy = y + 6 + i * 2
            con.print(x + 3, yy, label, fg=TEXT, bg=bg)
            focus = self.focus == name
            con.draw_rect(x + 12, yy, 8, 1, ord(" "), bg=(8, 10, 14) if not focus else (30, 50, 70))
            con.print(x + 12, yy, self.fields[name] + ("█" if focus else ""), fg=HI_FG, bg=None)
            self.rects[name] = (x + 12, yy, 8, 1)
        con.print(x + 23, y + 6, "Tab / click to switch field", fg=DIM, bg=bg)
        self.button_row(con, x + 3, y + h - 2, [("Create", "ok"), ("Cancel", "cancel")])

    def accept(self) -> None:
        try:
            w, h = int(self.fields["width"]), int(self.fields["height"])
        except ValueError:
            return
        if 1 <= w <= 1000 and 1 <= h <= 1000:
            self.done = True
            self.on_ok(self.kind, w, h)

    def key(self, ev) -> None:
        if ev.sym in (KeySym.RETURN, KeySym.KP_ENTER):
            self.accept()
        elif ev.sym == KeySym.TAB:
            self.focus = "height" if self.focus == "width" else "width"
        elif ev.sym == KeySym.BACKSPACE:
            self.fields[self.focus] = self.fields[self.focus][:-1]
        elif ev.sym == KeySym.ESCAPE:
            self.done = True

    def text(self, s: str) -> None:
        digits = "".join(c for c in s if c.isdigit())
        if digits:
            self.fields[self.focus] = (self.fields[self.focus] + digits)[:4]

    def mouse(self, ev) -> None:
        pos = ipos(ev)
        if isinstance(ev, tcod.event.MouseMotion):
            self.hot = next((k for k in ("text", "pixel") if hit(self.rects.get(k), pos)), None)
        if isinstance(ev, tcod.event.MouseButtonDown):
            for k in ("text", "pixel"):
                if hit(self.rects.get(k), pos):
                    self.kind = k
            for k in ("width", "height"):
                if hit(self.rects.get(k), pos):
                    self.focus = k
        super().mouse(ev)
        if isinstance(ev, tcod.event.MouseMotion) and self.hot is None:
            self.hot = next((k for r, k in self.buttons if hit(r, pos)), None)

    def on_button(self, key) -> None:
        if key == "ok":
            self.accept()
        else:
            self.done = True


class OpenFile(Dialog):
    title = "OPEN"
    w, h = 70, 30

    def __init__(self, folder: Path, on_open, on_path):
        super().__init__()
        self.folder = folder
        self.files = sorted(folder.glob("*.tpaint"), key=lambda p: -p.stat().st_mtime)
        self.on_open, self.on_path = on_open, on_path
        self.cursor = 0
        self.scroll = 0
        self.list_rect = None

    def draw(self, con) -> None:
        super().draw(con)
        x, y, w, h = self.rect(con)
        bg = (24, 28, 36)
        con.print(x + 3, y + 2, str(self.folder)[-(w - 6):], fg=DIM, bg=bg)
        view = h - 7
        self.list_rect = (x + 3, y + 4, w - 6, view)
        if not self.files:
            con.print(x + 3, y + 4, "(no .tpaint files here yet)", fg=DIM, bg=bg)
        for i, f in enumerate(self.files[self.scroll:self.scroll + view]):
            j = i + self.scroll
            sel = j == self.cursor
            con.draw_rect(x + 3, y + 4 + i, w - 6, 1, ord(" "), bg=HI_BG if sel else bg)
            con.print(x + 4, y + 4 + i, f.name[: w - 8], fg=HI_FG if sel else TEXT, bg=HI_BG if sel else bg)
        self.button_row(con, x + 3, y + h - 2, [("Open", "open"), ("Type a path...", "path"), ("Cancel", "cancel")])

    def key(self, ev) -> None:
        if ev.sym == KeySym.DOWN:
            self.cursor = min(len(self.files) - 1, self.cursor + 1)
        elif ev.sym == KeySym.UP:
            self.cursor = max(0, self.cursor - 1)
        elif ev.sym in (KeySym.RETURN, KeySym.KP_ENTER):
            self.on_button("open")
        elif ev.sym == KeySym.ESCAPE:
            self.done = True
        view = self.list_rect[3] if self.list_rect else 20
        if self.cursor < self.scroll:
            self.scroll = self.cursor
        elif self.cursor >= self.scroll + view:
            self.scroll = self.cursor - view + 1

    def mouse(self, ev) -> None:
        pos = ipos(ev)
        if self.list_rect and hit(self.list_rect, pos):
            i = self.scroll + pos[1] - self.list_rect[1]
            if i < len(self.files):
                if isinstance(ev, tcod.event.MouseMotion):
                    self.cursor = i
                elif isinstance(ev, tcod.event.MouseButtonDown):
                    self.cursor = i
                    self.on_button("open")
                    return
        if isinstance(ev, tcod.event.MouseWheel):
            self.scroll = max(0, min(max(0, len(self.files) - 5), self.scroll + wheel(ev)))
        super().mouse(ev)

    def on_button(self, key) -> None:
        if key == "open" and self.files:
            self.done = True
            self.on_open(self.files[self.cursor])
        elif key == "path":
            self.done = True
            self.on_path()
        elif key == "cancel":
            self.done = True


class FontPicker(Dialog):
    """Choose a font face and its size (TrueType) or whole-number scale (bitmap fonts). Every
    pick applies at once (tcod hot-swaps the tileset), so the whole editor is the preview.
    Up/Down = face, Left/Right = size or scale.

    faces:   [(name, group)] in display order
    options: face name -> [(label, value)] for the right-hand column
    current: face name -> the value currently chosen for it
    on_pick: (face name, value) -> None
    """
    title = "FONT"
    w, h = 72, 30

    def __init__(self, faces: list[tuple[str, str]], options, current, face: str, on_pick, note=""):
        super().__init__()
        self.faces = [n for n, _ in faces]
        self.groups = dict(faces)
        self.options, self.current, self.on_pick = options, current, on_pick
        self.face = face if face in self.faces else self.faces[0]
        self.note = note
        self.scroll = 0
        self.follow = True             # scroll the list to the chosen face on the next draw
        self.rows: list = []           # (rect, kind, value)
        self.lines: list = []          # list rows: ("head", group) / ("face", name)
        last = None
        for n in self.faces:
            if self.groups[n] != last:
                last = self.groups[n]
                self.lines.append(("head", last))
            self.lines.append(("face", n))

    def pick(self, face=None, value=None) -> None:
        if face:
            self.face = face
            value = self.current(face) if value is None else value
        self.follow = True
        self.on_pick(self.face, value if value is not None else self.current(self.face))

    def draw(self, con) -> None:
        self.h = min(30, con.height - 2)
        super().draw(con)
        x, y, w, h = self.rect(con)
        bg = (24, 28, 36)
        self.rows = []
        con.print(x + 3, y + 2, "FACE", fg=ACCENT, bg=bg)
        con.print(x + 44, y + 2, "SIZE", fg=ACCENT, bg=bg)
        view = h - 8
        i0 = self.lines.index(("face", self.face))
        if self.follow:
            self.scroll = max(min(self.scroll, i0 - 1), i0 - view + 1, 0)
            self.follow = False
        for i, (kind, name) in enumerate(self.lines[self.scroll:self.scroll + view]):
            yy = y + 3 + i
            if kind == "head":
                con.print(x + 3, yy, f"── {name} " + "─" * (36 - len(name)), fg=DIM, bg=bg)
                continue
            sel = name == self.face
            r = (x + 3, yy, 38, 1)
            hot = self.hot == ("face", name)
            b = HI_BG if sel else ((36, 42, 52) if hot else bg)
            con.draw_rect(*r, ord(" "), bg=b)
            con.print(x + 5, yy, name[:35], fg=HI_FG if sel else TEXT, bg=b)
            self.rows.append((r, "face", name))
        if len(self.lines) > view:
            con.print(x + 3, y + 3 + view, f"{self.scroll + 1}-{min(len(self.lines), self.scroll + view)}"
                                           f"/{len(self.lines)}  wheel to scroll", fg=DIM, bg=bg)
        cur = self.current(self.face)
        for i, (label, value) in enumerate(self.options(self.face)[: view]):
            sel = value == cur
            r = (x + 44, y + 3 + i, 22, 1)
            hot = self.hot == ("size", value)
            b = HI_BG if sel else ((36, 42, 52) if hot else bg)
            con.draw_rect(*r, ord(" "), bg=b)
            con.print(x + 45, y + 3 + i, label[:21], fg=HI_FG if sel else TEXT, bg=b)
            self.rows.append((r, "size", value))
        con.print(x + 3, y + h - 4, "Sample: The quick brown fox ☺♣♠ ░▒▓█ ╔═╗ ─┼─", fg=TEXT, bg=bg)
        con.print(x + 3, y + h - 3, (self.note or "Drop .ttf .otf .fon .bdf or 16x16 .png tile sheets in fonts/")
                  [: w - 6], fg=DIM, bg=bg)
        self.button_row(con, x + w - 12, y + h - 2, [("Close", "close")])

    def key(self, ev) -> None:
        i = self.faces.index(self.face)
        if ev.sym in (KeySym.DOWN, KeySym.UP):
            self.pick(face=self.faces[(i + (1 if ev.sym == KeySym.DOWN else -1)) % len(self.faces)])
        elif ev.sym in (KeySym.LEFT, KeySym.RIGHT):
            vals = [v for _, v in self.options(self.face)]
            cur = self.current(self.face)
            j = vals.index(cur) if cur in vals else 0
            j = max(0, min(len(vals) - 1, j + (1 if ev.sym == KeySym.RIGHT else -1)))
            self.pick(value=vals[j])
        elif ev.sym in (KeySym.ESCAPE, KeySym.RETURN, KeySym.KP_ENTER):
            self.done = True

    def mouse(self, ev) -> None:
        pos = ipos(ev)
        if isinstance(ev, tcod.event.MouseWheel):
            self.scroll = max(0, min(max(0, len(self.lines) - 5), self.scroll + wheel(ev)))
            return
        row = next(((k, v) for r, k, v in self.rows if hit(r, pos)), None)
        if isinstance(ev, tcod.event.MouseMotion):
            self.hot = row
        elif isinstance(ev, tcod.event.MouseButtonDown) and row:
            if row[0] == "face":
                self.pick(face=row[1])
            else:
                self.pick(value=row[1])
            return
        super().mouse(ev)
        if isinstance(ev, tcod.event.MouseMotion) and self.hot is None:
            self.hot = next((k for r, k in self.buttons if hit(r, pos)), None)

    def on_button(self, key) -> None:
        self.done = True
