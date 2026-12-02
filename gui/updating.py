"""The small window the new app shows while it replaces the old one (pokeldn.app.update.apply).

The old app closes its window once this one is up (update.READY); this one closes once the new app
has opened (it removes update.OUTCOME). docs/gui.md (Updates).
"""
from pokeldn.app.i18n import t as tr
import os
import threading
from pathlib import Path

from pokeldn.app import update
from pokeldn.app.paths import ROOT


def run(new: Path, target: Path, pid: int, version: str) -> int:
    shown: list = []          # the page, once the window is up
    closed = threading.Event()
    result = {}
    # Beside new, not this process's own data folder: an administrator's helper may be another user.
    outcome, ready = new.parent / update.OUTCOME.name, new.parent / update.READY.name

    def work():
        result["ok"] = update.apply(new, target, pid, version, outcome=outcome, helper=os.getpid())
        update.wait_for(lambda: not outcome.exists(), 60.0)
        if shown and not closed.is_set():
            # os._exit with the window open leaves Flet's viewer orphaned on its "Working..." screen.
            try:
                shown[0].run_task(shown[0].window.destroy)
            except Exception:
                pass
        if closed.wait(10.0):
            return
        os._exit(0 if result["ok"] else 1)

    # The window is a courtesy: the swap never waits on it, and runs to its end if the window fails.
    worker = threading.Thread(target=work)
    worker.start()
    try:
        import flet as ft
        from gui import drop, theme as t

        def main(page: ft.Page) -> None:
            page.title = "pokeldn"
            page.theme_mode = ft.ThemeMode.DARK
            page.theme = page.dark_theme = t.app_theme()
            page.bgcolor = page.window.bgcolor = t.BG
            page.padding = 24
            page.window.width, page.window.height = 400, 150
            page.window.resizable = page.window.maximizable = False
            page.window.title_bar_hidden = page.window.title_bar_buttons_hidden = True
            page.add(ft.Row([
                ft.ProgressRing(width=24, height=24, stroke_width=3, color=t.BLUE),
                ft.Column([t.text(tr('updating.updating_pokeldn_to_79e623', 'Updating pokeldn to {value0}', value0=version), 15, weight=ft.FontWeight.W_600),
                           t.text(tr('updating.pokeldn_opens_again_in_a_moment_b63bb9', 'pokeldn opens again in a moment.'), 12, t.MUTED)], spacing=4, tight=True),
            ], spacing=18, vertical_alignment=ft.CrossAxisAlignment.CENTER, expand=True))
            page.run_task(t.show_window, page)
            shown.append(page)
            ready.touch()

        drop.use_client()
        ft.run(t.shown_on_failure(main), assets_dir=os.path.join(ROOT, "gui", "assets"), view=ft.AppView.FLET_APP_HIDDEN)
    except Exception:   # no window: the swap goes on without one
        pass
    closed.set()
    worker.join()       # a window the user closed early waits here for the swap
    return 0 if result.get("ok") else 1
