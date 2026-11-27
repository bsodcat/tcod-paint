"""Headless tests: python -m unittest discover -s tests"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import tcod
import tcod.event

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="tcod-paint-test-")

from tpaint import pyexport, raster                     # noqa: E402
from tpaint.app import MIN_GRID, SCREEN_H, SCREEN_W, Editor, Settings   # noqa: E402
from tpaint.doc import Doc, PixelDoc, TextDoc            # noqa: E402
from tpaint.fonts import FontManager, faces              # noqa: E402

SHIP = [
    "        ##    ",
    "   ##wwwww##  ",
    "**#=#==\"=#\\###",
    "   ##########=",
]


def run_code(code: str) -> dict:
    ns: dict = {}
    exec(compile(code, "<export>", "exec"), ns)
    return ns


class Raster(unittest.TestCase):
    def test_shapes(self):
        xs, ys = raster.line(0, 0, 5, 3)
        self.assertEqual((xs[0], ys[0], xs[-1], ys[-1]), (0, 0, 5, 3))
        xs, ys = raster.rect(1, 1, 4, 3, False)
        self.assertEqual(len(xs), 10)
        xs, ys = raster.rect(1, 1, 4, 3, True)
        self.assertEqual(len(xs), 12)
        fx, fy = raster.ellipse(0, 0, 10, 6, True)
        ox, oy = raster.ellipse(0, 0, 10, 6, False)
        self.assertLess(len(ox), len(fx))
        same = np.ones((5, 5), bool)
        same[2, :] = False
        xs, ys = raster.flood(same, 0, 0)
        self.assertEqual(len(xs), 10)
        self.assertEqual(raster.snap45(0, 0, 10, 1), (10, 0))

    def test_mirror(self):
        xs, ys = raster.mirror([0], [0], 10, 6, True, True)
        self.assertEqual(sorted(zip(xs.tolist(), ys.tolist())), [(0, 0), (0, 5), (9, 0), (9, 5)])


class Export(unittest.TestCase):
    def test_chars_roundtrip_with_awkward_characters(self):
        info = pyexport.parse(pyexport.rows_block("SHIP", SHIP))
        doc = pyexport.build(info)
        code = pyexport.export_chars(doc, "ship", trim=False)
        ns = run_code(code)
        self.assertEqual(ns["SHIP"], SHIP)                # quotes + backslashes survive
        self.assertEqual(len({len(r) for r in ns["SHIP"]}), 1)

    def test_text_colour_roundtrip_and_draw_function(self):
        doc = TextDoc(6, 3)
        doc.put(np.array([1, 2]), np.array([1, 1]), ord("@"), (255, 0, 0), (0, 0, 255), True)
        doc.put(np.array([4]), np.array([2]), ord("╬"), (10, 200, 10), None, None)
        code = pyexport.export_text(doc, "thing", trim=True)
        ns = run_code(code)
        self.assertEqual(ns["THING_CHARS"], ["@@  ", "   ╬"])
        con = tcod.console.Console(10, 10, order="F")
        ns["draw_thing"](con, 2, 3)
        self.assertEqual(chr(con.rgb["ch"][2, 3]), "@")          # trimmed: art starts at (2, 3)
        self.assertEqual(tuple(con.rgb["bg"][2, 3]), (0, 0, 255))
        self.assertEqual(chr(con.rgb["ch"][5, 4]), "╬")
        back = pyexport.build(pyexport.parse(code))
        self.assertEqual(back.ch[0, 0], ord("@"))
        self.assertTrue(back.bgon[0, 0])

    def test_pixel_mask_keeps_symbols(self):
        info = pyexport.parse(pyexport.rows_block("SHIP", SHIP))
        doc = pyexport.build(info, as_pixels=True)
        self.assertIsInstance(doc, PixelDoc)
        code = pyexport.export_mask(doc, "SHIP", trim=False)
        ns = run_code(code)
        self.assertEqual(ns["SHIP"][: len(SHIP)], SHIP)   # same symbols back

    def test_pixels_export_draws(self):
        doc = PixelDoc(4, 3)
        doc.put(np.array([0, 1]), np.array([0, 1]), (200, 100, 50))
        ns = run_code(pyexport.export_pixels(doc, "dot", trim=False))
        con = tcod.console.Console(8, 8, order="F")
        ns["draw_dot"](con, 0, 0)
        self.assertEqual(chr(con.rgb["ch"][0, 0]), "▀")
        self.assertEqual(chr(con.rgb["ch"][1, 0]), "▄")

    def test_many_colours_quantised(self):
        doc = PixelDoc(30, 10)
        doc.on[...] = True
        doc.rgb[...] = np.random.default_rng(1).integers(0, 256, (30, 10, 3))
        ns = run_code(pyexport.export_pixels(doc, "noise"))
        self.assertLessEqual(len(ns["NOISE_PALETTE"]), len(pyexport.KEYS))


class Docs(unittest.TestCase):
    def test_undo_save_load_resize(self):
        doc = TextDoc(10, 5)
        doc.checkpoint()
        doc.put(np.array([3]), np.array([2]), ord("x"), (1, 2, 3), None, None)
        self.assertTrue(doc.undo())
        self.assertEqual(doc.ch[3, 2], ord(" "))
        self.assertTrue(doc.redo())
        p = Path(tempfile.mkdtemp()) / "a.tpaint"
        doc.save(p)
        again = Doc.load(p)
        self.assertEqual(again.ch[3, 2], ord("x"))
        again.resize(20, 8, 2, 1)
        self.assertEqual(again.ch[5, 3], ord("x"))


class Layers(unittest.TestCase):
    def test_symbols_sit_on_colour(self):
        doc = TextDoc(6, 3)
        self.assertEqual(doc.names, ["Colour", "Symbols"])
        doc.active = 0                                            # colour layer
        doc.put(np.array([1, 2, 3]), np.array([1, 1, 1]), None, None, (200, 30, 30), True)
        doc.put(np.array([4]), np.array([1]), ord("█"), (30, 30, 200), None, None)   # solid block
        doc.active = 1                                            # symbols layer
        doc.put(np.array([2, 4]), np.array([1, 1]), ord("@"), (255, 255, 0), None, None)
        flat = doc.flat()
        self.assertEqual(chr(flat.ch[2, 1]), "@")
        self.assertTrue(flat.bgon[2, 1])
        self.assertEqual(tuple(flat.bg[2, 1]), (200, 30, 30))     # colour below shows behind @
        self.assertEqual(chr(flat.ch[4, 1]), "@")
        self.assertEqual(tuple(flat.bg[4, 1]), (30, 30, 200))     # block below becomes background
        self.assertEqual(chr(flat.ch[1, 1]), " ")
        ns = run_code(pyexport.export_text(doc, "x", trim=True))
        self.assertEqual(ns["X_CHARS"], [" @ █"[:2] + " @"])
        doc.visible[0] = False
        self.assertFalse(doc.flat().bgon[2, 1])

    def test_layer_ops_undo_and_files(self):
        doc = PixelDoc(8, 4)
        doc.active = 0
        doc.put(np.array([1]), np.array([1]), (10, 20, 30))
        doc.active = 1
        doc.put(np.array([1, 2]), np.array([1, 1]), (200, 0, 0))
        self.assertEqual(tuple(doc.flat().rgb[1, 1]), (200, 0, 0))
        doc.checkpoint()
        self.assertTrue(doc.add_layer("Top"))
        self.assertEqual(len(doc.layers), 3)
        doc.undo()
        self.assertEqual(len(doc.layers), 2)
        p = Path(tempfile.mkdtemp()) / "l.tpaint"
        doc.save(p)
        back = Doc.load(p)
        self.assertEqual(back.names, ["Back", "Front"])
        self.assertTrue(back.layers[0]["on"][1, 1])
        back.active = 1
        self.assertTrue(back.merge_down())
        self.assertEqual(len(back.layers), 1)
        self.assertEqual(tuple(back.rgb[1, 1]), (200, 0, 0))
        back.resize(12, 6, 2, 0)
        self.assertTrue(back.on[3, 1])


class FakeCtx:
    sdl_window = None

    def change_tileset(self, ts):
        pass


def key(sym, mod=tcod.event.Modifier.NONE):
    return tcod.event.KeyDown(scancode=tcod.event.Scancode.A, sym=sym, mod=mod, pressed=True)


def down(x, y, b=tcod.event.MouseButton.LEFT):
    return tcod.event.MouseButtonDown(position=tcod.event.Point(float(x), float(y)), button=b)


def up(x, y, b=tcod.event.MouseButton.LEFT):
    return tcod.event.MouseButtonUp(position=tcod.event.Point(float(x), float(y)), button=b)


def move(x, y):
    return tcod.event.MouseMotion(position=tcod.event.Point(float(x), float(y)))


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.ed = Editor(FakeCtx(), FontManager("8x16"), Settings())
        self.con = tcod.console.Console(SCREEN_W, SCREEN_H, order="F")

    def send(self, *evs):
        for e in evs:
            self.ed.handle(e)
            self.ed.draw(self.con)

    def test_drawing_tools(self):
        ed = self.ed
        ox, oy = ed.origin()
        K = tcod.event.KeySym
        self.send(key(K.B), down(ox + 2, oy + 2), move(ox + 8, oy + 2), up(ox + 8, oy + 2))
        self.assertEqual(ed.doc.ch[5, 2], ord("█"))
        self.send(key(K.R), key(K.TAB), down(ox + 10, oy + 5), move(ox + 14, oy + 8), up(ox + 14, oy + 8))
        self.assertTrue(ed.doc.ch[12, 6] == ord("█"))
        self.send(key(K.Z, tcod.event.Modifier.LCTRL))
        self.assertEqual(ed.doc.ch[12, 6], ord(" "))
        self.send(key(K.T), down(ox + 20, oy + 10))
        ed.handle(tcod.event.TextInput(text="Hi!"))
        self.assertEqual(chr(ed.doc.ch[21, 10]), "i")
        self.send(key(K.ESCAPE), key(K.S), down(ox + 1, oy + 1), move(ox + 9, oy + 3), up(ox + 9, oy + 3))
        self.assertIsNotNone(ed.sel)
        self.send(key(K.C, tcod.event.Modifier.LCTRL))
        self.assertIn("_CHARS", ed.clip_text)
        self.send(move(ox + 30, oy + 15), key(K.V, tcod.event.Modifier.LCTRL), move(ox + 31, oy + 16),
                  down(ox + 31, oy + 16))
        self.assertIsNone(ed.floating)
        self.assertEqual(ed.doc.ch[31 + 4, 16 + 1], ord("█"))
        self.send(key(K.F), down(ox + 60, oy + 20))
        self.send(key(K.E, tcod.event.Modifier.LCTRL))
        # every menu opens and draws
        for name in ("File", "Edit", "View", "Export", "Help"):
            ed.open_menu(name)
            ed.draw(self.con)
            self.send(key(K.DOWN), key(K.ESCAPE))
        self.send(key(K.F1))
        self.assertTrue(ed.dialogs)
        self.send(key(K.ESCAPE))
        self.assertFalse(ed.dialogs)

    def test_pixel_mode_half_cells(self):
        ed = self.ed
        ed.set_doc(PixelDoc(40, 20))
        ox, oy = ed.origin()
        ed.mpos = (ox + 3.2, oy + 2.7)          # lower half of the cell -> pixel row 5
        ed.canvas_down(1, tcod.event.Modifier.NONE)
        ed.canvas_up()
        self.assertTrue(ed.doc.on[3, 5])
        self.assertFalse(ed.doc.on[3, 4])
        ed.draw(self.con)
        self.assertEqual(chr(self.con.rgb["ch"][ox + 3, oy + 2]), "▀")
        self.send(tcod.event.KeyDown(scancode=tcod.event.Scancode.A, sym=tcod.event.KeySym.N,
                                     mod=tcod.event.Modifier.LCTRL, pressed=True))
        self.assertTrue(ed.dialogs)


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.st = Settings()
        for k, v in (("compact", False), ("show_tools", True), ("show_panel", True)):
            self.st[k] = v
        self.ed = Editor(FakeCtx(), FontManager("8x16"), self.st)

    def test_compact_hidden_panels_and_peek(self):
        ed, K = self.ed, tcod.event.KeySym
        con = tcod.console.Console(*MIN_GRID[True], order="F")
        ed.handle(key(K.F2))
        ed.draw(con)
        self.assertTrue(ed.compact)
        self.assertEqual((ed.tool_w, ed.view_x), (13, 13))
        ed.handle(key(K.F3))                       # hide the tool bar
        ed.handle(key(K.F4))                       # hide the colour panel
        ed.draw(con)
        self.assertEqual((ed.view_x, ed.view_w), (1, con.width - 2))
        self.assertEqual(chr(con.rgb["ch"][0, 1]), "►")
        ed.handle(move(0.5, 10.5))                 # point at the strip: the tool bar slides out
        ed.draw(con)
        self.assertEqual(ed.peek, "tools")
        self.assertFalse(ed.in_view((5, 10)))
        ed.handle(down(4, 2))                      # its rows still work while peeking
        ed.handle(up(4, 2))
        self.assertEqual(ed.tool, "pencil")
        ed.handle(move(40.5, 10.5))                # back to the canvas: it tucks away
        self.assertIsNone(ed.peek)
        ed.draw(con)
        ed.handle(move(con.width - 0.5, 10.5))
        ed.draw(con)
        self.assertEqual(ed.peek, "panel")
        dock = next(r for r, k, d in ed.hits if k == "dock" and d == "panel" and r[2] == 1 and r[3] == 1)
        ed.handle(down(dock[0], dock[1]))          # click the arrow: pinned open again
        self.assertTrue(self.st["show_panel"])
        for name in ("File", "Edit", "View", "Export", "Help"):
            ed.open_menu(name)
            ed.draw(con)
            ed.handle(key(K.ESCAPE))
        ed.help()
        ed.draw(con)

    def test_grid_follows_console(self):
        ed = self.ed
        con = tcod.console.Console(220, 70, order="F")
        ed.draw(con)
        self.assertEqual(ed.panel_x, 220 - 36)
        self.assertEqual(ed.view_h, 68)
        ox, oy = ed.origin()
        ed.handle(down(ox + 3, oy + 3))
        ed.handle(up(ox + 3, oy + 3))
        self.assertEqual(ed.doc.ch[3, 3], ord("█"))

    def test_fonts(self):
        names = list(faces())
        self.assertEqual(names[0], "Classic Console")
        ed = self.ed
        ed.set_font("Classic Console", 24)
        self.assertEqual(ed.fonts.tileset.tile_height, 24)
        ed.font_step(1)
        self.assertEqual(ed.fonts.size, 28)
        for face in names[1:3]:                    # whatever system fonts exist here
            ed.set_font(face, 16)
            self.assertEqual(ed.fonts.face, face)
            self.assertTrue(ed.fonts.tileset.get_tile(ord("◉"))[..., 3].any())   # borrowed glyph
        ed.set_font("No Such Font", 16)
        self.assertEqual(ed.fonts.face, "Classic Console")
        ed.font_dialog()
        con = tcod.console.Console(*MIN_GRID[False], order="F")
        ed.draw(con)
        ed.handle(key(tcod.event.KeySym.DOWN))
        self.assertNotEqual(ed.fonts.face, "No Such Font")


class BitmapFontsAndWindow(unittest.TestCase):
    def setUp(self):
        self.st = Settings()
        for k, v in (("compact", False), ("show_tools", True), ("show_panel", True), ("fit", True),
                     ("pixel_perfect", True), ("snap_window", True), ("font_scale", 1)):
            self.st[k] = v
        self.ed = Editor(FakeCtx(), FontManager(), self.st)

    def test_bios_fonts_pixel_exact(self):
        fs = faces()
        for name, size in (("IBM VGA 8x16", (8, 16)), ("IBM VGA 9x16", (9, 16)), ("IBM CGA 8x8", (8, 8))):
            self.assertIn(name, fs)
            fm = FontManager(name)
            self.assertEqual((fm.tileset.tile_width, fm.tileset.tile_height), size)
        fm = FontManager("IBM VGA 8x16")
        a = fm.tileset.get_tile(ord("A"))[..., 3]
        self.assertTrue(set(np.unique(a)) <= {0, 255})               # no smoothing, ever
        self.assertTrue(fm.tileset.get_tile(ord("◉"))[..., 3].any())  # borrowed UI glyph
        big = FontManager("IBM VGA 9x16", scale=2)
        self.assertEqual((big.tileset.tile_width, big.tileset.tile_height), (18, 32))
        small = FontManager("IBM VGA 9x16").tileset.get_tile(ord("A"))[..., 3]
        np.testing.assert_array_equal(big.tileset.get_tile(ord("A"))[::2, ::2, 3], small)   # exact 2x

    def test_dot_matrix_and_windows_fonts(self):
        fm = FontManager("Dot Matrix FX-80 style")
        self.assertEqual((fm.tileset.tile_width, fm.tileset.tile_height), (24, 36))
        self.assertTrue(fm.tileset.get_tile(ord("A"))[..., 3].any())
        if "Fixedsys 8x15" in faces():                              # read from C:/Windows/Fonts
            fx = FontManager("Fixedsys 8x15")
            self.assertEqual(fx.tileset.tile_height, 15)
            self.assertTrue(fx.tileset.get_tile(ord("╬"))[..., 3].any())   # drawn in: Fixedsys has none

    def test_zoom_steps_and_picker(self):
        ed = self.ed
        ed.set_font("IBM VGA 8x16")
        ed.font_step(1)
        self.assertEqual((ed.fonts.scale, ed.fonts.tileset.tile_height), (2, 32))
        self.assertEqual(ed.font_options("IBM VGA 8x16")[1], ("2x zoom   16 x 32", 2))
        ed.font_dialog()
        ed.draw(tcod.console.Console(*MIN_GRID[False], order="F"))
        ed.handle(key(tcod.event.KeySym.LEFT))                      # back to 1x from the picker
        self.assertEqual(ed.fonts.scale, 1)

    def test_snap_targets(self):
        ed = self.ed
        ed.set_font("IBM VGA 9x16")
        self.assertEqual(ed.snap_target((1004, 731), 1.0, (2560, 1400)), (1008, 736))   # whole 9x16 cells
        self.st["fit"] = False
        cw, ch = 160 * 9, 54 * 16
        self.assertEqual(ed.snap_target((cw * 2 - 50, ch * 2 + 30), 1.0, (4000, 2000)), (cw * 2, ch * 2))
        self.assertEqual(ed.snap_target((cw * 2, ch * 2), 1.0, (2560, 1400)), (cw, ch))  # 2x won't fit
        self.assertEqual(ed.pixels_needed(), (cw, ch))

    def test_real_window_min_size_and_snap(self):
        import tcod.context
        with tcod.context.new(columns=110, rows=44, tileset=self.ed.fonts.tileset,
                              sdl_window_flags=tcod.context.SDL_WINDOW_HIDDEN | tcod.context.SDL_WINDOW_RESIZABLE) as ctx:
            ed = Editor(ctx, FontManager(), self.st)
            ed.window_tick(ctx)
            self.assertEqual(tuple(ctx.sdl_window.min_size), ed.min_size)
            ctx.sdl_window.size = (1203, 777)
            ed.handle(tcod.event.WindowResized(type="WindowResized", window_id=0, data=(1203, 777)))
            ed.resized_at -= 1
            ed.window_tick(ctx)
            w, h = ctx.sdl_window.size
            self.assertEqual((w % 8, h % 16), (0, 0))


if __name__ == "__main__":
    unittest.main()
