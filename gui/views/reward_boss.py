"""Max Raid (Host), Sword/Shield: find a boss by the reward wanted. A guest accepts only its den's rewards
(docs/swsh_raid.md, The boss record), so an item narrows the bosses; picking one fills the boss and puts
the item in the rewards (pokeldn.app.raid_rewards)."""
import threading

import flet as ft

from gui import theme as t
from gui.localization import SERVICE
from gui.views.pokemon import NamePicker
from pokeldn.app import raid_rewards
from pokeldn.app.i18n import t as tr

FILTER_FROM = 8     # results from which the name filter shows


def stars(rank: int) -> str:
    return "★" * (rank + 1)


class RewardBossFinder:
    """A dialog: an item, the star ratings its bosses come at, and the bosses at the chosen one. `on_pick`
    gets (species, form, gigantamax, rank, count or None, event boss key or "", item)."""

    def __init__(self, app, on_pick, event=None, item: str = ""):
        self.app, self.on_pick, self.event = app, on_pick, event
        self.item, self.matches, self.rank, self.query = item, [], None, ""
        self.names: dict[int, str] = {}
        self.forms: dict[tuple[int, int], str] = {}
        self.items = NamePicker(app, "swsh", "bag", item, self._item, optional=False, only=self._allowed(),
                                hint=tr('reward_boss.choose_an_item', 'Choose an item'))
        self.ranks = ft.Container()
        self.filter = t.field(hint=tr('reward_boss.filter_by_name', 'Filter by name'), visible=False,
                              prefix_icon=ft.Container(t.pixel_icon("search", color=t.FAINT), width=40,
                                                       alignment=ft.Alignment.CENTER),
                              on_change=self._filter)
        self.list = ft.ListView(spacing=2, height=300)
        self.status = t.text("", 12, t.MUTED)
        self.dialog = t.dialog(
            title=t.text(tr('reward_boss.find_a_boss_by_reward', 'Find a boss by reward'), 17, weight=ft.FontWeight.W_600),
            content=ft.Container(ft.Column([
                t.text(tr('reward_boss.intro', 'A console accepts only the rewards of the den its boss comes from. '
                          'Pick an item to see the bosses that can give it.'), 13, t.MUTED),
                t.labeled_control(tr('reward_boss.reward', 'Reward'), self.items.control),
                self.ranks, self.filter, self.status, self.list,
            ], spacing=10, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH), width=520),
            actions=[t.secondary_button(tr('reward_boss.close', 'Close'), self.close)],
        )
        threading.Thread(target=self._load_names, daemon=True).start()

    def open(self) -> None:
        self.app.page.show_dialog(self.dialog)
        if self.item:
            self._item(self.item)

    def close(self, _=None) -> None:
        self.app.page.pop_dialog()

    def _allowed(self) -> set[int]:
        if self.event is None:
            from pokeldn.swsh import raid
            return set(raid.reward_items())
        return {m for b in self._event_bosses() for m in b}

    def _event_bosses(self):
        """-> per hostable event boss, the items its den gives at its rank."""
        from pokeldn.swsh import raid, raid_event
        out = []
        for _, stars_, _, _, boss in raid_event.hostable(self.event):
            row = raid.hosted_row(boss.species, boss.form, boss.gigantamax)
            out.append(set(raid.reward_choices(row, stars_ - 1)) if row is not None else set())
        return out

    def _load_names(self) -> None:
        """Species names, then the form names of the den bosses that have a form, off the page's thread."""
        from pokeldn.swsh import raid
        try:
            names = {int(n["id"]): n["name"] for n in SERVICE.names("swsh", "species")}
        except Exception:
            names = {}
        forms = {}
        trainer = self.app.settings.trainer("swsh")
        for species in sorted({s for s, f, _ in raid.den_bosses() if f}):
            try:
                for found in SERVICE.options("swsh", species, trainer)["forms"]:
                    forms[(species, int(found["id"]))] = found["name"]
            except Exception:
                pass
        self.names, self.forms = names, forms
        if self.matches:
            self.app.ui(self._render)

    def _name(self, species: int, form: int) -> str:
        name = self.names.get(species, f"#{species}")
        return f"{name} ({self.forms[(species, form)]})" if form and self.forms.get((species, form)) else name

    def _item(self, value: str) -> None:
        self.item = value
        self.matches = raid_rewards.bosses_giving(int(value), self.event) if str(value).isdigit() else []
        ranks = sorted({m[3] for m in self.matches}, reverse=True)
        self.rank = ranks[0] if ranks else None
        self.query = ""
        self.filter.value = ""
        self._render()

    def _choose_rank(self, key: str) -> None:
        self.rank = int(key)
        self._render()

    def _filter(self, e) -> None:
        self.query = e.control.value.strip().lower()
        self._render(ranks=False)

    def _render(self, ranks: bool = True) -> None:
        counts: dict[int, int] = {}
        for m in self.matches:
            counts[m[3]] = counts.get(m[3], 0) + 1
        if ranks:
            self.ranks.content = (t.segmented([(str(r), f"{stars(r)}  {counts[r]}", "star") for r in sorted(counts, reverse=True)],
                                              str(self.rank), self._choose_rank, wrap=True)
                                  if len(counts) > 1 else None)
        shown = [m for m in self.matches if m[3] == self.rank]
        self.filter.visible = len(shown) >= FILTER_FROM
        if self.query:
            shown = [m for m in shown if self.query in self._name(m[0], m[1]).lower()]
        if not self.item:
            self.status.value = ""
        elif not self.matches:
            self.status.value = tr('reward_boss.none', 'No boss a hosted raid can show gives this item.')
        else:
            self.status.value = tr('reward_boss.found', '{value0} bosses at {value1}. Pick one to host it with this reward.',
                                   value0=len(shown), value1=stars(self.rank))
        self.list.controls = [self._row(m) for m in shown]
        self.list.visible = bool(shown)
        try:
            self.dialog.update()
        except RuntimeError:     # closed meanwhile
            pass

    def _row(self, match) -> ft.Control:
        species, form, gigantamax, rank, count, key = match
        label = self._name(species, form)
        if key:
            label = f"{label} · {key.split(':', 1)[0].title()}"
        facts = [t.chip(tr('reward_boss.gigantamax', 'Gigantamax'))] if gigantamax else []
        facts.append(t.chip(tr('reward_boss.any_amount', 'Any amount') if count is None else f"×{count}",
                            color=t.BLUE if count is None else t.MUTED))
        return ft.Container(
            ft.Row([t.text(label, 13, expand=True), *facts], spacing=6,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding(10, 8, 10, 8), border_radius=10, ink=True,
            tooltip=(tr('reward_boss.drop_tip', 'A drop: the host may send it at any amount.') if count is None
                     else tr('reward_boss.bonus_tip', 'A bonus reward: the den fixes its amount.')),
            on_click=lambda _e, m=match: self._pick(m))

    def _pick(self, match) -> None:
        self.close()
        self.on_pick(*match, int(self.item))
