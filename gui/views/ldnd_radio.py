"""The Plugins page's USB Wi-Fi adapter card: ldnd.exe 0.0.5, set up here and started by pokeldn.

The player downloads ldnd.exe, Zadig and linux-firmware, gives the adapter Zadig's WinUSB driver, and puts ldnd.exe
and the unpacked firmware in the ``ldnd`` folder of pokeldn's data folder, where pokeldn finds them; any path can be
chosen instead. A session on the adapter starts ldnd.exe when its pipe is not open (gui/views/games.py,
App.start_ldnd; pokeldn/ldn/ldnd_daemon.py).
"""
from pokeldn.app.i18n import t as tr
import threading
from pathlib import Path

import flet as ft

from gui import theme as t
from gui.views.widgets import open_folder
from pokeldn.ldn import ldnd_daemon as ld
from pokeldn.ldn.ldnd import pipe_exists


def problem_text(key: str) -> str:
    """A Setup.problems key in the player's words."""
    return {
        "windows": tr('ldnd.problem_windows', 'ldnd.exe runs on Windows only.'),
        "no_exe": tr('ldnd.problem_no_exe', 'No ldnd.exe yet: put it in the ldnd folder, or choose it.'),
        "exe_gone": tr('ldnd.problem_exe_gone', 'ldnd.exe is no longer where you chose it.'),
        "no_firmware": tr('ldnd.problem_no_firmware', 'No linux-firmware folder yet: unzip it into the ldnd folder, or choose it.'),
        "firmware_gone": tr('ldnd.problem_firmware_gone', 'The linux-firmware folder is no longer where you chose it.'),
        "not_firmware": tr('ldnd.problem_not_firmware', 'That folder is not linux-firmware: choose the one with the WHENCE file in it.'),
        "no_usb": tr('ldnd.problem_no_usb', 'No adapter chosen: pick it below, or type its USB ID.'),
    }.get(key, key)


class LdndRadio:
    """The card's state between renders: the adapters last found, and whether ldnd's output shows."""

    def __init__(self, view):
        self.view = view
        self.devices: list[ld.UsbDevice] | None = None
        self.looking = False
        self.show_output = False
        self.message, self.message_color = "", t.BLUE
        listeners = getattr(view.app, "ldnd_listeners", None)
        if listeners is not None:
            listeners.append(self._changed)

    @property
    def app(self):
        return self.view.app

    def _changed(self) -> None:
        """ldnd.exe said something, or the adapters were listed: redraw if the page is showing."""
        try:
            shown = self.view.column.page is not None
        except RuntimeError:          # Flet raises for a control not on a page
            shown = False
        if shown:
            self.view.render(update=True)

    # Layout

    def control(self) -> ft.Control:
        s = self.app.settings
        setup = ld.Setup.of(s)
        if self.devices is None and not self.looking:
            self._look()
        label, color, icon = self._state(setup)
        rows: list[ft.Control] = [
            t.text(tr('ldnd.intro', 'Trade and host through a USB Wi-Fi adapter instead of an ESP32 board. pokeldn '
                      'starts ldnd.exe for you when a session needs it; you download three things once.'), 12, t.MUTED),
            ft.Row([
                t.secondary_button(tr('ldnd.get_ldnd', 'ldnd.exe 0.0.5'), lambda e: self._open(ld.LDND_URL), "download"),
                t.secondary_button(tr('ldnd.get_zadig', 'Zadig'), lambda e: self._open(ld.ZADIG_URL), "download"),
                t.secondary_button(tr('ldnd.get_firmware', 'linux-firmware'), lambda e: self._open(ld.FIRMWARE_URL), "download"),
            ], spacing=8, wrap=True),
            t.step_list([
                tr('ldnd.step_folder', 'Put ldnd.exe in the ldnd folder, and unzip linux-firmware there so it holds a '
                   'linux-firmware-... folder. Updates never touch it. Anywhere else works too: choose the paths below.'),
                tr('ldnd.step_zadig', 'In Zadig, choose Options, List All Devices, pick the adapter (unplug it to see which '
                   'entry goes), then Replace Driver with WinUSB and replug the adapter. Windows cannot use it for Wi-Fi '
                   'again until you restore its driver in Device Manager.'),
                tr('ldnd.step_adapter', 'Pick the adapter below, then Start, or just start a session.'),
            ]),
            ft.Row([t.secondary_button(tr('ldnd.open_folder', 'Open the ldnd folder'),
                                       lambda e: open_folder(str(ld.folder())), "folder")], spacing=8),
        ]
        packed = ld.packed_firmware() if setup.firmware is None else None
        if packed is not None:
            rows.append(t.badge(tr('ldnd.still_packed', '{name} is still zipped: unzip it in the ldnd folder.',
                                   name=packed.name), t.AMBER, "warning-diamond"))
        rows.append(self._path_row(tr('ldnd.exe_label', 'ldnd.exe'), setup.exe, setup.exe_from_folder, "ldnd_exe",
                                   self._pick_exe))
        rows.append(self._path_row(tr('ldnd.firmware_label', 'linux-firmware folder'), setup.firmware,
                                   setup.firmware_from_folder, "ldnd_firmware", self._pick_firmware))
        rows.append(self._usb(setup))
        rows.append(ft.Row([t.switch(s.ldnd_start, self._autostart),
                            t.text(tr('ldnd.autostart', 'Start ldnd.exe for me when a session needs it'), 13, expand=True)],
                           spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER))
        problems = setup.problems()
        rows += [t.badge(problem_text(key), t.AMBER, "warning-diamond") for key in problems]
        running = self.app.ldnd.running()
        rows.append(ft.Row([
            t.button(tr('ldnd.start', 'Start ldnd.exe'), self._start, "play",
                     disabled=bool(problems) or running or pipe_exists(setup.pipe)),
            t.secondary_button(tr('ldnd.stop', 'Stop'), self._stop, "stop", disabled=not running),
            t.link_button(tr('ldnd.hide_output', 'Hide its output') if self.show_output else
                          tr('ldnd.show_output', 'Show its output'), self._toggle_output),
        ], spacing=8, wrap=True))
        if self.message:
            rows.append(t.badge(self.message, self.message_color, "circle-info"))
        if self.show_output:
            rows.append(self._output())
        return t.card(tr('ldnd.title', 'USB Wi-Fi adapter'), ft.Column(rows, spacing=12, tight=True),
                      trailing=t.chip(label, icon, color))

    def _state(self, setup: ld.Setup) -> tuple[str, str, str]:
        state = self.app.ldnd.state()
        if state == "ready":
            return tr('ldnd.state_running', 'Running'), t.GREEN, "check"
        if state == "starting":
            return tr('ldnd.state_starting', 'Opening the adapter...'), t.BLUE, "refresh"
        if pipe_exists(setup.pipe):
            return tr('ldnd.state_outside', 'Running (started outside pokeldn)'), t.GREEN, "check"
        if state == "exited":
            return tr('ldnd.state_exited', 'Stopped (code {code})', code=self.app.ldnd.exit_code), t.RED, "warning-diamond"
        if setup.problems():
            return tr('ldnd.state_not_set_up', 'Not set up'), t.FAINT, "circle-info"
        return tr('ldnd.state_ready', 'Ready to start'), t.BLUE, "play"

    def _path_row(self, label: str, value: Path | None, found: bool, key: str, pick) -> ft.Control:
        chosen = bool(getattr(self.app.settings, key))
        field = t.field(label, str(value) if value else "", hint=tr('ldnd.in_folder_hint', 'in the ldnd folder'),
                        mono=True, expand=True, on_blur=lambda e, k=key: self._typed_path(k, e),
                        on_submit=lambda e, k=key: self._typed_path(k, e))
        hint = (tr('ldnd.found_in_folder', 'Found in the ldnd folder') if found else
                tr('ldnd.chosen', 'Chosen') if chosen else "")
        return ft.Column([
            ft.Row([field, t.secondary_button(tr('ldnd.choose', 'Choose...'), pick, "folder")],
                   spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            *([ft.Row([t.text(hint, 11, t.FAINT, expand=True),
                       *([t.link_button(tr('ldnd.use_folder', "Use the ldnd folder's"),
                                        lambda e, k=key: self._set(k, ""))] if chosen else [])],
                      spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)] if hint else []),
        ], spacing=2, tight=True)

    def _usb(self, setup: ld.Setup) -> ft.Control:
        devices = self.devices or []
        not_zadig = tr('ldnd.not_on_winusb', ' - not on WinUSB yet')
        options = [(d.usb_id, f"{d.name} ({d.usb_id})" + ("" if d.zadig else not_zadig)) for d in devices]
        known = {d.usb_id for d in devices}
        picker = t.dropdown(options, setup.usb if setup.usb in known else None, on_select=self._pick_usb,
                            disabled=not devices, hint_text=tr('ldnd.adapter_hint', 'Pick the adapter plugged in'),
                            hint_style=ft.TextStyle(size=13, color=t.FAINT))
        typed = t.field(tr('ldnd.usb_id_label', 'USB ID'), setup.usb or self.app.settings.ldnd_usb, hint="0BDA:B812",
                        mono=True, width=None if t.compact else 150, expand=t.compact,
                        on_blur=self._typed_usb, on_submit=self._typed_usb)
        rows: list[ft.Control] = [ft.Row([
            picker, *([] if t.compact else [typed]),
            t.icon_button("refresh", self._look_again, tr('ldnd.look_again', 'Look again'), disabled=self.looking),
            *([ft.ProgressRing(width=16, height=16, stroke_width=2, color=t.BLUE)] if self.looking else []),
        ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)]
        if t.compact:
            rows.append(ft.Row([typed]))
        if self.devices is not None and not devices:
            rows.append(t.text(tr('ldnd.no_adapters', 'No adapter on WinUSB (or on its own Windows Wi-Fi driver) is plugged '
                                  'in. Plug it in and look again, or type its USB ID.'), 12, t.MUTED))
        chosen = next((d for d in devices if d.usb_id == setup.usb), None)
        if chosen is not None and not chosen.zadig:
            rows.append(t.badge(tr('ldnd.still_windows_driver', '{name} still has its Windows driver ({driver}). Install '
                                   'WinUSB for it with Zadig first.', name=chosen.name, driver=chosen.driver or '-'),
                                t.AMBER, "warning-diamond"))
        return ft.Column(rows, spacing=6, tight=True)

    def _output(self) -> ft.Control:
        lines = list(self.app.ldnd.lines) or [tr('ldnd.no_output', 'Nothing yet.')]
        return ft.Container(ft.ListView([t.text(line, 11, t.MUTED, font_family=t.MONO, selectable=True)
                                         for line in lines], spacing=2, auto_scroll=True),
                            height=180, bgcolor=t.BG, border_radius=10, padding=10)

    # Actions

    def _open(self, url: str) -> None:
        self.app.page.run_task(self.app.open_url, url)

    def _say(self, text: str, color: str = t.BLUE) -> None:
        self.message, self.message_color = text, color

    def _set(self, key: str, value) -> None:
        setattr(self.app.settings, key, value)
        self.app.settings.save()
        self.view.render(update=True)

    def _typed_path(self, key: str, e) -> None:
        value = (e.control.value or "").strip().strip('"')
        found = ld.find_exe() if key == "ldnd_exe" else ld.find_firmware()
        if value and found is not None and Path(value) == found:
            value = ""                           # the ldnd folder's own: keep following it
        if key == "ldnd_firmware" and value:
            value = str(ld.firmware_root(Path(value)))
        if value != getattr(self.app.settings, key):
            self._set(key, value)

    def _typed_usb(self, e) -> None:
        text = (e.control.value or "").strip()
        value = ld.normal_usb_id(text)
        if text and not value:
            self._say(tr('ldnd.bad_usb_id', '{text} is not a USB ID: it is two 4-digit hex numbers, VID:PID, as Zadig '
                         'shows it.', text=text), t.RED)
            self.view.render(update=True)
            return
        self._say("")
        if value != self.app.settings.ldnd_usb:
            self._set("ldnd_usb", value)

    def _pick_usb(self, e) -> None:
        if e.control.value:
            self._say("")
            self._set("ldnd_usb", e.control.value)

    async def _pick_exe(self, e) -> None:
        files = await self.app.picker.pick_files(dialog_title=tr('ldnd.choose_exe', 'Choose ldnd.exe'),
                                                 allowed_extensions=["exe"])
        if files and files[0].path:
            self._set("ldnd_exe", files[0].path)

    async def _pick_firmware(self, e) -> None:
        path = await self.app.picker.get_directory_path(
            dialog_title=tr('ldnd.choose_firmware', 'Choose the unzipped linux-firmware folder'))
        if path:
            self._set("ldnd_firmware", str(ld.firmware_root(Path(path))))

    def _autostart(self, e) -> None:
        self._set("ldnd_start", bool(e.control.value))

    def _look(self) -> None:
        self.looking = True

        def work() -> None:
            try:
                found = ld.usb_devices()
            except Exception:
                found = []
            self.app.ui(lambda: self._found(found))

        threading.Thread(target=work, daemon=True, name="usb-adapters").start()

    def _found(self, found: list) -> None:
        """On the UI loop, like every other settings change, so two saves never race for settings.json."""
        self.devices, self.looking = found, False
        likely = ld.likely_adapter(found)
        if self.app.settings.ldnd_usb == "" and likely is not None:
            self.app.settings.ldnd_usb = likely.usb_id     # the only Wi-Fi adapter on WinUSB
            self.app.settings.save()
        self._changed()

    def _look_again(self, e) -> None:
        self._look()
        self.view.render(update=True)

    def _start(self, e) -> None:
        try:
            self.app.ldnd.start(ld.Setup.of(self.app.settings))
        except (OSError, ValueError) as error:
            self._say(tr('ldnd.could_not_start', 'ldnd.exe did not start: {error}', error=error), t.RED)
            self.view.render(update=True)
            return
        self._say(tr('ldnd.started', 'Started ldnd.exe; it opens the adapter in a few seconds.'))
        self.show_output = True
        self.view.render(update=True)

        def wait() -> None:
            if self.app.ldnd.wait_ready():
                msg, color = tr('ldnd.ready', 'ldnd.exe is running: sessions on the adapter use it.'), t.GREEN
            elif self.app.ldnd.state() == "exited":
                msg, color = tr('ldnd.stopped_early', 'ldnd.exe stopped before opening the adapter: {last}',
                                last=self.app.ldnd.last_words() or '-'), t.RED
            elif self.app.ldnd.running():
                msg, color = tr('ldnd.still_opening', 'ldnd.exe has not opened the adapter yet; check its output below.'), t.AMBER
            else:
                return    # stopped by the user; keep "Stopped ldnd.exe."

            def done() -> None:
                self._say(msg, color)
                notify = getattr(self.app, "_notify_ldnd", None)
                if notify is not None:
                    notify()
                else:
                    self._changed()

            self.app.ui(done)

        threading.Thread(target=wait, daemon=True, name="ldnd-wait").start()

    def _stop(self, e) -> None:
        self.app.ldnd.stop()
        self._say(tr('ldnd.stopped', 'Stopped ldnd.exe.'))
        self.view.render(update=True)

    def _toggle_output(self, e) -> None:
        self.show_output = not self.show_output
        self.view.render(update=True)
