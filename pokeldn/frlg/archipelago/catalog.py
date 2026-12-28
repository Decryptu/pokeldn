"""Canonical location and item catalog shared by the pokeldn FRLG mod, bridge, and APWorld.

Each location has a compact `bit` index (0..255) stored in the mod's 32-byte SaveBlock2
bitmask and synced over RFU. Its Archipelago ID is `BASE_ID + bit`.
Each item has a wire representation `(wire_kind, wire_id, wire_param)` carried in a
14-byte RFU command slot.
"""

from dataclasses import dataclass

from pokeldn.frlg.archipelago import BASE_ID

# Wire item kinds delivered to the FRLG resident mod
KIND_BAG_ITEM = 1       # wire_id = GBA item ID, wire_param = quantity
KIND_BADGE = 2          # wire_id = 0..7 (Boulder..Earth), sets FLAG_BADGE01_GET + id
KIND_MONEY = 3          # wire_id = amount // 100 (e.g. 50 -> $5000)
KIND_POKEMON = 4        # wire_id = species ID, wire_param = level
KIND_TRAP = 5           # wire_id = trap kind (1=poison, 2=paralyze, 3=money_tax, 4=burn, 5=sleep, 6=freeze)
KIND_KEY_FLAG = 6       # wire_id = GBA item ID (optional, 0=none), wire_param = flag ID to set
KIND_HEAL = 7           # Full party HP + status restore

TRAP_POISON = 1
TRAP_PARALYZE = 2
TRAP_TAX = 3
TRAP_BURN = 4
TRAP_SLEEP = 5
TRAP_FREEZE = 6

# Key FRLG event flags (verified from pokefirered/include/constants/flags.h; identical across all 12 cartridges)
FLAG_BADGE01_GET = 0x820
FLAG_BADGE02_GET = 0x821
FLAG_BADGE03_GET = 0x822
FLAG_BADGE04_GET = 0x823
FLAG_BADGE05_GET = 0x824
FLAG_BADGE06_GET = 0x825
FLAG_BADGE07_GET = 0x826
FLAG_BADGE08_GET = 0x827
FLAG_SYS_POKEMON_GET = 0x828
FLAG_SYS_POKEDEX_GET = 0x829
FLAG_SYS_GAME_CLEAR = 0x82C
FLAG_SYS_B_DASH = 0x82F
FLAG_SYS_NATIONAL_DEX = 0x840
FLAG_ENABLE_SHIP_NAVEL_ROCK = 0x84A
FLAG_ENABLE_SHIP_BIRTH_ISLAND = 0x84B
FLAG_GOT_FOSSIL_FROM_MT_MOON = 0x232
FLAG_HELPED_BILL_IN_SEA_COTTAGE = 0x233
FLAG_GOT_SS_TICKET = 0x234
FLAG_GOT_HM01 = 0x237
FLAG_GOT_HM02 = 0x238
FLAG_GOT_HM03 = 0x239
FLAG_GOT_HM04 = 0x23A
FLAG_GOT_HM05 = 0x23B
FLAG_RESCUED_MR_FUJI = 0x23C
FLAG_GOT_POKE_FLUTE = 0x23D
FLAG_GOT_OLD_ROD = 0x240
FLAG_GOT_BIKE_VOUCHER = 0x241
FLAG_GOT_COIN_CASE = 0x243
FLAG_GOT_GOOD_ROD = 0x244
FLAG_GOT_LAPRAS_FROM_SILPH = 0x246
FLAG_GOT_MASTER_BALL_FROM_SILPH = 0x250
FLAG_GOT_ITEMFINDER = 0x252
FLAG_WOKE_UP_ROUTE_12_SNORLAX = 0x253
FLAG_GOT_SUPER_ROD = 0x255
FLAG_GOT_EXP_SHARE_FROM_OAKS_AIDE = 0x256
FLAG_GOT_OLD_AMBER = 0x25E
FLAG_GOT_EEVEE = 0x263
FLAG_GOT_BICYCLE = 0x271
FLAG_GOT_HITMON_FROM_DOJO = 0x278
FLAG_GOT_TEA = 0x2A6
FLAG_HIDE_ROUTE_16_SNORLAX = 0x080
FLAG_FOUGHT_MEWTWO = 0x2BC
FLAG_FOUGHT_MOLTRES = 0x2BD
FLAG_FOUGHT_ARTICUNO = 0x2BE
FLAG_FOUGHT_ZAPDOS = 0x2BF

# GBA item IDs (include/constants/items.h)
ITEM_MASTER_BALL = 1
ITEM_ULTRA_BALL = 2
ITEM_GREAT_BALL = 3
ITEM_POKE_BALL = 4
ITEM_POTION = 13
ITEM_FULL_RESTORE = 19
ITEM_MAX_POTION = 20
ITEM_HYPER_POTION = 21
ITEM_SUPER_POTION = 22
ITEM_FULL_HEAL = 23
ITEM_REVIVE = 24
ITEM_MAX_REVIVE = 25
ITEM_ETHER = 34
ITEM_MAX_ELIXIR = 37
ITEM_RARE_CANDY = 68
ITEM_PP_UP = 69
ITEM_PP_MAX = 71
ITEM_SUPER_REPEL = 83
ITEM_MAX_REPEL = 84
ITEM_ESCAPE_ROPE = 85
ITEM_REPEL = 86
ITEM_SUN_STONE = 93
ITEM_MOON_STONE = 94
ITEM_FIRE_STONE = 95
ITEM_THUNDER_STONE = 96
ITEM_WATER_STONE = 97
ITEM_LEAF_STONE = 98
ITEM_NUGGET = 110
ITEM_EXP_SHARE = 182
ITEM_CHOICE_BAND = 186
ITEM_AMULET_COIN = 189
ITEM_LUCKY_EGG = 197
ITEM_LEFTOVERS = 200
ITEM_TM01_FOCUS_PUNCH = 289
ITEM_TM06_TOXIC = 294
ITEM_TM13_ICE_BEAM = 301
ITEM_TM14_BLIZZARD = 302
ITEM_TM24_THUNDERBOLT = 312
ITEM_TM26_EARTHQUAKE = 314
ITEM_TM29_PSYCHIC = 317
ITEM_TM30_SHADOW_BALL = 318
ITEM_TM35_FLAMETHROWER = 323
ITEM_TM36_SLUDGE_BOMB = 324
ITEM_HM01_CUT = 339
ITEM_HM02_FLY = 340
ITEM_HM03_SURF = 341
ITEM_HM04_STRENGTH = 342
ITEM_HM05_FLASH = 343
ITEM_HM06_ROCK_SMASH = 344
ITEM_HM07_WATERFALL = 345
ITEM_OAKS_PARCEL = 349
ITEM_POKE_FLUTE = 350
ITEM_SECRET_KEY = 351
ITEM_BIKE_VOUCHER = 352
ITEM_GOLD_TEETH = 353
ITEM_OLD_AMBER = 354
ITEM_CARD_KEY = 355
ITEM_LIFT_KEY = 356
ITEM_HELIX_FOSSIL = 357
ITEM_DOME_FOSSIL = 358
ITEM_SILPH_SCOPE = 359
ITEM_BICYCLE = 360
ITEM_TOWN_MAP = 361
ITEM_VS_SEEKER = 362
ITEM_FAME_CHECKER = 363
ITEM_TM_CASE = 364
ITEM_BERRY_POUCH = 365
ITEM_TEACHY_TV = 366
ITEM_TRI_PASS = 367
ITEM_RAINBOW_PASS = 368
ITEM_TEA = 369
ITEM_MYSTIC_TICKET = 370
ITEM_AURORA_TICKET = 371
ITEM_OLD_ROD = 262
ITEM_GOOD_ROD = 263
ITEM_SUPER_ROD = 264
ITEM_COIN_CASE = 260
ITEM_ITEMFINDER = 261
ITEM_SS_TICKET = 265


@dataclass(frozen=True)
class LocationDef:
    bit: int            # 0..255 bit index in mod's 32-byte checked bitmask
    name: str
    region: str
    kind: str           # "badge", "flag", "dex", "item_check", "hidden_check", "goal"
    param: int = 0      # flag ID, dex count, or check slot index

    @property
    def ap_id(self):
        return BASE_ID + self.bit


@dataclass(frozen=True)
class ItemDef:
    code: int           # 1..255 item code -> ap_id = BASE_ID + 0x1000 + code
    name: str
    classification: str # "progression", "useful", "filler", "trap"
    wire_kind: int
    wire_id: int
    wire_param: int = 1

    @property
    def ap_id(self):
        return BASE_ID + 0x1000 + self.code


# Locations tracked directly by the FRLG resident mod:
# - Bits 0..7:   8 Gym Badges (polled from FLAG_BADGE01_GET..08)
# - Bits 8..15:  Major story/key milestones (polled from SaveBlock1 flags)
# - Bits 16..20: Pokédex caught milestones (10, 20, 30, 40, 50 species)
# - Bits 21..25: Extra legendary / boss milestones
# - Bits 32..95: Overworld item ball & gift pickups (sequentially assigned as the player finds items!)
# - Bits 96..127: Hidden item pickups (sequentially assigned as the player finds hidden items!)
LOCATIONS = (
    # Gym Badges (bits 0..7)
    LocationDef(0, "Pewter Gym - Boulder Badge", "Pewter City", "badge", FLAG_BADGE01_GET),
    LocationDef(1, "Cerulean Gym - Cascade Badge", "Cerulean City", "badge", FLAG_BADGE02_GET),
    LocationDef(2, "Vermilion Gym - Thunder Badge", "Vermilion City", "badge", FLAG_BADGE03_GET),
    LocationDef(3, "Celadon Gym - Rainbow Badge", "Celadon City", "badge", FLAG_BADGE04_GET),
    LocationDef(4, "Fuchsia Gym - Soul Badge", "Fuchsia City", "badge", FLAG_BADGE05_GET),
    LocationDef(5, "Saffron Gym - Marsh Badge", "Saffron City", "badge", FLAG_BADGE06_GET),
    LocationDef(6, "Cinnabar Gym - Volcano Badge", "Cinnabar Island", "badge", FLAG_BADGE07_GET),
    LocationDef(7, "Viridian Gym - Earth Badge", "Viridian City", "badge", FLAG_BADGE08_GET),
    # Story milestones (bits 8..15)
    LocationDef(8, "Oak's Lab - First Pokemon", "Pallet Town", "flag", FLAG_SYS_POKEMON_GET),
    LocationDef(9, "Oak's Lab - Pokedex", "Pallet Town", "flag", FLAG_SYS_POKEDEX_GET),
    LocationDef(10, "Running Shoes Gift", "Pewter City", "flag", FLAG_SYS_B_DASH),
    LocationDef(11, "Indigo Plateau - Hall of Fame", "Indigo Plateau", "goal", FLAG_SYS_GAME_CLEAR),
    LocationDef(12, "Mt. Moon - Fossil", "Pewter City", "flag", FLAG_GOT_FOSSIL_FROM_MT_MOON),
    LocationDef(13, "Sea Cottage - Helped Bill", "Cerulean City", "flag", FLAG_HELPED_BILL_IN_SEA_COTTAGE),
    LocationDef(14, "Pokemon Tower - Rescued Mr. Fuji", "Celadon City", "flag", FLAG_RESCUED_MR_FUJI),
    LocationDef(15, "Silph Co. - President Master Ball", "Saffron City", "flag", FLAG_GOT_MASTER_BALL_FROM_SILPH),
    # Pokédex caught milestones (bits 16..20)
    LocationDef(16, "Pokedex - 10 Species Caught", "Pallet Town", "dex", 10),
    LocationDef(17, "Pokedex - 20 Species Caught", "Cerulean City", "dex", 20),
    LocationDef(18, "Pokedex - 30 Species Caught", "Celadon City", "dex", 30),
    LocationDef(19, "Pokedex - 40 Species Caught", "Fuchsia City", "dex", 40),
    LocationDef(20, "Pokedex - 50 Species Caught", "Cinnabar Island", "dex", 50),
    # Static Boss / Legendary Checks (bits 21..26)
    LocationDef(21, "Route 12 - Woke Snorlax", "Vermilion City", "flag", FLAG_WOKE_UP_ROUTE_12_SNORLAX),
    LocationDef(22, "Route 16 - Snorlax Cleared", "Celadon City", "flag", FLAG_HIDE_ROUTE_16_SNORLAX),
    LocationDef(23, "Seafoam Islands - Articuno", "Cinnabar Island", "flag", FLAG_FOUGHT_ARTICUNO),
    LocationDef(24, "Power Plant - Zapdos", "Cerulean City", "flag", FLAG_FOUGHT_ZAPDOS),
    LocationDef(25, "Mt. Ember - Moltres", "Cinnabar Island", "flag", FLAG_FOUGHT_MOLTRES),
    LocationDef(26, "Cerulean Cave - Mewtwo", "Indigo Plateau", "flag", FLAG_FOUGHT_MEWTWO),
    # HM NPC Checks (bits 27..31)
    LocationDef(27, "S.S. Anne - Captain's HM01", "Vermilion City", "flag", FLAG_GOT_HM01),
    LocationDef(28, "Route 16 - HM02 House", "Celadon City", "flag", FLAG_GOT_HM02),
    LocationDef(29, "Safari Zone - Secret House HM03", "Fuchsia City", "flag", FLAG_GOT_HM03),
    LocationDef(30, "Fuchsia City - Warden's HM04", "Fuchsia City", "flag", FLAG_GOT_HM04),
    LocationDef(31, "Route 2 - Oak's Aide HM05", "Pewter City", "flag", FLAG_GOT_HM05),
    # Overworld Item Checks (bits 32..63 = 32 checks, distributed across Kanto progression)
    *(LocationDef(32 + i, f"Kanto Item Check #{i + 1}",
                  ("Pallet Town", "Pewter City", "Cerulean City", "Vermilion City",
                   "Celadon City", "Fuchsia City", "Saffron City", "Cinnabar Island")[i // 4],
                  "item_check", i)
      for i in range(32)),
    # Key NPC Gift Checks (bits 64..73)
    LocationDef(64, "Cerulean City - Bicycle", "Cerulean City", "flag", FLAG_GOT_BICYCLE),
    LocationDef(65, "Vermilion Fan Club - Bike Voucher", "Vermilion City", "flag", FLAG_GOT_BIKE_VOUCHER),
    LocationDef(66, "Celadon Mansion - Tea", "Celadon City", "flag", FLAG_GOT_TEA),
    LocationDef(67, "Celadon Mansion - Gift Eevee", "Celadon City", "flag", FLAG_GOT_EEVEE),
    LocationDef(68, "Saffron Dojo - Hitmon Gift", "Saffron City", "flag", FLAG_GOT_HITMON_FROM_DOJO),
    LocationDef(69, "Silph Co. - Gift Lapras", "Saffron City", "flag", FLAG_GOT_LAPRAS_FROM_SILPH),
    LocationDef(70, "Pewter Museum - Old Amber", "Pewter City", "flag", FLAG_GOT_OLD_AMBER),
    LocationDef(71, "Route 11 - Oak's Aide Itemfinder", "Vermilion City", "flag", FLAG_GOT_ITEMFINDER),
    LocationDef(72, "Route 15 - Oak's Aide Exp. Share", "Fuchsia City", "flag", FLAG_GOT_EXP_SHARE_FROM_OAKS_AIDE),
    LocationDef(73, "Route 12 - Fishing Guru Super Rod", "Fuchsia City", "flag", FLAG_GOT_SUPER_ROD),
    # Gym Leader TM Checks (bits 74..81)
    LocationDef(74, "Pewter Gym - Brock's TM", "Pewter City", "flag", 0x254),
    LocationDef(75, "Cerulean Gym - Misty's TM", "Cerulean City", "flag", 0x297),
    LocationDef(76, "Vermilion Gym - Surge's TM", "Vermilion City", "flag", 0x231),
    LocationDef(77, "Celadon Gym - Erika's TM", "Celadon City", "flag", 0x293),
    LocationDef(78, "Fuchsia Gym - Koga's TM", "Fuchsia City", "flag", 0x259),
    LocationDef(79, "Saffron Gym - Sabrina's TM", "Saffron City", "flag", 0x29A),
    LocationDef(80, "Cinnabar Gym - Blaine's TM", "Cinnabar Island", "flag", 0x24E),
    LocationDef(81, "Viridian Gym - Giovanni's TM", "Viridian City", "flag", 0x298),
    # Extra Kanto NPCs & Static Encounters (bits 82..95)
    LocationDef(82, "Route 1 - Mart Clerk Sample", "Pallet Town", "flag", 0x230),
    LocationDef(83, "Sea Cottage - Bill's S.S. Ticket", "Cerulean City", "flag", FLAG_GOT_SS_TICKET),
    LocationDef(84, "Lavender Town - Mr. Fuji's Poke Flute", "Celadon City", "flag", FLAG_GOT_POKE_FLUTE),
    LocationDef(85, "Vermilion City - Old Rod", "Vermilion City", "flag", FLAG_GOT_OLD_ROD),
    LocationDef(86, "Celadon Diner - Coin Case", "Celadon City", "flag", FLAG_GOT_COIN_CASE),
    LocationDef(87, "Fuchsia City - Good Rod", "Fuchsia City", "flag", FLAG_GOT_GOOD_ROD),
    LocationDef(88, "Saffron City - Mr. Psychic TM29", "Saffron City", "flag", 0x245),
    LocationDef(89, "Vermilion PokeCenter - Vs. Seeker", "Vermilion City", "flag", 0x292),
    LocationDef(90, "Cerulean City - Fame Checker", "Cerulean City", "flag", 0x29B),
    LocationDef(91, "Cerulean City - Burglar Rocket TM28", "Cerulean City", "flag", 0x23F),
    LocationDef(92, "Power Plant - Electrode 1", "Cerulean City", "flag", 0x2D0),
    LocationDef(93, "Power Plant - Electrode 2", "Cerulean City", "flag", 0x2D1),
    LocationDef(94, "One Island - Kindle Road HM06", "Sevii Islands", "flag", 0x2EF),
    LocationDef(95, "Three Island - Rescued Lostelle", "Sevii Islands", "flag", 0x2A3),
    # Hidden Item Checks (bits 96..111 = 16 checks)
    *(LocationDef(96 + i, f"Kanto Hidden Check #{i + 1}",
                  ("Pewter City", "Cerulean City", "Vermilion City", "Celadon City",
                   "Fuchsia City", "Saffron City", "Cinnabar Island", "Indigo Plateau")[i // 2],
                  "hidden_check", i)
      for i in range(16)),
    # High Pokedex Milestones (bits 112..114)
    LocationDef(112, "Pokedex - 60 Species Caught", "Cinnabar Island", "dex", 60),
    LocationDef(113, "Pokedex - 80 Species Caught", "Viridian City", "dex", 80),
    LocationDef(114, "Pokedex - 100 Species Caught", "Indigo Plateau", "dex", 100),
    # Sevii / Postgame Checks (bits 115..119)
    LocationDef(115, "Mt. Ember - Ruby", "Sevii Islands", "flag", 0x2DD),
    LocationDef(116, "Dotted Hole - Sapphire", "Sevii Islands", "flag", 0x2DC),
    LocationDef(117, "Five Island - Rocket Warehouse", "Sevii Islands", "flag", 0x2D5),
    LocationDef(118, "Navel Rock - Lugia", "Sevii Islands", "flag", 0x2F2),
    LocationDef(119, "Navel Rock - Ho-Oh", "Sevii Islands", "flag", 0x2F3),
)

ITEMS = (
    # Progression: Badges
    ItemDef(1, "Boulder Badge", "progression", KIND_BADGE, 0),
    ItemDef(2, "Cascade Badge", "progression", KIND_BADGE, 1),
    ItemDef(3, "Thunder Badge", "progression", KIND_BADGE, 2),
    ItemDef(4, "Rainbow Badge", "progression", KIND_BADGE, 3),
    ItemDef(5, "Soul Badge", "progression", KIND_BADGE, 4),
    ItemDef(6, "Marsh Badge", "progression", KIND_BADGE, 5),
    ItemDef(7, "Volcano Badge", "progression", KIND_BADGE, 6),
    ItemDef(8, "Earth Badge", "progression", KIND_BADGE, 7),
    # Progression: HMs & Key Items
    ItemDef(10, "HM01 Cut", "progression", KIND_BAG_ITEM, ITEM_HM01_CUT, 1),
    ItemDef(11, "HM02 Fly", "progression", KIND_BAG_ITEM, ITEM_HM02_FLY, 1),
    ItemDef(12, "HM03 Surf", "progression", KIND_BAG_ITEM, ITEM_HM03_SURF, 1),
    ItemDef(13, "HM04 Strength", "progression", KIND_BAG_ITEM, ITEM_HM04_STRENGTH, 1),
    ItemDef(14, "HM05 Flash", "progression", KIND_BAG_ITEM, ITEM_HM05_FLASH, 1),
    ItemDef(15, "Bicycle", "progression", KIND_BAG_ITEM, ITEM_BICYCLE, 1),
    ItemDef(16, "S.S. Ticket", "progression", KIND_BAG_ITEM, ITEM_SS_TICKET, 1),
    ItemDef(17, "Silph Scope", "progression", KIND_BAG_ITEM, ITEM_SILPH_SCOPE, 1),
    ItemDef(18, "Poke Flute", "progression", KIND_BAG_ITEM, ITEM_POKE_FLUTE, 1),
    ItemDef(19, "Card Key", "progression", KIND_BAG_ITEM, ITEM_CARD_KEY, 1),
    ItemDef(20, "Lift Key", "progression", KIND_BAG_ITEM, ITEM_LIFT_KEY, 1),
    ItemDef(21, "Secret Key", "progression", KIND_BAG_ITEM, ITEM_SECRET_KEY, 1),
    ItemDef(22, "Gold Teeth", "progression", KIND_BAG_ITEM, ITEM_GOLD_TEETH, 1),
    ItemDef(23, "Tea", "progression", KIND_BAG_ITEM, ITEM_TEA, 1),
    ItemDef(24, "Itemfinder", "useful", KIND_BAG_ITEM, ITEM_ITEMFINDER, 1),
    ItemDef(25, "Super Rod", "useful", KIND_BAG_ITEM, ITEM_SUPER_ROD, 1),
    ItemDef(26, "Running Shoes", "useful", KIND_KEY_FLAG, 0, FLAG_SYS_B_DASH),
    ItemDef(27, "National Dex", "useful", KIND_KEY_FLAG, 0, FLAG_SYS_NATIONAL_DEX),
    ItemDef(28, "Mystic Ticket", "useful", KIND_KEY_FLAG, ITEM_MYSTIC_TICKET, FLAG_ENABLE_SHIP_NAVEL_ROCK),
    ItemDef(29, "Aurora Ticket", "useful", KIND_KEY_FLAG, ITEM_AURORA_TICKET, FLAG_ENABLE_SHIP_BIRTH_ISLAND),
    # Useful items & TMs
    ItemDef(30, "Master Ball", "useful", KIND_BAG_ITEM, ITEM_MASTER_BALL, 1),
    ItemDef(31, "Rare Candy x3", "useful", KIND_BAG_ITEM, ITEM_RARE_CANDY, 3),
    ItemDef(32, "Exp. Share", "useful", KIND_BAG_ITEM, ITEM_EXP_SHARE, 1),
    ItemDef(33, "Leftovers", "useful", KIND_BAG_ITEM, ITEM_LEFTOVERS, 1),
    ItemDef(34, "Amulet Coin", "useful", KIND_BAG_ITEM, ITEM_AMULET_COIN, 1),
    ItemDef(35, "TM13 Ice Beam", "useful", KIND_BAG_ITEM, ITEM_TM13_ICE_BEAM, 1),
    ItemDef(36, "TM24 Thunderbolt", "useful", KIND_BAG_ITEM, ITEM_TM24_THUNDERBOLT, 1),
    ItemDef(37, "TM26 Earthquake", "useful", KIND_BAG_ITEM, ITEM_TM26_EARTHQUAKE, 1),
    ItemDef(38, "TM29 Psychic", "useful", KIND_BAG_ITEM, ITEM_TM29_PSYCHIC, 1),
    ItemDef(39, "TM35 Flamethrower", "useful", KIND_BAG_ITEM, ITEM_TM35_FLAMETHROWER, 1),
    ItemDef(40, "TM30 Shadow Ball", "useful", KIND_BAG_ITEM, ITEM_TM30_SHADOW_BALL, 1),
    ItemDef(41, "Moon Stone", "useful", KIND_BAG_ITEM, ITEM_MOON_STONE, 1),
    ItemDef(42, "Fire Stone", "useful", KIND_BAG_ITEM, ITEM_FIRE_STONE, 1),
    ItemDef(43, "Water Stone", "useful", KIND_BAG_ITEM, ITEM_WATER_STONE, 1),
    ItemDef(44, "Thunder Stone", "useful", KIND_BAG_ITEM, ITEM_THUNDER_STONE, 1),
    ItemDef(45, "Leaf Stone", "useful", KIND_BAG_ITEM, ITEM_LEAF_STONE, 1),
    ItemDef(46, "Lucky Egg", "useful", KIND_BAG_ITEM, ITEM_LUCKY_EGG, 1),
    ItemDef(47, "Choice Band", "useful", KIND_BAG_ITEM, ITEM_CHOICE_BAND, 1),
    ItemDef(48, "TM06 Toxic", "useful", KIND_BAG_ITEM, ITEM_TM06_TOXIC, 1),
    ItemDef(49, "TM36 Sludge Bomb", "useful", KIND_BAG_ITEM, ITEM_TM36_SLUDGE_BOMB, 1),
    # Gift Pokemon
    ItemDef(50, "Gift Eevee (Lv.25)", "useful", KIND_POKEMON, 133, 25),
    ItemDef(51, "Gift Lapras (Lv.25)", "useful", KIND_POKEMON, 131, 25),
    ItemDef(52, "Gift Dratini (Lv.20)", "useful", KIND_POKEMON, 147, 20),
    ItemDef(53, "Gift Snorlax (Lv.30)", "useful", KIND_POKEMON, 143, 30),
    # Filler
    ItemDef(60, "Ultra Ball x5", "filler", KIND_BAG_ITEM, ITEM_ULTRA_BALL, 5),
    ItemDef(61, "Great Ball x5", "filler", KIND_BAG_ITEM, ITEM_GREAT_BALL, 5),
    ItemDef(62, "Hyper Potion x3", "filler", KIND_BAG_ITEM, ITEM_HYPER_POTION, 3),
    ItemDef(63, "Full Restore x2", "filler", KIND_BAG_ITEM, ITEM_FULL_RESTORE, 2),
    ItemDef(64, "Max Revive x2", "filler", KIND_BAG_ITEM, ITEM_MAX_REVIVE, 2),
    ItemDef(65, "Max Repel x5", "filler", KIND_BAG_ITEM, ITEM_MAX_REPEL, 5),
    ItemDef(66, "Nugget", "filler", KIND_BAG_ITEM, ITEM_NUGGET, 1),
    ItemDef(67, "PP Max", "filler", KIND_BAG_ITEM, ITEM_PP_MAX, 1),
    ItemDef(68, "Poke Dollars $5000", "filler", KIND_MONEY, 50, 0),
    ItemDef(69, "Poke Dollars $10000", "filler", KIND_MONEY, 100, 0),
    ItemDef(70, "Full Party Heal", "filler", KIND_HEAL, 0, 0),
    # Traps
    ItemDef(80, "Poison Trap", "trap", KIND_TRAP, TRAP_POISON, 0),
    ItemDef(81, "Paralyze Trap", "trap", KIND_TRAP, TRAP_PARALYZE, 0),
    ItemDef(82, "Team Rocket Tax", "trap", KIND_TRAP, TRAP_TAX, 0),
    ItemDef(83, "Burn Trap", "trap", KIND_TRAP, TRAP_BURN, 0),
    ItemDef(84, "Sleep Trap", "trap", KIND_TRAP, TRAP_SLEEP, 0),
    ItemDef(85, "Freeze Trap", "trap", KIND_TRAP, TRAP_FREEZE, 0),
)

LOCATIONS_BY_BIT = {loc.bit: loc for loc in LOCATIONS}
LOCATIONS_BY_ID = {loc.ap_id: loc for loc in LOCATIONS}
LOCATIONS_BY_NAME = {loc.name: loc for loc in LOCATIONS}
ITEMS_BY_CODE = {item.code: item for item in ITEMS}
ITEMS_BY_ID = {item.ap_id: item for item in ITEMS}
ITEMS_BY_NAME = {item.name: item for item in ITEMS}
