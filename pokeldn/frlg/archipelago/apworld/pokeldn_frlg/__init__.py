"""Custom Archipelago World for Pokemon FireRed/LeafGreen (pokeldn).

Self-contained .apworld using the exact same location/item IDs as pokeldn's
FRLG resident mod and RFU/LDN bridge (BASE_ID = 0x46520000).
"""

from BaseClasses import Item, ItemClassification, Location, Region, Tutorial
from Options import Choice, DefaultOnToggle, OptionGroup, PerGameCommonOptions, Range, Toggle
from worlds.AutoWorld import WebWorld, World

GAME_NAME = "Pokemon FRLG (pokeldn)"
BASE_ID = 0x46520000

LOCATIONS = (
    # Badges (bits 0..7)
    (0, "Pewter Gym - Boulder Badge", "Pewter City"),
    (1, "Cerulean Gym - Cascade Badge", "Cerulean City"),
    (2, "Vermilion Gym - Thunder Badge", "Vermilion City"),
    (3, "Celadon Gym - Rainbow Badge", "Celadon City"),
    (4, "Fuchsia Gym - Soul Badge", "Fuchsia City"),
    (5, "Saffron Gym - Marsh Badge", "Saffron City"),
    (6, "Cinnabar Gym - Volcano Badge", "Cinnabar Island"),
    (7, "Viridian Gym - Earth Badge", "Viridian City"),
    # Story milestones (bits 8..15)
    (8, "Oak's Lab - First Pokemon", "Pallet Town"),
    (9, "Oak's Lab - Pokedex", "Pallet Town"),
    (10, "Running Shoes Gift", "Pewter City"),
    (11, "Indigo Plateau - Hall of Fame", "Indigo Plateau"),
    (12, "Mt. Moon - Fossil", "Pewter City"),
    (13, "Sea Cottage - Helped Bill", "Cerulean City"),
    (14, "Pokemon Tower - Rescued Mr. Fuji", "Celadon City"),
    (15, "Silph Co. - President Master Ball", "Saffron City"),
    # Pokedex milestones (bits 16..20)
    (16, "Pokedex - 10 Species Caught", "Pallet Town"),
    (17, "Pokedex - 20 Species Caught", "Cerulean City"),
    (18, "Pokedex - 30 Species Caught", "Celadon City"),
    (19, "Pokedex - 40 Species Caught", "Fuchsia City"),
    (20, "Pokedex - 50 Species Caught", "Cinnabar Island"),
    # Static Boss / Legendary Checks (bits 21..26)
    (21, "Route 12 - Woke Snorlax", "Vermilion City"),
    (22, "Route 16 - Snorlax Cleared", "Celadon City"),
    (23, "Seafoam Islands - Articuno", "Cinnabar Island"),
    (24, "Power Plant - Zapdos", "Cerulean City"),
    (25, "Mt. Ember - Moltres", "Cinnabar Island"),
    (26, "Cerulean Cave - Mewtwo", "Indigo Plateau"),
    # HM NPC Checks (bits 27..31)
    (27, "S.S. Anne - Captain's HM01", "Vermilion City"),
    (28, "Route 16 - HM02 House", "Celadon City"),
    (29, "Safari Zone - Secret House HM03", "Fuchsia City"),
    (30, "Fuchsia City - Warden's HM04", "Fuchsia City"),
    (31, "Route 2 - Oak's Aide HM05", "Pewter City"),
    # Overworld Item Checks (bits 32..63)
    *((32 + i, f"Kanto Item Check #{i + 1}",
       ("Pallet Town", "Pewter City", "Cerulean City", "Vermilion City",
        "Celadon City", "Fuchsia City", "Saffron City", "Cinnabar Island")[i // 4])
      for i in range(32)),
    # Key NPC Gift Checks (bits 64..73)
    (64, "Cerulean City - Bicycle", "Cerulean City"),
    (65, "Vermilion Fan Club - Bike Voucher", "Vermilion City"),
    (66, "Celadon Mansion - Tea", "Celadon City"),
    (67, "Celadon Mansion - Gift Eevee", "Celadon City"),
    (68, "Saffron Dojo - Hitmon Gift", "Saffron City"),
    (69, "Silph Co. - Gift Lapras", "Saffron City"),
    (70, "Pewter Museum - Old Amber", "Pewter City"),
    (71, "Route 11 - Oak's Aide Itemfinder", "Vermilion City"),
    (72, "Route 15 - Oak's Aide Exp. Share", "Fuchsia City"),
    (73, "Route 12 - Fishing Guru Super Rod", "Fuchsia City"),
    # Gym Leader TM Checks (bits 74..81)
    (74, "Pewter Gym - Brock's TM", "Pewter City"),
    (75, "Cerulean Gym - Misty's TM", "Cerulean City"),
    (76, "Vermilion Gym - Surge's TM", "Vermilion City"),
    (77, "Celadon Gym - Erika's TM", "Celadon City"),
    (78, "Fuchsia Gym - Koga's TM", "Fuchsia City"),
    (79, "Saffron Gym - Sabrina's TM", "Saffron City"),
    (80, "Cinnabar Gym - Blaine's TM", "Cinnabar Island"),
    (81, "Viridian Gym - Giovanni's TM", "Viridian City"),
    # Extra Kanto NPCs & Static Encounters (bits 82..95)
    (82, "Route 1 - Mart Clerk Sample", "Pallet Town"),
    (83, "Sea Cottage - Bill's S.S. Ticket", "Cerulean City"),
    (84, "Lavender Town - Mr. Fuji's Poke Flute", "Celadon City"),
    (85, "Vermilion City - Old Rod", "Vermilion City"),
    (86, "Celadon Diner - Coin Case", "Celadon City"),
    (87, "Fuchsia City - Good Rod", "Fuchsia City"),
    (88, "Saffron City - Mr. Psychic TM29", "Saffron City"),
    (89, "Vermilion PokeCenter - Vs. Seeker", "Vermilion City"),
    (90, "Cerulean City - Fame Checker", "Cerulean City"),
    (91, "Cerulean City - Burglar Rocket TM28", "Cerulean City"),
    (92, "Power Plant - Electrode 1", "Cerulean City"),
    (93, "Power Plant - Electrode 2", "Cerulean City"),
    (94, "One Island - Kindle Road HM06", "Sevii Islands"),
    (95, "Three Island - Rescued Lostelle", "Sevii Islands"),
    # Hidden Item Checks (bits 96..111)
    *((96 + i, f"Kanto Hidden Check #{i + 1}",
       ("Pewter City", "Cerulean City", "Vermilion City", "Celadon City",
        "Fuchsia City", "Saffron City", "Cinnabar Island", "Indigo Plateau")[i // 2])
      for i in range(16)),
    # High Pokedex Milestones (bits 112..114)
    (112, "Pokedex - 60 Species Caught", "Cinnabar Island"),
    (113, "Pokedex - 80 Species Caught", "Viridian City"),
    (114, "Pokedex - 100 Species Caught", "Indigo Plateau"),
    # Sevii / Postgame Checks (bits 115..119)
    (115, "Mt. Ember - Ruby", "Sevii Islands"),
    (116, "Dotted Hole - Sapphire", "Sevii Islands"),
    (117, "Five Island - Rocket Warehouse", "Sevii Islands"),
    (118, "Navel Rock - Lugia", "Sevii Islands"),
    (119, "Navel Rock - Ho-Oh", "Sevii Islands"),
)

# (code, name, classification) -> ap_id = BASE_ID + 0x1000 + code
ITEMS = (
    (1, "Boulder Badge", ItemClassification.progression),
    (2, "Cascade Badge", ItemClassification.progression),
    (3, "Thunder Badge", ItemClassification.progression),
    (4, "Rainbow Badge", ItemClassification.progression),
    (5, "Soul Badge", ItemClassification.progression),
    (6, "Marsh Badge", ItemClassification.progression),
    (7, "Volcano Badge", ItemClassification.progression),
    (8, "Earth Badge", ItemClassification.progression),
    (10, "HM01 Cut", ItemClassification.progression),
    (11, "HM02 Fly", ItemClassification.progression),
    (12, "HM03 Surf", ItemClassification.progression),
    (13, "HM04 Strength", ItemClassification.progression),
    (14, "HM05 Flash", ItemClassification.progression),
    (15, "Bicycle", ItemClassification.progression),
    (16, "S.S. Ticket", ItemClassification.progression),
    (17, "Silph Scope", ItemClassification.progression),
    (18, "Poke Flute", ItemClassification.progression),
    (19, "Card Key", ItemClassification.progression),
    (20, "Lift Key", ItemClassification.progression),
    (21, "Secret Key", ItemClassification.progression),
    (22, "Gold Teeth", ItemClassification.progression),
    (23, "Tea", ItemClassification.progression),
    (24, "Itemfinder", ItemClassification.useful),
    (25, "Super Rod", ItemClassification.useful),
    (26, "Running Shoes", ItemClassification.useful),
    (27, "National Dex", ItemClassification.useful),
    (28, "Mystic Ticket", ItemClassification.useful),
    (29, "Aurora Ticket", ItemClassification.useful),
    (30, "Master Ball", ItemClassification.useful),
    (31, "Rare Candy x3", ItemClassification.useful),
    (32, "Exp. Share", ItemClassification.useful),
    (33, "Leftovers", ItemClassification.useful),
    (34, "Amulet Coin", ItemClassification.useful),
    (35, "TM13 Ice Beam", ItemClassification.useful),
    (36, "TM24 Thunderbolt", ItemClassification.useful),
    (37, "TM26 Earthquake", ItemClassification.useful),
    (38, "TM29 Psychic", ItemClassification.useful),
    (39, "TM35 Flamethrower", ItemClassification.useful),
    (40, "TM30 Shadow Ball", ItemClassification.useful),
    (41, "Moon Stone", ItemClassification.useful),
    (42, "Fire Stone", ItemClassification.useful),
    (43, "Water Stone", ItemClassification.useful),
    (44, "Thunder Stone", ItemClassification.useful),
    (45, "Leaf Stone", ItemClassification.useful),
    (46, "Lucky Egg", ItemClassification.useful),
    (47, "Choice Band", ItemClassification.useful),
    (48, "TM06 Toxic", ItemClassification.useful),
    (49, "TM36 Sludge Bomb", ItemClassification.useful),
    (50, "Gift Eevee (Lv.25)", ItemClassification.useful),
    (51, "Gift Lapras (Lv.25)", ItemClassification.useful),
    (52, "Gift Dratini (Lv.20)", ItemClassification.useful),
    (53, "Gift Snorlax (Lv.30)", ItemClassification.useful),
    (60, "Ultra Ball x5", ItemClassification.filler),
    (61, "Great Ball x5", ItemClassification.filler),
    (62, "Hyper Potion x3", ItemClassification.filler),
    (63, "Full Restore x2", ItemClassification.filler),
    (64, "Max Revive x2", ItemClassification.filler),
    (65, "Max Repel x5", ItemClassification.filler),
    (66, "Nugget", ItemClassification.filler),
    (67, "PP Max", ItemClassification.filler),
    (68, "Poke Dollars $5000", ItemClassification.filler),
    (69, "Poke Dollars $10000", ItemClassification.filler),
    (70, "Full Party Heal", ItemClassification.filler),
    (80, "Poison Trap", ItemClassification.trap),
    (81, "Paralyze Trap", ItemClassification.trap),
    (82, "Team Rocket Tax", ItemClassification.trap),
    (83, "Burn Trap", ItemClassification.trap),
    (84, "Sleep Trap", ItemClassification.trap),
    (85, "Freeze Trap", ItemClassification.trap),
)

FILLER_NAMES = [name for _, name, cls in ITEMS if cls == ItemClassification.filler]
TRAP_NAMES = [name for _, name, cls in ITEMS if cls == ItemClassification.trap]

ALL_BADGES = (
    "Boulder Badge", "Cascade Badge", "Thunder Badge", "Rainbow Badge",
    "Soul Badge", "Marsh Badge", "Volcano Badge", "Earth Badge",
)


class GoalOption(Choice):
    """Objective required to complete your game."""
    display_name = "Goal"
    option_champion = 0
    option_eight_badges = 1
    option_pokedex_50 = 2
    option_mewtwo = 3
    default = 0


class EnableTraps(Toggle):
    """Include Poison, Paralyze, Burn, Sleep, and Team Rocket Tax traps in the item pool."""
    display_name = "Enable Traps"


class TrapChance(Range):
    """Percentage of filler items replaced by traps when Enable Traps is on."""
    display_name = "Trap Chance"
    range_start = 0
    range_end = 50
    default = 15


class DeathLinkOption(Toggle):
    """When you white out, everyone dies; when someone else dies, your party faints."""
    display_name = "DeathLink"


class IncludePokedexChecks(DefaultOnToggle):
    """Include Pokedex species-caught milestone checks (10..50 species)."""
    display_name = "Include Pokedex Checks"


class IncludeHiddenItems(DefaultOnToggle):
    """Include hidden item checks across Kanto."""
    display_name = "Include Hidden Item Checks"


class IncludeLegendaries(DefaultOnToggle):
    """Include static Snorlax and legendary Pokemon checks."""
    display_name = "Include Legendary & Boss Checks"


class FreeHMs(DefaultOnToggle):
    """Allow using field HMs without teaching them once you have the HM and badge."""
    display_name = "Free Field HMs"


class ExpMultiplier(Choice):
    """EXP multiplier hint passed to the mod."""
    display_name = "EXP Multiplier"
    option_x1 = 0
    option_x1_5 = 1
    option_x2 = 2
    option_x3 = 3
    default = 0


class PokeldnFRLGOptions(PerGameCommonOptions):
    goal: GoalOption
    enable_traps: EnableTraps
    trap_chance: TrapChance
    death_link: DeathLinkOption
    include_pokedex_checks: IncludePokedexChecks
    include_hidden_items: IncludeHiddenItems
    include_legendaries: IncludeLegendaries
    free_hms: FreeHMs
    exp_multiplier: ExpMultiplier


class PokeldnFRLGWeb(WebWorld):
    theme = "ocean"
    tutorials = [
        Tutorial(
            "Setup Guide",
            "Play Pokemon FireRed/LeafGreen on Switch with pokeldn's Archipelago mod and ESP32 bridge.",
            "English",
            "setup_en.md",
            "setup/en",
            ["pokeldn"],
        )
    ]
    option_groups = [
        OptionGroup("Gameplay", [GoalOption, DeathLinkOption, EnableTraps, TrapChance]),
        OptionGroup("Locations", [IncludePokedexChecks, IncludeHiddenItems, IncludeLegendaries]),
        OptionGroup("Quality of Life", [FreeHMs, ExpMultiplier]),
    ]


class PokeldnFRLGItem(Item):
    game = GAME_NAME


class PokeldnFRLGLocation(Location):
    game = GAME_NAME


class PokeldnFRLGWorld(World):
    """Pokemon FireRed and LeafGreen on Nintendo Switch bridged live via pokeldn."""

    game = GAME_NAME
    web = PokeldnFRLGWeb()
    options_dataclass = PokeldnFRLGOptions
    options: PokeldnFRLGOptions

    item_name_to_id = {name: BASE_ID + 0x1000 + code for code, name, _ in ITEMS}
    location_name_to_id = {name: BASE_ID + bit for bit, name, _ in LOCATIONS}
    _item_class = {name: cls for _, name, cls in ITEMS}

    def _active_locations(self):
        out = []
        goal = int(self.options.goal)
        for bit, name, reg in LOCATIONS:
            if ((16 <= bit <= 20) or (112 <= bit <= 114)) and not self.options.include_pokedex_checks and not (goal == GoalOption.option_pokedex_50 and bit == 20):
                continue
            if ((21 <= bit <= 26) or bit in (92, 93, 118, 119)) and not self.options.include_legendaries and not (goal == GoalOption.option_mewtwo and bit == 26):
                continue
            if 96 <= bit <= 111 and not self.options.include_hidden_items:
                continue
            out.append((bit, name, reg))
        return out

    def create_item(self, name: str) -> PokeldnFRLGItem:
        return PokeldnFRLGItem(name, self._item_class[name], self.item_name_to_id[name], self.player)

    def get_filler_item_name(self) -> str:
        if self.options.enable_traps and self.random.randint(1, 100) <= int(self.options.trap_chance):
            return self.random.choice(TRAP_NAMES)
        return self.random.choice(FILLER_NAMES)

    def create_regions(self) -> None:
        region_names = (
            "Menu", "Pallet Town", "Pewter City", "Cerulean City", "Vermilion City",
            "Celadon City", "Fuchsia City", "Saffron City", "Cinnabar Island",
            "Viridian City", "Indigo Plateau", "Sevii Islands",
        )
        regions = {name: Region(name, self.player, self.multiworld) for name in region_names}

        for bit, loc_name, reg_name in self._active_locations():
            regions[reg_name].locations.append(
                PokeldnFRLGLocation(self.player, loc_name, BASE_ID + bit, regions[reg_name])
            )

        p = self.player
        can_cut = lambda s: s.has("HM01 Cut", p) and s.has("Cascade Badge", p)
        can_surf = lambda s: s.has("HM03 Surf", p) and s.has("Soul Badge", p)
        can_strength = lambda s: s.has("HM04 Strength", p) and s.has("Rainbow Badge", p)

        regions["Menu"].connect(regions["Pallet Town"])
        regions["Pallet Town"].connect(regions["Pewter City"])
        regions["Pewter City"].connect(regions["Cerulean City"])
        regions["Cerulean City"].connect(regions["Vermilion City"])
        regions["Vermilion City"].connect(
            regions["Celadon City"],
            rule=lambda s: can_cut(s) or s.has("HM05 Flash", p),
        )
        regions["Celadon City"].connect(
            regions["Fuchsia City"],
            rule=lambda s: s.has("Poke Flute", p) and (s.has("Bicycle", p) or can_cut(s)),
        )
        regions["Celadon City"].connect(
            regions["Saffron City"],
            rule=lambda s: s.has("Tea", p),
        )
        regions["Fuchsia City"].connect(
            regions["Cinnabar Island"],
            rule=can_surf,
        )
        regions["Cinnabar Island"].connect(
            regions["Viridian City"],
            rule=lambda s: s.has("Volcano Badge", p),
        )
        regions["Viridian City"].connect(
            regions["Indigo Plateau"],
            rule=lambda s: s.has_all(ALL_BADGES, p) and can_surf(s) and can_strength(s),
        )
        regions["Cinnabar Island"].connect(
            regions["Sevii Islands"],
            rule=lambda s: s.has("Volcano Badge", p) and can_surf(s),
        )

        self.multiworld.regions.extend(regions.values())

    def create_items(self) -> None:
        total_locs = len(self._active_locations())
        pool = []
        # Always include all progression items first
        for _, name, cls in ITEMS:
            if cls == ItemClassification.progression:
                pool.append(self.create_item(name))
        # Add useful items while room remains
        for _, name, cls in ITEMS:
            if cls == ItemClassification.useful and len(pool) < total_locs:
                pool.append(self.create_item(name))
        # Pad remainder with filler / traps
        while len(pool) < total_locs:
            pool.append(self.create_item(self.get_filler_item_name()))
        self.multiworld.itempool.extend(pool[:total_locs])

    def set_rules(self) -> None:
        p = self.player
        can_cut = lambda s: s.has("HM01 Cut", p) and s.has("Cascade Badge", p)
        can_surf = lambda s: s.has("HM03 Surf", p) and s.has("Soul Badge", p)
        can_strength = lambda s: s.has("HM04 Strength", p) and s.has("Rainbow Badge", p)

        loc_rules = {
            "Vermilion Gym - Thunder Badge": can_cut,
            "S.S. Anne - Captain's HM01": lambda s: s.has("S.S. Ticket", p),
            "Pokemon Tower - Rescued Mr. Fuji": lambda s: s.has("Silph Scope", p),
            "Silph Co. - President Master Ball": lambda s: s.has("Card Key", p),
            "Silph Co. - Gift Lapras": lambda s: s.has("Card Key", p),
            "Cinnabar Gym - Volcano Badge": lambda s: s.has("Secret Key", p),
            "Fuchsia City - Warden's HM04": lambda s: s.has("Gold Teeth", p),
            "Route 12 - Woke Snorlax": lambda s: s.has("Poke Flute", p),
            "Route 16 - Snorlax Cleared": lambda s: s.has("Poke Flute", p),
            "Route 16 - HM02 House": can_cut,
            "Power Plant - Zapdos": can_surf,
            "Seafoam Islands - Articuno": lambda s: can_surf(s) and can_strength(s),
            "Cerulean Cave - Mewtwo": lambda s: s.has_all(ALL_BADGES, p) and can_surf(s) and can_strength(s),
        }
        active_names = {name for _, name, _ in self._active_locations()}
        for loc_name, rule in loc_rules.items():
            if loc_name in active_names:
                self.multiworld.get_location(loc_name, p).access_rule = rule

        goal = int(self.options.goal)
        if goal == GoalOption.option_eight_badges:
            self.multiworld.completion_condition[p] = lambda s: s.has_all(ALL_BADGES, p)
        elif goal == GoalOption.option_pokedex_50:
            self.multiworld.completion_condition[p] = lambda s: s.can_reach_location(
                "Pokedex - 50 Species Caught", p
            )
        elif goal == GoalOption.option_mewtwo:
            self.multiworld.completion_condition[p] = lambda s: s.can_reach_location(
                "Cerulean Cave - Mewtwo", p
            )
        else:
            self.multiworld.completion_condition[p] = lambda s: s.can_reach_location(
                "Indigo Plateau - Hall of Fame", p
            )

    def fill_slot_data(self) -> dict:
        return {
            "goal": int(self.options.goal),
            "death_link": bool(self.options.death_link),
            "enable_traps": bool(self.options.enable_traps),
            "free_hms": bool(self.options.free_hms),
            "exp_multiplier": int(self.options.exp_multiplier),
        }
