# tcod-paint

An ASCII / half-block pixel art editor built with python-tcod. It's made for drawing sprites,
title art and UI pieces for tcod games, and getting them into your code **without fighting
spacing or escaping**.

![Pixel art canvas: a ringed planet over mountains, drawn in half-block pixels](docs/pixel-art.png)

![Text art canvas: CP437 box drawing, a little dungeon and shaded blocks](docs/text-art.png)

## Download

Grab `tcod-paint.exe` from the [latest release](https://github.com/bsodcat/tcod-paint/releases/latest)
(Windows, no install, fonts are built in). Saved art and exports go in `art/` and `exports/`
next to the exe.

Or run it from source (Python 3.10+):

```
pip install -r requirements.txt
python main.py                 # or: python main.py art/ship.tpaint
python -m unittest discover -s tests
```

## Two kinds of canvas

- **Text art**: one glyph per cell, with a foreground colour and an optional background colour.
  Pick glyphs from the CP437 grid, or type with the Text tool.
- **Pixel art (half-block)**: each console cell shows two square pixels (`▀` with fg = top
  pixel, bg = bottom pixel), so you paint at double vertical resolution. This is how the
  BIO-REMNANT title ship and planet are drawn.

## Tools

Pencil (B), Eraser (E), Line (L), Rectangle (R), Ellipse (O), Fill (F), Eyedropper (I),
Text (T), Select (S).

- Left button paints the primary colour, right button the secondary (in text art, right erases).
- Filled shapes (Tab), brush size (`[` `]`, Ctrl+wheel), mirror painting (M / Shift+M).
- Shift snaps lines to 45° and makes rectangles and ellipses square. Alt+click picks colours.
- Select, cut, copy and paste. Pasted pieces float under the mouse: H/V flip, click to drop,
  Shift+click to stamp copies.
- Undo and redo (200 steps), resize, crop to selection, trim to the drawing.
- Palette of 64 colours (Shift+click a slot to store a colour), RGB sliders, hex entry, and
  the colours already used in the art.
- Checker background for transparency, panning (middle-drag, wheel, arrows), fullscreen (F11).

## View and fonts

- **F2 simplified view**: no frames, no blank rows and shorter labels, so the canvas gets more room.
- **F3 / F4** (or the arrow at the top of a panel) hide the tool bar / colour panel. A hidden
  panel leaves a one-cell strip at the edge. Point at the strip and the panel slides out over
  the canvas; move back to the canvas and it tucks away again. Click its arrow to pin it open.
- **Fit grid to window** (View menu, on by default): the grid grows with the window, so a
  smaller font gives you more canvas. Turn it off for the old fixed 160 x 54 grid.
- **Fonts** (View > Font..., Ctrl+F; Ctrl+= / Ctrl+- step the size or zoom):
  - BIOS / ROM fonts, pixel for pixel: IBM VGA 8x16 and 9x16, VGA 8x14 / 9x14 / 9x8, EGA, MDA,
    CGA, BIOS, Toshiba, ATI, Amstrad, Epson MGA, Tandy (from VileR's Ultimate Oldschool PC Font
    Pack, CC BY-SA 4.0, see `fonts/oldschool/`).
  - Dot Matrix FX-80 style and NLQ style: printer-look faces made by redrawing the IBM CGA thin
    / VGA 8x14 fonts as ink dots (the look of 9-pin printing, not Epson's own printer ROM).
  - Windows' own bitmap fonts: Fixedsys 8x15 / 10x20 and Terminal (8x12 and the DOS-box sizes).
  - Classic Console and the TrueType monospace fonts on Windows (Consolas, Lucida Console...).
  - Anything in `fonts/` next to the program: `.ttf` / `.otf`, `.fon` / `.fnt`, `.bdf` and
    16x16 CP437 `.png` tile sheets (the usual roguelike tilesets).

  Bitmap fonts only zoom by whole numbers (1x-4x) so their pixels stay square; TrueType fonts
  come in sizes. Symbols a font is missing are borrowed from Classic Console. The font only
  changes how the editor looks; exported art is plain characters and colours.
- **Pixel-perfect scaling** (View menu): the picture is only drawn at whole-number zoom, and the
  window can't be dragged smaller than 1x, so pixels never get squashed or smeared.
- **Snap window size** (View menu, on by default): when you finish resizing the window by hand,
  or change font or view, it snaps to the nearest clean size - whole cells when the grid fits
  the window, or the nearest whole zoom step of the fixed 160 x 54 grid. Maximised and
  fullscreen windows are left alone.

## Getting art into your code

**Ctrl+E** copies the whole canvas to the clipboard as Python. The Export menu has every format:

| Format | What you get |
|---|---|
| Chars only | `NAME = ["row", ...]` |
| Full colour text art | `NAME_CHARS`, `NAME_FG`, `NAME_BG` rows + `NAME_PALETTE` + `draw_name(console, x, y)` |
| Pixel rows + palette | `NAME_PIXELS` + `NAME_PALETTE` + a half-block `draw_name(console, x, y)` |
| Pixel mask | `NAME = ["row", ...]` with one symbol per colour, plus a legend comment |

How the export avoids formatting problems:

- Every row is the same width and sits in double quotes, so columns line up in your editor.
- Quotes and backslashes are escaped for you.
- Colours are single-character keys laid out exactly like the art.
- "Trim empty border" crops to what you drew. The variable name comes from the file name, or set it in the Export menu.

**Getting art back in:**

- Ctrl+C on a selection copies it as Python too.
- Ctrl+V accepts Python or plain text copied from your editor, and pastes it as a floating piece.
- File > Import from clipboard (Ctrl+Shift+V) opens any export, a bare list of strings, or plain text as a new canvas.

A list of strings can be imported as a **pixel mask**, which gives each symbol its own colour.
When you export it again as a mask, the original symbols are kept. So you can copy a
hand-typed sprite such as BIO-REMNANT's `SHIP` out of your code, edit it, and paste it back.

## tcod features used (grep `tcod:`)

`tcod.context` (scaled window, `convert_event`, which gives fractional cells and so half-cell
precision for pixel art), `tcod.tileset.load_truetype_font` + `procedural_block_elements` +
`load_tilesheet`, `load_bdf`, Windows `.FON` bitmaps decoded into tiles (`tpaint/fonfile.py`), per-glyph tile assignment, `Context.change_tileset` (live font
switching), `Context.recommended_console_size` (grid fitted to the window), `Console.rgb` numpy rendering, `draw_frame`, `tcod.los.bresenham`
(lines), `tcod.path.dijkstra2d` (flood fill), `Tileset.render` (PNG export), SDL clipboard
and text input.

Font: Classic Console Neue © DeeJayy, MIT (`fonts/LICENSE-clacon2.txt`). Other TrueType
fonts are rasterised with Pillow so they fill the cell.
