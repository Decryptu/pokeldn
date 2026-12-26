"""The Mods page of FireRed and LeafGreen: pick a mod, read what it does and how it starts, then Start sends it. Mods
people made are added from a file or a followed source, after a screen that says what a mod can do [docs/frlg_mods.md]."""
from pokeldn.app.i18n import t as tr

import os
import threading
from pathlib import Path

import flet as ft

from gui import drop, theme as t
from gui.localization import error_message, translate
from gui.views.widgets import open_folder
from pokeldn.app import mods, plugin_sources as sources
from pokeldn.app.paths import SESSION
from pokeldn.frlg.mods import kit, library, manifest

STARTS = {
    "person": tr('mods.start_mom', 'Talk to Mom in Pallet Town.'),
    "pc": tr('mods.start_pc', 'Use the PC in your room in Pallet Town.'),
    "console": tr('mods.start_console', 'Use the game console in your room in Pallet Town.'),
    "tv": tr('mods.start_tv', 'Use the TV at home in Pallet Town.'),
}
PHONE = os.environ.get("POKELDN_PLATFORM") in ("android", "ios")       # no compiler there
RISKS = (
    tr('mods.risk_game', 'It runs inside your game and can change anything there, your Pokemon and your save included.'),
    tr('mods.risk_computer', 'It cannot touch this computer: pokeldn only sends it to the console.'),
    tr('mods.risk_review', 'pokeldn checks that the file is whole, not what the mod does.'),
)


def cartridge(icon: str, color: str, scale: float = 2) -> ft.Stack:
    """A mod's icon: the label of a cartridge of its own colour, `scale` points to a pixel."""
    tint = manifest.COLORS.get(color, manifest.COLORS[manifest.DEFAULT_COLOR])
    width, height = 34 * scale, 39 * scale
    return ft.Stack([
        ft.Image(src="cartridge.svg", width=width, height=height, color=tint, color_blend_mode=ft.BlendMode.SRC_IN),
        ft.Image(src="cartridge-shade.svg", width=width, height=height),
        t.pixel_icon(icon, size=int(24 * scale), color=tint, left=5 * scale, top=7 * scale),
    ], width=width, height=height)


def duration(mod) -> str:
    return tr('mods.about_minutes', '~{value0} min', value0=library.minutes(mod))


def _warning(label: str) -> ft.Control:
    return ft.Row([t.pixel_icon("warning-diamond", size=12, color=t.AMBER), t.text(label, 12, t.SOFT, expand=True)], spacing=6)


class StylePicker:
    """The icon library and the palette every mod's look comes from."""

    def __init__(self, icon: str, color: str):
        self.icon, self.color = icon, color
        self.preview = ft.Container()
        self.colors = ft.Row(spacing=8, wrap=True, run_spacing=8)
        self.grid = ft.Row(spacing=4, wrap=True, run_spacing=4)
        self.icons = ft.Column([self.grid], scroll=ft.ScrollMode.AUTO, expand=True)
        self.search = t.search_field(tr('mods.search_icons', 'Search icons'), lambda e: self._draw(True))
        self._draw()
        self.control = ft.Column([
            ft.Row([self.preview, ft.Column([t.text(tr('mods.color', 'Color'), 12, t.MUTED), self.colors], spacing=6, expand=True)],
                   spacing=16),
            self.search,
            ft.Container(t.fade(self.icons), height=196),
        ], spacing=12, tight=True)

    def _pick(self, **chosen) -> None:
        self.icon, self.color = chosen.get("icon", self.icon), chosen.get("color", self.color)
        self._draw(True)

    def _draw(self, update: bool = False) -> None:
        self.preview.content = cartridge(self.icon, self.color, 3)
        self.colors.controls = [ft.Container(
            width=26, height=26, border_radius=8, bgcolor=value, tooltip=translate(name),
            border=ft.Border.all(2, t.TEXT if name == self.color else "transparent"),
            on_click=lambda e, n=name: self._pick(color=n)) for name, value in manifest.COLORS.items()]
        words = (self.search.value or "").casefold().split()
        tint = manifest.COLORS[self.color]
        self.grid.controls = [ft.Container(
            t.pixel_icon(name, size=24, color=tint if name == self.icon else t.MUTED), width=40, height=40, border_radius=10,
            alignment=ft.Alignment.CENTER, tooltip=name, bgcolor=ft.Colors.with_opacity(0.16, tint) if name == self.icon else None,
            on_click=lambda e, n=name: self._pick(icon=n))
            for name in manifest.ICONS if all(w in name for w in words)]
        if update:
            for control in (self.preview, self.colors, self.grid):
                control.update()


class ModsPanel:
    """The cards of the Mods tool in mod mode; `builder` is the tool's GiftBuilder."""

    def __init__(self, builder):
        self.builder, self.app = builder, builder.app
        self.downloading = ""

    @property
    def page(self) -> ft.Page:
        return self.app.page

    def redraw(self) -> None:
        self.builder.commit(rebuild=True)

    def pick(self, mod_id: str) -> None:
        """Another mod: a long list keeps its place, so only the tiles and the card below are drawn again."""
        self.builder.value["mod"] = mod_id
        every = mods.every()
        chosen = next((m for m in every if m.id == mod_id), None)
        if chosen is None:              # its file left the folder meanwhile
            return self.redraw()
        self.tiles.set([self._tile(m, m is chosen) for m in every])
        self.detail.content = self._detail(chosen, every)
        t.redraw(self.tiles.control, self.detail)
        self.builder.commit()

    def cards(self, modes: ft.Control) -> list[ft.Control]:
        every = mods.every()
        chosen = next((m for m in every if m.id == self.builder.value["mod"]), None) or every[0]
        self.builder.value["mod"] = chosen.id
        add = t.secondary_button(tr('mods.add', 'Add a mod'), lambda e: self.page.run_task(self._choose), "plus")
        make = t.secondary_button(tr('mods.make', 'Make a mod'), lambda e: self.new_project(), "code")
        self.tiles = t.Flow([self._tile(m, m is chosen) for m in every], 230, 8)
        tiles, self.detail = self.tiles.control, ft.Container(self._detail(chosen, every))
        body = [ft.Row([modes, ft.Row([add] if PHONE else [make, add], spacing=8, tight=True)], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=t.compact, run_spacing=10),
                tiles if len(every) <= 8 else ft.Container(t.fade(ft.Column([tiles], scroll=ft.ScrollMode.AUTO, expand=True)), height=424)]
        for path, why in mods.broken():
            body.append(t.badge(f"{path.name}: {translate(why)}", t.AMBER, "warning-diamond"))
        gallery = drop.target(t.card_box(ft.Column(body, spacing=14)), self._dropped)
        out = [gallery, self.detail]
        if projects := mods.projects():
            out.append(t.card(tr('mods.projects', 'Your projects'), ft.Column([self._project(p) for p in projects], spacing=8),
                              trailing=t.icon_button("folder", lambda e: open_folder(str(mods.projects_folder())),
                                                     tr('mods.open_folder', 'Open the folder'))))
        if listed := self._listed(every):
            out.append(t.card(tr('mods.from_sources', 'From your sources'), ft.Column(listed, spacing=8)))
        return out

    # The gallery

    def _tile(self, mod, selected: bool) -> ft.Control:
        m = mod.manifest
        return ft.Container(ft.Row([
            ft.Column([cartridge(m.icon, m.color, 1.5)], alignment=ft.MainAxisAlignment.CENTER),
            ft.Column([ft.Column([
                t.text(m.name, 14, weight=ft.FontWeight.W_600, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                t.text(translate(m.summary), 12, t.MUTED, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                       style=ft.TextStyle(height=1.25, font_family_fallback=t.FALLBACK_FONTS))], spacing=2),
                t.text(duration(mod), 11, t.FAINT)], spacing=2, expand=True, alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.STRETCH), padding=ft.Padding(10, 7, 10, 7), border_radius=12,
            border=ft.Border.all(1, t.BLUE if selected else t.BORDER), bgcolor=t.SELECTED if selected else None,
            on_click=lambda e: self.pick(mod.id))

    def _detail(self, mod, every) -> ft.Control:
        m, mine = mod.manifest, not mods.is_bundled(mod.id)
        meta = " · ".join(x for x in (
            tr('mods.version', 'Version {value0}', value0=m.version) if mine else "",
            tr('mods.by', 'by {value0}', value0=m.author) if m.author else "", duration(mod), m.license) if x)
        actions = []
        if mine:
            actions = [t.icon_button("brush", lambda e: self.restyle(mod), tr('mods.change_icon', 'Change its icon')),
                       t.icon_button("save", lambda e: self.page.run_task(self._export, mod), tr('mods.export', 'Export .pokemod')),
                       t.icon_button("trash", lambda e: self.remove(mod), tr('mods.remove', 'Remove'), color=t.RED)]
        if m.homepage:
            actions.insert(0, t.icon_button("external-link", lambda e: self.page.run_task(self.app.open_url, m.homepage),
                                            tr('mods.homepage', 'Visit its page')))
        head = ft.Row([cartridge(m.icon, m.color, 3),
                       ft.Column([t.text(m.name, 20, weight=ft.FontWeight.W_600), t.text(meta, 12, t.MUTED)], spacing=2, expand=True),
                       ft.Row(actions, spacing=0)], spacing=16)
        lines: list[ft.Control] = [head]
        if shots := mod.screenshots:
            lines.append(ft.Row([ft.Container(ft.Image(src=t.image_src(data), height=160, filter_quality=ft.FilterQuality.NONE),
                                              border_radius=10, clip_behavior=ft.ClipBehavior.ANTI_ALIAS) for data in shots],
                                spacing=10, scroll=ft.ScrollMode.AUTO))
        lines.append(t.text(translate(m.description or m.summary), 13, t.SOFT))
        starts = (tr('mods.starts_gift', 'It is a gift: do what its card says.') if m.kind == manifest.GIFT else
                  tr('mods.starts_itself', 'It starts by itself once sent. To turn it off or on: {value0}', value0=STARTS[m.place])
                  if m.kind == manifest.RESIDENT or mod.id in library.HOOKED else STARTS[m.place])
        lines.append(t.section(tr('mods.how_it_starts', 'How it starts'), ft.Row(
            [t.pixel_icon("home", color=t.BLUE), t.text(starts, 13, expand=True)], spacing=10)))
        if m.options:
            lines.append(self._options(mod))
        if m.controls:
            lines.append(t.section(tr('mods.controls', 'Controls'), t.Flow([ft.Row([
                ft.Container(t.text(translate(c.press), 12, weight=ft.FontWeight.W_600), padding=ft.Padding(9, 4, 9, 4), border_radius=7,
                             bgcolor=t.FIELD, border=ft.Border.all(1, t.EDGE)),
                t.text(translate(c.does), 12, t.SOFT, expand=True)], spacing=10) for c in m.controls], 250, 8).control))
        notes = []
        if len(m.cartridges) < 12:
            notes.append(t.badge(tr('mods.only_on', 'Only for {value0}.', value0=m.cartridges_text), t.AMBER, "warning-diamond"))
        if clash := library.clashes(mod, every):
            names = tr("presentation.list_separator", ", ").join(c.manifest.name for c in clash)
            notes.append(_warning(tr('mods.clash', 'Takes the same room as {value0}: only the last one sent works.', value0=names)))
        if clash := library.memory_clashes(mod, every):
            names = tr("presentation.list_separator", ", ").join(c.manifest.name for c in clash)
            notes.append(_warning(tr('mods.memory_clash', 'Uses the same memory as {value0}: close the game between the two.', value0=names)))
        if mine:
            notes.append(ft.Row([t.badge(tr('mods.backup_first', 'Back up your save before you send a mod you do not know.'),
                                         t.AMBER, "warning-diamond"),
                                 t.link_button(tr('mods.backup', 'Back up'), lambda e: self.open_save())], wrap=True, spacing=8))
        notes.append(t.text(tr('mods.until_closed', 'Stays until the game is closed. Your saved game does not hold it.'), 12, t.FAINT))
        lines.append(ft.Column(notes, spacing=6))
        return t.card_box(ft.Column(lines, spacing=16))

    def _options(self, mod) -> ft.Control:
        """What the player sets before sending: switches, lists and numbers, under the names their mod groups them by."""
        held = self.builder.value.setdefault("mod_options", {})
        chosen = mods.chosen_options(mod, held.get(mod.id))
        groups: dict[str, list[ft.Control]] = {}

        def put(key, value):
            chosen[key] = value
            held[mod.id] = dict(chosen)
            self.builder.commit()
            back.visible = changed()
            back.update()

        def reset(e):
            held.pop(mod.id, None)
            self.pick(mod.id)

        def changed() -> bool:
            return any(chosen[o.key] != o.default for o in mod.manifest.options)

        back = t.link_button(tr('mods.options_reset', 'Reset'), reset)
        back.visible = changed()
        for o in mod.manifest.options:
            if o.kind == "switch":
                control = t.switch(bool(chosen[o.key]), lambda e, k=o.key: put(k, int(e.control.value)))
            elif o.kind == "choice":
                control = t.dropdown([(str(n), translate(v)) for n, v in enumerate(o.values)], str(chosen[o.key]),
                                     lambda e, k=o.key: put(k, int(e.control.value)), width=150)
            else:
                control = self._number(o, chosen[o.key], put)
            words = [t.text(translate(o.label), 13)]
            if o.help:
                words.append(t.text(translate(o.help), 12, t.MUTED))
            groups.setdefault(o.group, []).append(ft.Row([ft.Column(words, spacing=2, tight=True, expand=True), control], spacing=12))
        blocks = []
        for name, rows in groups.items():
            flow = t.Flow(rows, 320, 12).control
            blocks.append(ft.Column([t.text(translate(name), 12, t.MUTED, weight=ft.FontWeight.W_600), flow], spacing=8) if name else flow)
        return t.section(tr('mods.options', 'Options'), ft.Column(blocks, spacing=16), trailing=back)

    def _number(self, option, value: int, put) -> ft.Control:
        def typed(e):
            text = (e.control.value or "").strip()
            good = text.isdigit() and option.low <= int(text) <= option.high
            e.control.error = None if good else tr('mods.option_range', '{value0} to {value1}', value0=option.low, value1=option.high)
            e.control.update()
            if good:
                put(option.key, int(text))
        box = t.field(value=str(value), digits=True, limit=len(str(option.high)), on_change=typed, width=100)
        if option.high < 100:
            return box

        def roll(e):
            import random
            box.value, box.error = str(random.randint(option.low, option.high)), None
            box.update()
            put(option.key, int(box.value))
        return ft.Row([box, t.icon_button("shuffle", roll, tr('mods.option_roll', 'Another number'))], spacing=2, tight=True)

    def open_save(self) -> None:
        games = self.builder.games
        games.select(games.game, next(x for x in games.game.tools if x.key == "frlg-save"))

    # Files

    def _dropped(self, paths: list[str]) -> None:
        path = next((p for p in paths if drop.suffix(p) == mods.EXTENSION), "")
        if path:
            self.open_file(path)
        else:
            self.error(tr('mods.not_a_mod', 'Not a mod'), tr('mods.drop_a_pokemod', 'Drop a file ending in .pokemod.'))

    async def _choose(self) -> None:
        files = await self.app.picker.pick_files(dialog_title=tr('mods.choose', 'Choose a mod'), allowed_extensions=[mods.EXTENSION],
                                                 file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            self.open_file(files[0].path)

    def error(self, title: str, message: str) -> None:
        self.page.show_dialog(t.dialog(
            title=ft.Row([t.pixel_icon("warning-diamond", size=24, color=t.RED), t.text(title, 18, expand=True)], spacing=10),
            content=ft.Container(ft.Column([t.text(message, 13, t.MUTED, selectable=True)], scroll=ft.ScrollMode.AUTO, tight=True), width=460),
            actions=[t.button(tr('mods.ok', 'OK'), lambda e: self.page.pop_dialog())]))

    def open_file(self, path: str, source: str = "") -> None:
        """Reads a mod and says what it is; it is kept only once the player accepts."""
        from pokeldn.frlg.mods import package
        try:
            mod = package.read(path)
            if mods.is_bundled(mod.id):
                raise manifest.ModError(f"This mod's id, {mod.id}, is the one of a mod that comes with pokeldn.")
        except manifest.ModError as error:
            self.error(tr('mods.cannot_add', '{value0} cannot be added', value0=os.path.basename(path)), translate(str(error)))
            return
        self.consent(mod, source)

    def consent(self, mod, source: str) -> None:
        from gui.views.plugins import checkbox
        m, held = mod.manifest, mods.get(mod.id)
        action = mods.compare(mod, held)
        labels = {"install": tr('mods.add_button', 'Add'), "update": tr('mods.update_button', 'Update'),
                  "reinstall": tr('mods.replace_button', 'Replace'), "downgrade": tr('mods.older_button', 'Use the older one')}
        go = t.button(labels[action], None, "check", disabled=True)

        def accepted(value):
            go.disabled = not value
            go.update()

        def confirm(e):
            self.page.pop_dialog()
            try:
                self.pick(mods.add(mod).id)
            except (OSError, manifest.ModError) as error:
                self.error(tr('mods.not_kept', 'The mod was not added'), error_message(error))
        go.on_click = confirm
        meta = " · ".join(x for x in (tr('mods.version', 'Version {value0}', value0=m.version),
                                      tr('mods.by', 'by {value0}', value0=m.author) if m.author else tr('mods.by_unnamed', 'by an unnamed author'),
                                      duration(mod)) if x)
        lines = [ft.Row([cartridge(m.icon, m.color),
                         ft.Column([t.text(m.name, 20, weight=ft.FontWeight.W_600), t.text(meta, 12, t.MUTED)], spacing=2, expand=True)],
                        spacing=14),
                 t.text(translate(m.description or m.summary), 13, t.SOFT)]
        if held is not None:
            lines.append(t.badge(tr('mods.replaces', 'Takes the place of version {value0}.', value0=held.manifest.version), t.BLUE, "repeat"))
            if held.manifest.author != m.author:
                lines.append(t.badge(tr('mods.other_author', 'The version you have is by {value0}.',
                                        value0=held.manifest.author or tr('mods.unnamed', 'an unnamed author')), t.AMBER, "warning-diamond"))
        if mod.reaches_save:
            lines.append(t.badge(tr('mods.reaches_save', 'Its code seems to write to the save memory itself. It could destroy your save.'),
                                 t.RED, "warning-diamond"))
        if source:
            lines.append(t.badge(tr('mods.listed_by', 'Listed by {value0}; the file matches its listing.', value0=source), t.FAINT, "globe"))
        lines += [ft.Container(ft.Row([
            t.pixel_icon("warning-diamond", size=24, color=t.AMBER),
            ft.Column([t.text(tr('mods.know', 'What to know'), 14, weight=ft.FontWeight.W_600),
                       *[ft.Row([t.text("·", 13, t.AMBER), t.text(r, 12, t.SOFT, expand=True)], spacing=8,
                                vertical_alignment=ft.CrossAxisAlignment.START) for r in RISKS]], spacing=6, expand=True)],
            spacing=12, vertical_alignment=ft.CrossAxisAlignment.START), padding=16, border_radius=14,
            bgcolor=ft.Colors.with_opacity(0.08, t.AMBER), border=ft.Border.all(1, ft.Colors.with_opacity(0.3, t.AMBER))),
            checkbox(tr('mods.trust', 'I trust the author of this mod.'), False, accepted)]
        self.page.show_dialog(t.dialog(
            modal=True, content=ft.Container(ft.Column(lines, spacing=14, tight=True), width=480), scrollable=True,
            actions=[t.secondary_button(tr('mods.cancel', 'Cancel'), lambda e: self.page.pop_dialog()), go]))

    async def _export(self, mod) -> None:
        name = f"{mod.id}-{mod.manifest.version}.{mods.EXTENSION}"
        path = await self.app.picker.save_file(dialog_title=tr('mods.export', 'Export .pokemod'), file_name=name,
                                               file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=[mods.EXTENSION])
        if not path:
            return
        try:
            mods.export(mod.id, path if path.lower().endswith(f".{mods.EXTENSION}") else f"{path}.{mods.EXTENSION}")
        except (OSError, manifest.ModError) as error:
            self.error(tr('mods.not_exported', 'The mod was not exported'), error_message(error))

    def remove(self, mod) -> None:
        def done(e):
            self.page.pop_dialog()
            try:
                mods.remove(mod.id)
            except (OSError, manifest.ModError) as error:
                self.error(tr('mods.not_removed', 'The mod was not removed'), error_message(error))
            self.redraw()
        self.page.show_dialog(t.dialog(
            title=t.text(tr('mods.remove_title', 'Remove {value0}?', value0=mod.manifest.name), 18),
            content=t.text(tr('mods.remove_body', 'Its file leaves your Mods folder. A console that is running it keeps it until the game is closed.'),
                           13, t.SOFT, width=380),
            actions=[t.button(tr('mods.cancel', 'Cancel'), lambda e: self.page.pop_dialog(), filled=False),
                     t.button(tr('mods.remove', 'Remove'), done, "trash", color=t.RED)]))

    def restyle(self, mod) -> None:
        style = StylePicker(mod.manifest.icon, mod.manifest.color)

        def done(e):
            self.page.pop_dialog()
            try:
                mods.restyle(mod.id, style.icon, style.color)
            except (OSError, manifest.ModError) as error:
                self.error(tr('mods.not_changed', 'The icon was not changed'), error_message(error))
            self.redraw()
        self.page.show_dialog(t.dialog(
            title=t.text(tr('mods.icon_of', 'Icon of {value0}', value0=mod.manifest.name), 18),
            content=ft.Container(style.control, width=420),
            actions=[t.button(tr('mods.cancel', 'Cancel'), lambda e: self.page.pop_dialog(), filled=False),
                     t.button(tr('mods.save', 'Save'), done, "check")]))

    # Projects

    def new_project(self) -> None:
        style = StylePicker(manifest.DEFAULT_ICON, manifest.DEFAULT_COLOR)
        name = t.field(hint=tr('mods.name_hint', '20 letters at most'), expand=True)
        author = t.field(value="", expand=True)
        problem = t.text("", 12, t.RED)

        def done(e):
            try:
                project = mods.new_project(" ".join((name.value or "").split()), (author.value or "").strip(), style.icon, style.color)
            except (OSError, manifest.ModError) as error:
                problem.value = error_message(error)
                problem.update()
                return
            self.page.pop_dialog()
            self.redraw()
            open_folder(str(project.folder))
        lines = [t.text(tr('mods.make_body', 'You get a folder with a small mod that already works, in C. Change it, press Build, and it joins your mods. '
                           'An AI assistant connected to pokeldn can write it with you.'), 13, t.SOFT),
                 ft.Row([t.labeled_control(tr('mods.name', 'Name'), name, expand=True),
                         t.labeled_control(tr('mods.author', 'Author'), author, expand=True)], spacing=10), style.control]
        if missing := kit.ready():
            lines.append(t.badge(translate(missing), t.AMBER, "warning-diamond"))
        lines.append(problem)
        self.page.show_dialog(t.dialog(
            title=t.text(tr('mods.make', 'Make a mod'), 18),
            content=ft.Container(ft.Column(lines, spacing=14, tight=True), width=460), scrollable=True,
            actions=[t.button(tr('mods.guide', 'How it works'), lambda e: (self.page.pop_dialog(), self.app.navigate("docs", doc="frlg_mods.md")),
                              filled=False),
                     t.button(tr('mods.cancel', 'Cancel'), lambda e: self.page.pop_dialog(), filled=False),
                     t.button(tr('mods.create', 'Create'), done, "check")]))

    def _project(self, project) -> ft.Control:
        m = project.manifest
        lines = [t.text(project.name, 14, weight=ft.FontWeight.W_600),
                 t.text(translate(project.error) if project.error else tr('mods.version', 'Version {value0}', value0=m.version), 12,
                        t.AMBER if project.error else t.FAINT)]
        return t.text_row(cartridge(m.icon if m else manifest.DEFAULT_ICON, m.color if m else "silver", 1), lines, [
            t.icon_button("folder", lambda e: open_folder(str(project.folder)), tr('mods.open_folder', 'Open the folder')),
            t.secondary_button(tr('mods.build', 'Build'), lambda e: self.build(project), "tools")])

    def build(self, project) -> None:
        def work():
            try:
                mod, error = mods.build_project(project.folder), ""
            except (OSError, manifest.ModError) as failure:
                mod, error = None, str(failure)
            self.app.ui(lambda: self.pick(mod.id) if mod else self.error(
                tr('mods.did_not_build', '{value0} did not build', value0=project.name), error))
        threading.Thread(target=work, daemon=True).start()

    # Sources

    def _listed(self, every) -> list[ft.Control]:
        """The followed sources' mods the player does not have, or has older."""
        read = {s.url: s for s in getattr(self.app, "plugin_sources", [])}
        held, rows = {m.id: m for m in every}, []
        for url in sources.followed():
            source = read.get(url) or sources.cached(url)
            for entry in source.mods:
                have = held.get(entry.id)
                if have is not None and not _newer(entry.version, have.manifest.version):
                    continue
                meta = " · ".join(x for x in (tr('mods.version', 'Version {value0}', value0=entry.version),
                                              tr('mods.by', 'by {value0}', value0=entry.author) if entry.author else "",
                                              sources.label(source)) if x)
                label = (tr('mods.downloading', 'Downloading') if self.downloading == entry.id else
                         tr('mods.update_button', 'Update') if have else tr('mods.get', 'Get'))
                rows.append(t.text_row(cartridge(entry.icon, entry.color, 1),
                                       [t.text(entry.name, 14, weight=ft.FontWeight.W_600), t.text(entry.description, 12, t.MUTED),
                                        t.text(meta, 11, t.FAINT)],
                                       [t.secondary_button(label, lambda e, x=entry, s=source: self._get(x, s), "download",
                                                           disabled=bool(self.downloading))]))
        return rows

    def _get(self, entry, source) -> None:
        self.downloading = entry.id
        self.redraw()

        def work():
            try:
                path, error = sources.download_mod(entry, Path(SESSION) / "mod-download"), ""
            except OSError as failure:
                path, error = None, str(failure)
            self.app.ui(lambda: done(path, error))

        def done(path, error):
            self.downloading = ""
            self.redraw()
            if path is None:
                self.error(tr('mods.did_not_download', '{value0} did not download', value0=entry.name), translate(error))
            else:
                self.open_file(str(path), sources.label(source))
        threading.Thread(target=work, daemon=True).start()


def _newer(listed: str, held: str) -> bool:
    from pokeldn.app import plugin_store
    return plugin_store._version(listed) > plugin_store._version(held)
