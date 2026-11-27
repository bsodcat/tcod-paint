"""tcod-paint - run with `python main.py [file.tpaint]`.

tcod features used here:
    tcod.context.new + present(keep_aspect, integer_scaling) - resizable, scaled window
    Context.convert_event      - mouse pixels -> fractional console cells (half-cell precision
                                 for pixel art comes from the fraction)
    Window.start_text_input    - SDL text events for the text tool and dialogs
    tcod.event.wait(timeout)   - real-time loop (blinking caret, marching ants)
    Context.recommended_console_size - the grid grows with the window / shrinks with the font
    Context.change_tileset     - live font switching (View > Font...)
    Window.min_size / size     - pixel-perfect: no shrinking below 1x, snap to clean sizes
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import tcod
import tcod.event

from tpaint import __version__
from tpaint.app import SCREEN_H, SCREEN_W, Editor, Settings
from tpaint.doc import Doc
from tpaint.fonts import FontManager


def main() -> None:
    settings = Settings()
    fonts = FontManager(settings["font_face"], settings["font_size"], settings["font_scale"])
    console = tcod.console.Console(SCREEN_W, SCREEN_H, order="F")
    flags = tcod.context.SDL_WINDOW_RESIZABLE | tcod.context.SDL_WINDOW_MAXIMIZED
    if settings["fullscreen"]:
        flags |= tcod.context.SDL_WINDOW_FULLSCREEN
    with tcod.context.new(columns=SCREEN_W, rows=SCREEN_H, tileset=fonts.tileset, vsync=True,
                          sdl_window_flags=flags, title=f"tcod-paint {__version__}") as context:
        editor = Editor(context, fonts, settings)
        if len(sys.argv) > 1 and Path(sys.argv[1]).exists():
            editor.set_doc(Doc.load(Path(sys.argv[1])))
        if context.sdl_window is not None:
            context.sdl_window.start_text_input()          # tcod/SDL: TextInput events for typing
        editor.update_title()
        if fonts.error:
            editor.say(fonts.error)
        while editor.running:
            editor.window_tick(context)                     # min size + snapping (pixel-perfect)
            size = editor.grid_size(context)
            if size != (console.width, console.height):     # window resized / font or view changed
                console = tcod.console.Console(*size, order="F")
            editor.draw(console)
            context.present(console, keep_aspect=True, integer_scaling=settings["pixel_perfect"])
            for event in tcod.event.wait(timeout=1 / 30):
                editor.handle(context.convert_event(event))  # tcod: pixel -> cell coordinates
                if not editor.running:
                    break
            if editor.fonts is not fonts:                   # font switched from the View menu
                fonts = editor.fonts


if __name__ == "__main__":
    try:
        main()
    except Exception:
        from tpaint.app import HOME
        log = HOME / "crash.log"
        try:
            log.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        traceback.print_exc()
        sys.exit(1)
