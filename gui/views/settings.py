import asyncio
import copy
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import flet as ft

from gui import theme as t
from gui.app import keys_problem
from pokeldn import __version__, console_trainer, pokemon, plugins
from pokeldn.app.paths import SESSION
from pokeldn.app.sprites import CACHE, ITEMS, RIBBONS
from pokeldn.app.settings import GEN3, VERSION_GAME, switch_ids_valid
from pokeldn.app import backup, mcp, preview, storage
from gui.views.widgets import PathField, open_folder
from pokeldn.app.i18n import t as tr

LANGUAGES = (("2", tr("settings.language_english", "English")),
             ("3", tr("settings.language_french", "French")),
             ("5", tr("settings.language_german", "German")),
             ("4", tr("settings.language_italian", "Italian")),
             ("7", tr("settings.language_spanish", "Spanish")),
             ("1", tr("settings.language_japanese", "Japanese")),
             ("8", tr("settings.language_korean", "Korean")),
             ("9", tr("settings.language_simplified_chinese", "Simplified Chinese")),
             ("10", tr("settings.language_traditional_chinese", "Traditional Chinese")))
# Legends Z-A alone has Latin American Spanish, LanguageID 11 (docs/za.md); no earlier title accepts it.
LANGUAGES_ZA = LANGUAGES + (("11", tr("settings.language_latin_american_spanish", "Latin American Spanish")),)

# The games a trainer per game names, in the app's order, a game sold as two versions as each version (VERSIONS);
# Ruby, Sapphire and Emerald only where they show.
TRAINER_GAMES = (("firered", tr("settings.game_firered", "FireRed")),
                 ("leafgreen", tr("settings.game_leafgreen", "LeafGreen")),
                 ("rse", tr("settings.game_rse", "Ruby, Sapphire and Emerald")),
                 ("pikachu", tr("settings.game_pikachu", "Let's Go Pikachu")),
                 ("eevee", tr("settings.game_eevee", "Let's Go Eevee")),
                 ("sword", tr("settings.game_sword", "Sword")),
                 ("shield", tr("settings.game_shield", "Shield")),
                 ("bd", tr("settings.game_bd", "Brilliant Diamond")),
                 ("sp", tr("settings.game_sp", "Shining Pearl")),
                 ("pla", tr("settings.game_pla", "Legends Arceus")),
                 ("scarlet", tr("settings.game_scarlet", "Scarlet")),
                 ("violet", tr("settings.game_violet", "Violet")),
                 ("za", tr("settings.game_za", "Legends Z-A")))

LINKS = ((tr('settings.documentation_c20592', 'Documentation'), "https://decryptu.github.io/pokeldn/"),
         (tr('settings.github_f911e4', 'GitHub'), "https://github.com/Decryptu/pokeldn"))


class SettingsView:
    def __init__(self, app):
        self.app = app
        self.keys_state = ft.Container()
        self.sprite_state = t.text("", 12, t.MUTED)
        self.update_state = t.text("", 12, t.MUTED)
        self.trainer_state = t.text("", 12, t.MUTED, visible=False)
        self.storage_state = t.text(tr('settings.checking_local_files_77c76c', 'Checking local files...'), 12, t.MUTED)
        self.storage_result = t.text("", 12, t.MUTED, visible=False)
        self.storage_inventory = storage.Inventory()
        self.storage_work = False
        self.clear_button = t.button(tr('settings.clear_local_files_2f0392', 'Clear local files'), self._clear_local, "folder", filled=False,
                                     disabled=True)
        self.backup_state = t.text("", 12, t.MUTED, visible=False)
        self.backup_work = False
        self.shown = self.asked = False
        app.update_listeners.append(self._update_shown)
        self._update_text()
        self.show_advanced = False
        self.query = ""
        self.search_field = t.field(hint=tr('settings.search_the_settings', 'Search the settings'),
                                    prefix_icon=ft.Container(t.pixel_icon("search", color=t.FAINT),
                                                             width=40, alignment=ft.Alignment.CENTER),
                                    on_change=self._search)
        # The game a trainer per game edits; a restart must not look like the trainer was forgotten.
        self.trainer_game = app.settings.last_edited(dict(TRAINER_GAMES)) or "firered"
        self.show_fallback_trainer = False
        self.column = ft.Column(spacing=t.GAP)
        self.scroll = t.readable(self.column, 760)
        self.control = self.scroll
        self.render()

    def enter(self, **_) -> None:
        self.shown = True
        self._storage_refresh()

    def leave(self) -> None:
        self.shown = False

    def save(self, name: str, value) -> None:
        setattr(self.app.settings, name, value)
        self.app.settings.save()

    def render(self) -> None:
        s = self.app.settings
        home = lambda: os.path.expanduser("~")   # noqa: E731
        keys = PathField(self.app.picker, home, s.keys, "file", ("keys",), self._keys)
        received = PathField(self.app.picker, home, s.received, "dir", on_change=lambda v: self.save("received", v))
        self._keys(s.keys, update=False)
        speed = t.dropdown([("921600", tr('settings.921600_default_1702d5', '921600 (default)')), ("1500000", tr('settings.1500000_faster_needs_a_good_cable_f5b9b7', '1500000 (faster, needs a good cable)'))],
                           str(s.baud), on_select=lambda e: self.save("baud", int(e.control.value)))
        power = t.dropdown([("0", tr('settings.automatic_default', 'Automatic (default)')),
                            ("20", tr('settings.full_20_dbm', 'Full (20 dBm)')), ("15", "15 dBm"), ("11", "11 dBm"),
                            ("8.5", "8.5 dBm")],
                           f"{s.tx_power:g}", on_select=lambda e: self.save("tx_power", float(e.control.value)))

        trainer = self._trainer()

        def entry(title, body=None, description="", trailing=None, keywords=""):
            # The search reads a card's title, description and any extra keywords (docs/gui.md, Settings search).
            return f"{title} {description} {keywords}".strip(), t.card(title, body, description, trailing=trailing)

        def switch(name, label, help_):
            return entry(label, None, help_,
                         trailing=t.switch(getattr(s, name), lambda e: self.save(name, e.control.value)))

        def link(label, url):
            return t.link_button(label, lambda e: self.app.page.run_task(self.app.open_url, url))

        def section(label):
            return None, ft.Container(t.text(label, 12, t.MUTED, weight=ft.FontWeight.W_600),
                                      padding=ft.Padding(4, 8, 0, 0))

        advanced = [
            entry(tr('settings.serial_speed_1ed128', 'Serial speed'), speed, tr('settings.how_fast_the_computer_talks_to_the_board_keep_the_defau_4942ca', 'Keep the default unless a guide says otherwise.')),
            entry(tr('settings.transmit_power', 'Transmit power'), power, tr('settings.transmit_power_help', 'Automatic uses 8.5 dBm on ESP32-C3 and full power on other boards.')),
            switch("board_trace", tr('settings.record_the_board_s_serial_traffic_e599a1', "Record the board's serial traffic"),
                   tr('settings.adds_the_board_s_counters_and_every_serial_message_to_t_615de0', 'Include board counters and serial messages in session records for bug reports.')),
            entry(tr('settings.home_tracker_2e98ab', 'HOME tracker'), t.dropdown([("empty", tr('settings.leave_it_empty_default_3eca45', 'Leave it empty (default)')), ("made", tr('settings.make_one_495c86', 'Make one'))],
                                              s.home_tracker, on_select=lambda e: self._home_tracker(e.control.value)),
                   tr('settings.what_the_bank_the_pokemon_builder_and_mystery_gift_simu_2ba22b', 'PKHeX flags an empty tracker; Pokemon HOME refuses a generated one.')),
            entry(tr('settings.allow_illegal', 'Allow non-legal Pokemon'), None,
                   tr('settings.allow_illegal_detail', 'Build, import, and trade Pokemon PKHeX flags as non-legal. Back up your save; GTS remains legal-only.'),
                   trailing=t.switch(s.allow_illegal, lambda e: self._allow_illegal(e.control.value))),
            entry(tr('settings.bank_illegal', 'Import non-legal Pokemon into the bank'), None,
                   tr('settings.bank_illegal_detail', 'Keep non-legal Pokemon when importing into the bank. Trading them still requires Allow non-legal Pokemon.'),
                   trailing=t.switch(s.bank_illegal, lambda e: self._bank_illegal(e.control.value))),
            entry(tr('settings.pokemon_sprites_bba928', 'Pokemon sprites'), ft.Row([t.button(tr('settings.clear_the_cache_883bc1', 'Clear the cache'), self._clear_sprites, "refresh",
                                                        filled=False), self.sprite_state], spacing=10),
                   tr('settings.pixel_art_sprites_come_from_pokeapi_and_are_kept_on_thi_a49320', 'Downloaded from PokeAPI and cached locally.'),
                   trailing=t.switch(s.sprites, lambda e: self.save("sprites", e.control.value))),
        ]
        self.title = ft.Container(ft.Row([t.pixel_icon("gear", size=24, color=t.RED),
                                          t.text(tr('settings.settings_74a883', 'Settings'), 22, weight=ft.FontWeight.W_600)],
                                         spacing=10),
                                  padding=ft.Padding(4, 12, 0, 0))
        self.main = [
            section(tr('settings.your_setup_d0e2ca', 'Your setup')),
            entry(tr('settings.app_language_b8352b', 'App language'), t.dropdown(
                [("", tr('settings.english_ba118b', 'English')), *((p.id, p.name) for p in plugins.discover() if p.locale and not p.error)],
                s.app_language, on_select=lambda e: self._language(e.control.value)),
                tr('settings.community_language_packs_restart_pokeldn_to_apply_this__f11c09', 'Requires restart.')),
            entry(tr('settings.switch_keys_f1b42d', 'Switch keys'), ft.Column([keys.control, self.keys_state], spacing=8),
                   tr('settings.prod_keys_dumped_from_your_own_console_needed_to_talk_t_26673c', 'prod.keys dumped from your console. Stays on this computer.')),
            entry(tr('settings.your_trainer_d70afb', 'Your trainer'), trainer,
                   tr('settings.your_trainer_detail', 'Original trainer (OT) and IDs for Pokemon pokeldn builds.'),
                   keywords=" ".join((
                       tr('settings.receiver_owns', "Give traded Pokemon to the receiver's trainer"),
                       tr('settings.receiver_owns_detail', "Use the receiving console's OT and IDs for built trades. Files and banked Pokemon keep their own."),
                       tr('settings.trainer_per_game', 'A different trainer for each game'),
                       tr('settings.find_mine', 'Find mine'),
                       "OT TID SID Secret ID",
                   ))),
            switch("retry_trades", tr('settings.retry_trades', 'Retry failed trades'),
                   tr('settings.retry_trades_detail', 'Retry up to 3 times after 15 s if a trade fails.')),
            switch("larger_text", tr('settings.larger_text', 'Larger text'),
                   tr('settings.larger_text_detail', 'Requires restart.')),
            switch("board_screen", tr('settings.board_screen', "Show the board's screen"),
                   tr('settings.board_screen_detail', "Show the board's status display in the Session panel.")),
            entry(tr('settings.received_pokemon_1d657d', 'Received Pokemon'), ft.Row([ft.Container(received.control, expand=True),
                                               t.icon_button("external-link",
                                                             lambda e: open_folder(os.path.expanduser(s.received)),
                                                             tr('settings.open_it_acfe1b', 'Open it'))]),
                   ""),
            section(tr('settings.ai_section', 'AI assistants')),
            entry(tr('settings.ai_access', 'Let AI assistants use pokeldn'), self._assistant_body(),
                  tr('settings.ai_access_detail', 'Claude, ChatGPT, Gemini and other assistants on this computer can start trades, '
                     'gifts and raids, and change these settings. Only apps on this computer can connect.'),
                  trailing=t.switch(s.mcp, lambda e: self._assistant(e.control.value))),
            section(tr('settings.storage_a69c4d', 'Storage')),
            entry(tr('settings.local_files_3eb956', 'Local files'), ft.Column([
                self.storage_state,
                ft.Row([self.clear_button], spacing=10),
                self.storage_result,
            ], spacing=8),
                   tr('settings.free_space_used_by_session_records_logs_temporary_offer_f7ffba', 'Clear session logs, captures, and temporary files. Keeps received Pokemon, keys, and settings.')),
            entry(tr('settings.backup', 'Backup and restore'), ft.Column([
                ft.Row([t.button(tr('settings.backup_make', 'Back up...'), self._backup, "download", filled=False,
                                 disabled=self.backup_work),
                        t.button(tr('settings.backup_restore', 'Restore...'), self._pick_restore, "upload", filled=False,
                                 disabled=self.backup_work)], spacing=10, wrap=True),
                self.backup_state,
            ], spacing=8),
                   tr('settings.backup_detail', 'Settings, bank, received Pokemon, saves, GTS listings, and macros. Excludes keys and plugins.')),
            section(tr('settings.bug_reports_aa0e58', 'Bug reports')),
            entry(tr('settings.record_every_session_f5f9d8', 'Record every session'), ft.Row([t.button(tr('settings.open_the_records_6fade1', 'Open the records'), lambda e: open_folder(
                str(SESSION / "captures")), "folder", filled=False)]),
                   tr('settings.keeps_a_small_record_of_each_session_when_something_fai_b8e93e', 'Save session captures for bug reports.'),
                   trailing=t.switch(s.capture, lambda e: self.save("capture", e.control.value))),
            switch("private_logs", tr('settings.private_logs', 'Hide personal details in logs'),
                   tr('settings.private_logs_detail', 'Mask trainer names, IDs, MACs, and paths in logs.')),
        ]
        self.toggle = ft.Row([t.link_button(tr('settings.hide_advanced_settings_82557c', 'Hide advanced settings') if self.show_advanced else tr('settings.show_advanced_settings_c0d5bf', 'Show advanced settings'),
                                            self._toggle_advanced)])
        self.advanced = [section(tr('settings.advanced_section', 'Advanced settings')), *advanced]
        self.tail = [
            section(tr('settings.app_section', 'The app')),
            entry(tr('settings.updates_22e2ba', 'Updates'), ft.Row([t.button(tr('settings.check_now_2937cf', 'Check now'), self._check_update, "refresh", filled=False),
                                      self.update_state], spacing=10),
                   tr('settings.asks_github_for_a_newer_pokeldn_when_the_app_starts_and_b07880', 'Check GitHub and plugin sources on startup.'),
                   trailing=t.switch(s.check_updates, lambda e: self.save("check_updates", e.control.value))),
            entry(tr('settings.about_pokeldn_7bfa4b', 'About pokeldn {value0}', value0=__version__), ft.Row([link(label, url) for label, url in LINKS], spacing=4),
                   tr('settings.pokeldn_is_agplv3_pokemon_are_checked_with_pkhex_core_g_689838', 'pokeldn is AGPLv3. Pokemon are checked with PKHeX.Core (GPLv3).')),
        ]
        self._fill()

    # AI assistants (gui/assistant.py, docs/ai_assistants.md)

    def _assistant_body(self) -> ft.Control | None:
        s, assistant = self.app.settings, getattr(self.app, "assistant", None)
        if not s.mcp or assistant is None:
            return None
        if assistant.http is None:
            return t.text(tr('settings.ai_not_running', 'Not running: {value0}', value0=self.assistant_error or '?'), 12, t.RED)
        claude = mcp.claude_desktop_config()
        added = mcp.in_json_config(claude)
        self.assistant_state = t.text(self._assistant_line(), 12, t.MUTED)
        if self._assistant_seen not in assistant.listeners:
            assistant.listeners.append(self._assistant_seen)
        buttons = [
            t.button(tr('settings.ai_claude_added', 'Added to Claude Desktop') if added else
                     tr('settings.ai_add_claude', 'Add to Claude Desktop'), self._add_claude,
                     "check" if added else "plug", filled=not added),
            t.secondary_button(tr('settings.ai_other_apps', 'Other apps...'), self._assistant_setup, "copy"),
            t.secondary_button(tr('settings.ai_rotate_token', 'New token'), self._rotate_token, "reload"),
        ]
        if added:
            buttons.append(t.secondary_button(tr('settings.ai_remove_claude', 'Remove from Claude'),
                                              self._remove_claude, "close"))
        if assistant.allow_all and s.mcp_ask:
            buttons.append(t.secondary_button(tr('settings.ai_ask_again', 'Ask again'),
                                              self._reset_allow_all, "shield"))
        return ft.Column([
            ft.Row(buttons, spacing=10, wrap=True),
            self.assistant_state,
            ft.Row([t.switch(s.mcp_ask, lambda e: self.save("mcp_ask", e.control.value)),
                    t.text(tr('settings.ai_ask', 'Ask before an assistant changes anything or starts a session'), 13, t.TEXT,
                           expand=True)], spacing=8),
        ], spacing=10)

    def _assistant_line(self) -> str:
        assistant = getattr(self.app, "assistant", None)
        calls = assistant.calls if assistant else 0
        if not calls:
            return tr('settings.ai_ready', 'Ready. Ask your assistant something like "Host a Scarlet/Violet trade".')
        who = getattr(assistant, "client_name", "")
        base = (tr('settings.ai_used_one', 'Connected · 1 request since launch') if calls == 1 else
                tr('settings.ai_used', 'Connected · {value0} requests since launch', value0=calls))
        if who:
            base = f"{who} · {base}"
        last = getattr(assistant, "last_tool", "")
        if last:
            base = f"{base} · {last}"
        return base

    def _assistant_seen(self) -> None:
        state = getattr(self, "assistant_state", None)
        if state is not None and self.shown:
            state.value = self._assistant_line()
            try:
                state.update()
            except RuntimeError:
                pass

    assistant_error = ""

    def _assistant(self, on: bool) -> None:
        self.save("mcp", on)
        self.assistant_error = self.app.start_assistant() if on else ""
        if not on:
            self.app.assistant.stop()
        self.render()
        self.column.update()

    def _add_claude(self, e) -> None:
        path = mcp.claude_desktop_config()
        try:
            mcp.add_to_json_config(path)
        except (OSError, ValueError) as error:
            self.app.page.show_dialog(ft.SnackBar(ft.Text(str(error)), duration=6000))
            return
        self.render()
        self.column.update()
        self.app.page.show_dialog(ft.SnackBar(ft.Text(tr('settings.ai_claude_restart',
            'Added. Quit and reopen Claude Desktop, then ask it to use pokeldn.')), duration=6000))

    def _remove_claude(self, e) -> None:
        path = mcp.claude_desktop_config()
        try:
            mcp.remove_from_json_config(path)
        except (OSError, ValueError) as error:
            self.app.page.show_dialog(ft.SnackBar(ft.Text(str(error)), duration=6000))
            return
        self.render()
        self.column.update()
        self.app.page.show_dialog(ft.SnackBar(ft.Text(tr('settings.ai_claude_removed',
            'Removed from Claude Desktop. Quit and reopen Claude Desktop to apply.')), duration=6000))

    def _rotate_token(self, e) -> None:
        try:
            self.app.assistant.rotate_token()
        except OSError as error:
            self.app.page.show_dialog(ft.SnackBar(ft.Text(str(error)), duration=6000))
            return
        self.render()
        self.column.update()
        self.app.page.show_dialog(ft.SnackBar(ft.Text(tr('settings.ai_token_rotated',
            'Token replaced. HTTP clients need the new token from Other apps...; stdio clients update automatically.')),
            duration=6000))

    def _reset_allow_all(self, e) -> None:
        self.app.assistant.reset_allow_all()
        self.render()
        self.column.update()

    def _assistant_setup(self, e) -> None:
        http = self.app.assistant.http
        if http is None:
            return

        def block(name, text):
            async def copy(e):
                await self.app.copy(text)
            return ft.Column([ft.Row([t.text(name, 13, weight=ft.FontWeight.W_600, expand=True),
                                      t.icon_button("copy", copy, tr('settings.ai_copy', 'Copy'))]),
                              ft.Container(t.text(text, 11, t.SOFT, font_family=t.MONO, selectable=True),
                                           padding=10, border_radius=8,
                                           bgcolor=ft.Colors.with_opacity(0.45, "#000000"))], spacing=4)
        body = [t.text(tr('settings.ai_other_detail', 'Paste one of these into your assistant. The app must be open '
                          'with this setting on; a command opens it when it is closed.'), 13, t.MUTED)]
        body += [block(name, text) for name, text in mcp.snippets(http.url, http.token).items()]
        body.append(t.text(tr('settings.ai_chatgpt', 'ChatGPT and Gemini on the web cannot reach apps on your computer; '
                              'their desktop and command-line apps that take MCP servers can.'), 12, t.FAINT))
        self.app.page.show_dialog(t.dialog(
            title=t.text(tr('settings.ai_setup_title', 'Connect an AI assistant'), 17, weight=ft.FontWeight.W_600),
            content=ft.Column(body, spacing=12, width=560, height=460, scroll=ft.ScrollMode.AUTO),
            actions=[t.button(tr('settings.ai_done', 'Done'), lambda e: self.app.page.pop_dialog())]))

    def _search(self, e) -> None:
        self.query = e.control.value
        self._fill()
        self.column.update()

    def _fill(self) -> None:
        """A query shows every card whose title or description holds it, advanced ones included, under its section."""
        query = self.query.lower().strip()
        if not query:
            # Section headings of the advanced cards and the app's cards show only in search results.
            shown = [c for _, c in self.main] + [self.toggle] + \
                [c for text, c in (self.advanced if self.show_advanced else []) + self.tail if text is not None]
        else:
            shown, heading = [], None
            for text, control in self.main + self.advanced + self.tail:
                if text is None:
                    heading = control
                elif query in text.lower():
                    if heading is not None:
                        shown.append(heading)
                        heading = None
                    shown.append(control)
            if not shown:
                shown = [t.text(tr('settings.no_setting_matches', 'No setting matches.'), 12, t.MUTED)]
        self.column.controls = [self.title, self.search_field, *shown]


    def _trainer(self) -> ft.Control:
        """Decision-tree trainer configuration:
        1. Who owns built trades (Your trainer vs Receiving console).
           When Receiving console is chosen, manual trainer details collapse behind a Fallback trainer disclosure.
        2. Scope (One for all games vs Per game).
        3. Identity (Name, Gender, Language) and only the relevant ID row(s) + Find mine."""
        s = self.app.settings
        game = self.trainer_game if s.per_game_trainer else None
        is_gba = VERSION_GAME.get(game, game) in GEN3 if game else False
        shown = s.own(game) if game else {"ot": s.ot, "gender": s.gender, "language": s.language}
        game_status = ft.Row(spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        def refresh_game_status(update: bool = False) -> None:
            if not game:
                return
            if s.has_own(game):
                game_status.controls = [
                    t.chip(tr('settings.trainer_custom', 'Custom'), color=t.BLUE),
                    t.link_button(tr('settings.trainer_reset', 'Reset to shared'), lambda e: self._reset_trainer_game(game)),
                ]
            else:
                game_status.controls = [
                    t.text(tr('settings.trainer_using_shared', 'Using shared trainer — edit any field below to customize.'), 12, t.MUTED),
                ]
            if update:
                try:
                    game_status.update()
                except RuntimeError:
                    pass

        def store(key, value):
            if game:
                was_custom = s.has_own(game)
                s.set_own(game, key, value)
                if not was_custom:
                    refresh_game_status(update=True)
            else:
                self.save(key, value)

        def column(label, control):
            return ft.Column([t.text(label, 11, t.MUTED), control], spacing=4, expand=True,
                             alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

        def number(key, label, valid, size, value, on_valid=None):
            def changed(e):
                good = e.control.value.isdigit() and valid(int(e.control.value))
                if good:
                    store(key, int(e.control.value))
                t.mark_invalid(e.control, not good)
                e.control.update()
                if good and on_valid:
                    on_valid(e.control)
            return column(label, t.field(value=str(value), mono=True, digits=True, limit=size, on_change=changed))

        def ids(row, tid_key, sid_key, label, tid, sid):
            if row == "gba":
                gba = lambda v: 0 <= v <= 65535   # noqa: E731
                boxes = [number(tid_key, label, gba, 5, tid), number(sid_key, tr('settings.secret_id_795924', 'Secret ID'), gba, 5, sid)]
            else:
                current = lambda key: (s.own(game) if game else {"tid": s.switch_tid, "sid": s.switch_sid})[key]   # noqa: E731
                refs: dict[str, ft.TextField] = {}

                def revalidate_sibling(changed_control):
                    if changed_control is refs.get("tid"):
                        other, other_key, check = refs.get("sid"), sid_key, lambda v: switch_ids_valid(current("tid"), v)
                    elif changed_control is refs.get("sid"):
                        other, other_key, check = refs.get("tid"), tid_key, lambda v: switch_ids_valid(v, current("sid"))
                    else:
                        return
                    if other is not None and (other.value or "").isdigit() and check(int(other.value)):
                        if int(other.value) != current("sid" if other_key == sid_key else "tid"):
                            store(other_key, int(other.value))
                        t.mark_invalid(other, False)
                        try:
                            other.update()
                        except RuntimeError:
                            pass

                tid_col = number(tid_key, label, lambda v: switch_ids_valid(v, current("sid")), 6, tid, on_valid=revalidate_sibling)
                sid_col = number(sid_key, tr('settings.secret_id_795924', 'Secret ID'), lambda v: switch_ids_valid(current("tid"), v), 4, sid, on_valid=revalidate_sibling)
                refs["tid"], refs["sid"] = tid_col.controls[1], sid_col.controls[1]
                boxes = [tid_col, sid_col]
            return ft.Row([*boxes, self._find_button(game or row)], spacing=10, vertical_alignment=ft.CrossAxisAlignment.END)

        # Level 1: Who owns traded Pokemon built by pokeldn
        rows: list[ft.Control] = [
            ft.Column([
                t.text(tr('settings.trainer_trade_owner', 'Original trainer for built trades'), 11, t.MUTED),
                t.choice_field(
                    [("mine", tr('settings.trainer_owner_mine', 'Your trainer')),
                     ("receiver", tr('settings.trainer_owner_receiver', 'Receiving console'))],
                    "receiver" if s.receiver_owns else "mine",
                    self._receiver_owns,
                ),
            ], spacing=4, tight=True),
            t.text(
                tr('settings.receiver_owns_detail', "Use the receiving console's OT and IDs for built trades. Files and banked Pokemon keep their own.")
                if s.receiver_owns else
                tr('settings.trainer_owner_mine_detail', 'Built Pokemon use the OT, gender, language, and IDs below. Files and banked Pokemon keep their own.'),
                12, t.MUTED,
            ),
        ]

        if s.receiver_owns:
            lang_names = dict(LANGUAGES_ZA)
            custom_count = sum(1 for key, _ in TRAINER_GAMES if s.has_own(key))
            summary = (tr('settings.trainer_fallback_per_game', 'Per-game ({value0} custom)', value0=custom_count)
                       if s.per_game_trainer and custom_count else
                       tr('settings.trainer_fallback_summary', '{name} · {language}',
                          name=s.ot, language=lang_names.get(str(s.language), "")))
            rows.append(ft.Container(
                ft.Row([
                    t.pixel_icon("chevron-down" if self.show_fallback_trainer else "chevron-right", color=t.MUTED),
                    t.text(tr('settings.trainer_fallback', 'Fallback trainer'), 13, t.SOFT, weight=ft.FontWeight.W_500),
                    t.text(summary, 12, t.MUTED, expand=True, overflow=ft.TextOverflow.ELLIPSIS),
                ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                on_click=self._toggle_fallback_trainer,
                padding=ft.Padding(8, 6, 8, 6),
                border_radius=t.CONTROL_RADIUS,
                bgcolor=ft.Colors.with_opacity(0.04, "#FFFFFF"),
                tooltip=tr('settings.trainer_fallback_help', 'Used for raids, Mystery Gifts, exports, host identity, or when the receiving console cannot be identified.'),
            ))
            if not self.show_fallback_trainer:
                return ft.Column(rows, spacing=10)

        # Level 2: Scope (One for all games vs Per game)
        branch: list[ft.Control] = []
        if s.receiver_owns:
            branch.append(t.text(
                tr('settings.trainer_fallback_help', 'Used for raids, Mystery Gifts, exports, host identity, or when the receiving console cannot be identified.'),
                12, t.MUTED,
            ))
        branch.append(ft.Column([
            t.text(tr('settings.trainer_scope', 'Trainer profile'), 11, t.MUTED),
            t.choice_field(
                [("shared", tr('settings.trainer_scope_shared', 'One for all games')),
                 ("per_game", tr('settings.trainer_scope_per_game', 'Per game'))],
                "per_game" if s.per_game_trainer else "shared",
                self._per_game,
            ),
        ], spacing=4, tight=True))

        # Level 3: Relevant fields for the chosen scope
        games = [(key, name) for key, name in TRAINER_GAMES if key != "rse" or preview.enabled()]
        if game:
            refresh_game_status()
            branch.append(column(tr('settings.trainer_game', 'Game'), t.dropdown(games, game, on_select=self._trainer_game)))
            branch.append(game_status)

        branch.append(ft.Row([
            column(tr('settings.name_dcd1d5', 'Name'), t.field(value=shown["ot"], limit=12,
                                                              on_change=lambda e: store("ot", e.control.value[:12]))),
            column(tr('settings.gender_a04630', 'Gender'), t.dropdown(
                [("0", tr('settings.male_03f8c1', 'Male')), ("1", tr('settings.female_e8cca8', 'Female'))], str(shown["gender"]),
                on_select=lambda e: store("gender", int(e.control.value)))),
            column(tr('settings.language_a4fe65', 'Language'), t.dropdown(
                list(LANGUAGES_ZA if game == "za" else LANGUAGES), str(shown["language"]), on_select=lambda e: store("language", int(e.control.value)))),
        ], spacing=10, intrinsic_height=True, vertical_alignment=ft.CrossAxisAlignment.STRETCH))

        if is_gba and len(shown["ot"]) > (5 if shown["language"] == 1 else 7):
            branch.append(t.text(
                tr('settings.trainer_gen3_name_limit', 'FireRed and LeafGreen trim trainer names to 7 characters (5 in Japanese).'),
                11, t.AMBER,
            ))

        if game:
            branch.append(ids("gba" if is_gba else "switch", "tid", "sid", tr('settings.id_c5d6a4', 'ID'),
                              s.own(game)["tid"], s.own(game)["sid"]))
        else:
            branch.append(ids("gba", "tid", "sid", tr('settings.id_firered_and_leafgreen_d6b2c2', 'ID, FireRed and LeafGreen'), s.tid, s.sid))
            branch.append(ids("switch", "switch_tid", "switch_sid", tr('settings.id_switch_games_296c3a', 'ID, Switch games'),
                              s.switch_tid, s.switch_sid))
        branch.append(self.trainer_state)

        rows.append(ft.Container(
            ft.Column(branch, spacing=10, tight=True),
            padding=ft.Padding(12, 4, 0, 2),
            border=ft.Border(left=ft.BorderSide(2, t.BORDER)),
        ))
        return ft.Column(rows, spacing=10)

    def _receiver_owns(self, value: str) -> None:
        on = value == "receiver"
        self.save("receiver_owns", on)
        if on:
            self.show_fallback_trainer = False
        self.trainer_state.visible = False
        self.render()
        self.column.update()

    def _toggle_fallback_trainer(self, e) -> None:
        self.show_fallback_trainer = not self.show_fallback_trainer
        self.render()
        self.column.update()

    def _per_game(self, value) -> None:
        on = value == "per_game" if isinstance(value, str) else bool(value.control.value)
        self.save("per_game_trainer", on)
        self.trainer_state.visible = False
        self.render()
        self.column.update()

    def _trainer_game(self, e) -> None:
        self.trainer_game = e.control.value
        self.trainer_state.visible = False
        self.render()
        self.column.update()

    def _reset_trainer_game(self, game: str) -> None:
        self.app.settings.clear_own(game)
        self.trainer_state.visible = False
        self.render()
        self.column.update()

    def _find_button(self, row: str) -> ft.Control:
        found = self.app.settings.peek_found(row)
        tip = (tr('settings.find_mine_ready', 'Fill from {game} ({name})',
                  game=console_trainer.title(found), name=found["ot"])
               if found else
               tr('settings.find_mine_tip', 'Fill from the newest trainer read off a console.'))
        return t.button(tr('settings.find_mine', 'Find mine'), lambda e: self._find_trainer(row), "search",
                        filled=False, tooltip=tip)

    def _find_trainer(self, row: str) -> None:
        """Fills the trainer from the newest one a run read off a console (pokeldn.console_trainer)."""
        found = self.app.settings.take_found(row)
        if found is None:
            text = (tr('settings.find_mine_none_gba', 'No FireRed or LeafGreen trainer read yet. Trade with your game, or open Mystery Gift with it, then press Find mine again.')
                    if VERSION_GAME.get(row, row) in ("gba", *GEN3) else
                    tr('settings.find_mine_none_switch', 'No Switch trainer read yet. Do one trade with your game, offering a Pokemon you caught yourself, then press Find mine again.'))
            color = t.MUTED
        else:
            when = time.strftime("%d %b %Y", time.localtime(found.get("when", time.time())))
            text = tr('settings.find_mine_found', 'From your {game} on {when}: {name}.',
                      game=console_trainer.title(found), when=when, name=found["ot"])
            color = t.GREEN
        self.render()
        self.trainer_state.value, self.trainer_state.color, self.trainer_state.visible = text, color, True
        self.column.update()

    def _language(self, plugin_id: str) -> None:
        if plugin_id and plugin_id not in self.app.settings.plugins:
            self.save("plugins", [*self.app.settings.plugins, plugin_id])
        self.save("app_language", plugin_id)

    def _allow_illegal(self, value: bool) -> None:
        self.save("allow_illegal", value)
        pokemon.SERVICE.allow_illegal = value

    def _bank_illegal(self, value: bool) -> None:
        self.save("bank_illegal", value)
        pokemon.SERVICE.bank_illegal = value

    def _home_tracker(self, value: str) -> None:
        self.save("home_tracker", value)
        pokemon.SERVICE.home_tracker = value

    def _toggle_advanced(self, e) -> None:
        self.show_advanced = not self.show_advanced
        self.render()
        self.control.update()

    def _check_update(self, e) -> None:
        self.asked = True
        self.app.check_update()
        self._update_text()
        self.update_state.update()

    def _update_text(self) -> None:
        release, state = self.app.update, self.app.update_state
        self.update_state.value = {
            "checking": tr('settings.checking_2e5f79', 'Checking...'),
            "current": tr('settings.latest_version', 'You have the latest version ({value0}).', value0=__version__),
            "offline": tr('settings.github_did_not_answer_check_your_connection_c1e29b', 'GitHub did not answer. Check your connection.'),
            "available": tr('settings.version_available', 'pokeldn {value0} is available.', value0=release.version) if release else "",
        }.get(state, "")
        self.update_state.color = t.GREEN if state == "available" else t.MUTED

    def _update_shown(self) -> None:
        self._update_text()
        if self.shown:
            self.update_state.update()
            if self.asked and self.app.update:
                self.app.navigate("update")
        self.asked = False

    def _clear_sprites(self, e) -> None:
        self.sprite_state.value = tr('settings.files_removed_78e092', '{value0} files removed', value0=CACHE.clear() + ITEMS.clear() + RIBBONS.clear())
        self.sprite_state.update()

    def _storage_refresh(self, inventory=None) -> None:
        if self.storage_work:
            return
        self.storage_work = True
        self.clear_button.disabled = True
        self.storage_state.value = tr('settings.clearing_local_files_a2d4fd', 'Clearing local files...') if inventory is not None else tr('settings.checking_local_files_77c76c', 'Checking local files...')
        if self.shown:
            self.app.ui(self.control.update)
        settings = copy.deepcopy(self.app.settings)

        def work():
            try:
                result = storage.clear(inventory, settings) if inventory is not None else None
                found = storage.scan(settings)
                self.app.ui(lambda: self._storage_done(found, result))
            except OSError as error:
                self.app.ui(lambda message=str(error): self._storage_done(storage.Inventory(errors=1),
                                                                          error=message))
            finally:
                if inventory is not None:
                    self.app.storage_busy = False

        threading.Thread(target=work, daemon=True).start()

    def _storage_done(self, inventory, result=None, error="") -> None:
        self.storage_work = False
        self.storage_inventory = inventory
        count = len(inventory.files)
        self.clear_button.disabled = not count
        self.storage_state.value = (tr('settings.can_be_freed_files_57c49a', '{value0} can be freed · {value1} files', value0=storage.size_text(inventory.size), value1=count)
                                    if count else tr('settings.no_local_files_to_clear_9fe2b9', 'No local files to clear.'))
        if inventory.errors:
            self.storage_state.value += tr('settings.some_folders_could_not_be_read_a6ffe1', ' Some folders could not be read.')
        if result is not None:
            self.storage_result.value = tr('settings.freed_files_removed_abb414', 'Freed {value0} · {value1} files removed.', value0=storage.size_text(result.size), value1=result.files)
            if result.errors:
                self.storage_result.value += tr('settings.files_could_not_be_removed_try_again_0e7489', ' {value0} files could not be removed; try again.', value0=result.errors)
            if result.skipped:
                self.storage_result.value += tr('settings.files_in_use_or_changed_since_the_check_were_kept_b24a31', ' Files in use or changed since the check were kept.')
        if error:
            self.storage_result.value = tr('settings.could_not_clear_local_files_7e6283', 'Could not clear local files: {value0}', value0=error)
        self.storage_result.visible = bool(self.storage_result.value)
        if self.shown:
            self.control.update()

    def _backup_say(self, text: str, color=t.MUTED) -> None:
        self.backup_state.value, self.backup_state.color, self.backup_state.visible = text, color, bool(text)
        if self.shown:
            self.control.update()

    def _backup_busy(self, busy: bool) -> None:
        self.backup_work = busy
        self.render()

    async def _backup(self, e) -> None:
        if self.backup_work:
            return
        self._backup_busy(True)
        self._backup_say(tr('settings.backup_making', 'Making the backup...'))
        name = backup.default_name()
        received = self.app.settings.received
        try:
            with tempfile.TemporaryDirectory(prefix="pokeldn-backup-") as temporary:
                made = Path(temporary) / name
                summary = await asyncio.to_thread(backup.create, made, received)
                path = await self.app.picker.save_file(
                    dialog_title=tr('settings.backup_make', 'Back up...'), file_name=name,
                    file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=["zip"], src_bytes=made.read_bytes())
                if path:
                    path += "" if path.lower().endswith(".zip") else ".zip"
                    shutil.move(made, path)
        except OSError as error:
            failed = error
        else:
            failed = None
        finally:
            self._backup_busy(False)
        if failed:
            self._backup_say(tr('settings.backup_failed', 'The backup failed: {value0}', value0=failed), t.RED)
        elif path:
            self._backup_say(tr('settings.backup_made', 'Backed up {value0} files ({value1}) to {value2}.', value0=summary.files,
                                value1=storage.size_text(summary.size), value2=path))
        else:     # cancelled, or a browser or a phone's web view saved src_bytes itself
            self._backup_say("")

    async def _pick_restore(self, e) -> None:
        if self.backup_work:
            return
        files = await self.app.picker.pick_files(dialog_title=tr('settings.backup_restore', 'Restore...'),
                                                 allowed_extensions=["zip"], file_type=ft.FilePickerFileType.CUSTOM)
        if not files or not files[0].path:
            return
        source = files[0].path
        try:
            summary = backup.inspect(source)
        except backup.BackupError as error:
            self._backup_say(str(error), t.RED)
            return

        def go(_):
            self.app.page.pop_dialog()
            self._restore(source)

        self.app.page.show_dialog(t.dialog(
            title=t.text(tr('settings.backup_restore_title', 'Restore this backup?'), 17, weight=ft.FontWeight.W_600),
            content=ft.Column([t.text(line, 13, t.MUTED) for line in (
                tr('settings.backup_restore_what', '{value0} files ({value1}) from {value2}.', value0=summary.files,
                   value1=storage.size_text(summary.size), value2=os.path.basename(source)),
                tr('settings.backup_restore_overwrite', 'Files with the same name are replaced; your other files stay. Your settings are replaced the next time pokeldn starts.'),
                tr('settings.backup_restore_safety', 'Your files as they are now are backed up first, in the backups folder of the app data folder.'),
            )], tight=True, spacing=8, width=420),
            actions=[t.secondary_button(tr('settings.cancel', 'Cancel'), lambda _: self.app.page.pop_dialog()),
                     t.button(tr('settings.backup_restore_go', 'Restore'), go, "upload")]))

    def _restore(self, source: str) -> None:
        self._backup_busy(True)
        self._backup_say(tr('settings.backup_restoring', 'Restoring...'))
        received = self.app.settings.received

        def work():
            try:
                summary = backup.restore(source, received, safety=backup.safety_path())
                text, color = tr('settings.backup_restored', 'Restored {value0} files. Restart pokeldn to use the restored settings.',
                                 value0=summary.files), t.GREEN
            except (backup.BackupError, OSError) as error:
                text, color = tr('settings.backup_restore_failed', 'The restore stopped: {value0}', value0=error), t.RED

            def done():
                self._backup_busy(False)
                self._backup_say(text, color)
            self.app.ui(done)

        threading.Thread(target=work, daemon=True).start()

    def _clear_local(self, e) -> None:
        if self.storage_work:
            return
        if self.app.busy:
            self.storage_result.value = tr('settings.finish_the_current_run_or_board_check_before_clearing_l_0e8d2c', 'Finish the current run or board check before clearing local files.')
            self.storage_result.visible = True
            self.storage_result.update()
            return
        inventory = self.storage_inventory
        if not inventory.files:
            self._storage_refresh()
            return

        def close(e):
            self.app.page.pop_dialog()

        def clear(e):
            close(e)
            if self.app.busy or self.storage_work:
                self.storage_result.value = tr('settings.finish_the_current_run_or_board_check_before_clearing_l_0e8d2c', 'Finish the current run or board check before clearing local files.')
                self.storage_result.visible = True
                self.storage_result.update()
                return
            self.app.storage_busy = True
            self._storage_refresh(inventory)

        self.app.page.show_dialog(t.dialog(
            title=t.text(tr('settings.clear_local_files_5d39aa', 'Clear local files?'), 17, weight=ft.FontWeight.W_600),
            content=ft.Container(t.text(
                tr('settings.remove_files_and_free_about_this_deletes_saved_session__3f93fe', 'Remove {value0} files and free about {value1}. This deletes saved session records, logs, temporary offers and unused built Pokemon. Save any records needed for a bug report first. Your received Pokemon, selected offers, keys, firmware and settings are kept.', value0=len(inventory.files), value1=storage.size_text(inventory.size)), 13, t.MUTED), width=460),
            actions=[t.secondary_button(tr('settings.cancel_19766e', 'Cancel'), close), t.button(tr('settings.clear_files_a16c81', 'Clear files'), clear)],
        ))

    def _keys(self, value: str, update: bool = True) -> None:
        self.save("keys", value)
        problem = keys_problem(value)
        self.keys_state.content = ft.Row([
            t.pixel_icon("warning-diamond" if problem else "checkbox-on",
                    color=t.RED if problem else t.GREEN),
            t.text(problem or tr('settings.found_b0ee31', 'Found'), 12, t.RED if problem else t.GREEN,
                   expand=True)], spacing=6)
        if update:
            self.keys_state.update()
