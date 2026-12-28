"""Game form indices -> PokeAPI sprite filenames; unmapped forms have no image.
PKHeX.Core/PKM/Util/Conversion/FormConverter.cs defines the indices; docs/gui.md, Pokemon sprites.
"""

ALCREMIE_CREAMS = ("vanilla-cream", "ruby-cream", "matcha-cream", "mint-cream", "lemon-cream", "salted-cream",
                   "ruby-swirl", "caramel-swirl", "rainbow-swirl")
ALCREMIE_SWEETS = ("strawberry", "berry", "love", "star", "clover", "flower", "ribbon")   # its form argument

FLOWER_COLORS = ("red", "yellow", "orange", "blue", "white")
VIVILLON_PATTERNS = ("icy-snow", "polar", "tundra", "continental", "garden", "elegant", "meadow", "modern",
                     "marine", "archipelago", "high-plains", "sandstorm", "river", "monsoon", "savanna",
                     "sun", "ocean", "jungle", "fancy", "poke-ball")
FURFROU_TRIMS = ("heart", "star", "diamond", "debutante", "matron", "dandy", "la-reine", "kabuki", "pharaoh")

# PokeAPI's ids for the Gigantamax shapes, by (species, form).
GIGANTAMAX_SPRITES = {
    (3, 0): 10195,       # Venusaur
    (6, 0): 10196,       # Charizard
    (9, 0): 10197,       # Blastoise
    (12, 0): 10198,      # Butterfree
    (25, 0): 10199,      # Pikachu
    (52, 0): 10200,      # Meowth
    (68, 0): 10201,      # Machamp
    (94, 0): 10202,      # Gengar
    (99, 0): 10203,      # Kingler
    (131, 0): 10204,     # Lapras
    (133, 0): 10205,     # Eevee
    (143, 0): 10206,     # Snorlax
    (569, 0): 10207,     # Garbodor
    (809, 0): 10208,     # Melmetal
    (812, 0): 10209,     # Rillaboom
    (815, 0): 10210,     # Cinderace
    (818, 0): 10211,     # Inteleon
    (823, 0): 10212,     # Corviknight
    (826, 0): 10213,     # Orbeetle
    (834, 0): 10214,     # Drednaw
    (839, 0): 10215,     # Coalossal
    (841, 0): 10216,     # Flapple
    (842, 0): 10217,     # Appletun
    (844, 0): 10218,     # Sandaconda
    (849, 0): 10219,     # Toxtricity Amped
    (851, 0): 10220,     # Centiskorch
    (858, 0): 10221,     # Hatterene
    (861, 0): 10222,     # Grimmsnarl
    (869, 0): 10223,     # Alcremie
    (879, 0): 10224,     # Copperajah
    (884, 0): 10225,     # Duraludon
    (892, 0): 10226,     # Urshifu Single Strike
    (892, 1): 10227,     # Urshifu Rapid Strike
    (849, 1): 10228,     # Toxtricity Low Key
}


FORM_SPRITES = {
    # Cosmetic forms use filenames, battle forms use pokemon.csv's alternate IDs.
    **{(201, n): f"201-{name}" for n, name in enumerate(
        (*"bcdefghijklmnopqrstuvwxyz", "exclamation", "question"), start=1)},
    (351, 1): 10013, (351, 2): 10014, (351, 3): 10015,
    (386, 1): 10001, (386, 2): 10002, (386, 3): 10003,
    (412, 1): "412-sandy", (412, 2): "412-trash", (413, 1): 10004, (413, 2): 10005,
    (483, 1): 10245, (484, 1): 10246, (492, 1): 10006,
    # Pikachu's game index 8 is the Let's Go starter, not the Partner Cap (7) or World Cap (9).
    (25, 1): 10094, (25, 2): 10095, (25, 3): 10096, (25, 4): 10097,
    (25, 5): 10098, (25, 6): 10099, (25, 7): 10148, (25, 8): 10158, (25, 9): 10160,
    (133, 1): 10159,
    # Alolan forms.
    (19, 1): 10091, (20, 1): 10092, (26, 1): 10100, (27, 1): 10101,
    (28, 1): 10102, (37, 1): 10103, (38, 1): 10104, (50, 1): 10105,
    (51, 1): 10106, (52, 1): 10107, (53, 1): 10108, (74, 1): 10109,
    (75, 1): 10110, (76, 1): 10111, (88, 1): 10112, (89, 1): 10113,
    (103, 1): 10114, (105, 1): 10115, (20, 2): 10093, (105, 2): 10149,
    # Galarian forms; Meowth and Slowbro already have another form at index 1.
    (52, 2): 10161, (77, 1): 10162, (78, 1): 10163, (79, 1): 10164,
    (80, 2): 10165, (83, 1): 10166, (110, 1): 10167, (122, 1): 10168,
    (144, 1): 10169, (145, 1): 10170, (146, 1): 10171, (199, 1): 10172,
    (222, 1): 10173, (263, 1): 10174, (264, 1): 10175, (554, 1): 10176,
    (555, 2): 10177, (555, 3): 10178, (562, 1): 10179, (618, 1): 10180,
    # Hisuian and Paldean forms shared by the native-title trade pickers.
    (58, 1): 10229, (59, 1): 10230, (100, 1): 10231, (101, 1): 10232,
    (157, 1): 10233, (211, 1): 10234, (215, 1): 10235, (503, 1): 10236,
    (549, 1): 10237, (550, 2): 10247, (570, 1): 10238, (571, 1): 10239,
    (628, 1): 10240, (705, 1): 10241, (706, 1): 10242, (713, 1): 10243,
    (724, 1): 10244, (902, 1): 10248, (905, 1): 10249,
    (128, 1): 10250, (128, 2): 10251, (128, 3): 10252, (194, 1): 10253,
    # Other alternate forms in the bundled Sword/Shield event cards.
    (423, 1): "423-east", (801, 1): 10147, (854, 1): "854-antique", (893, 1): 10192,
    # Remaining Sword/Shield form choices from the app's PKHeX Options response.
    (421, 1): "421-sunshine", (422, 1): "422-east", (487, 1): 10007,
    (479, 1): 10008, (479, 2): 10009, (479, 3): 10010, (479, 4): 10011, (479, 5): 10012,
    (550, 1): 10016, (555, 1): 10017, (641, 1): 10019, (642, 1): 10020, (645, 1): 10021,
    (646, 1): 10023, (646, 2): 10022, (647, 1): 10024,
    (649, 1): "649-douse", (649, 2): "649-shock", (649, 3): "649-burn", (649, 4): "649-chill",
    (678, 1): 10025, (681, 1): 10026,
    (710, 1): 10027, (710, 2): 10028, (710, 3): 10029,
    (711, 1): 10030, (711, 2): 10031, (711, 3): 10032,
    (716, 0): "716-neutral", (716, 1): "716-active",
    (718, 1): 10181, (718, 2): 10118, (718, 3): 10119, (718, 4): 10120,
    (744, 1): 10151, (745, 1): 10126, (745, 2): 10152, (746, 1): 10127,
    (778, 1): 10143, (800, 1): 10155, (800, 2): 10156,
    (845, 1): 10182, (845, 2): 10183, (849, 1): 10184, (855, 1): "855-antique",
    (875, 1): 10185, (876, 1): 10186, (877, 1): 10187,
    (888, 1): 10188, (889, 1): 10189, (890, 1): 10190, (892, 1): 10191,
    (898, 1): 10193, (898, 2): 10194,
    **{(s, n): f"{s}-{name}" for s in (493, 773) for n, name in enumerate((
        "fighting", "flying", "poison", "ground", "rock", "bug", "ghost", "steel", "fire",
        "water", "grass", "electric", "psychic", "ice", "dragon", "dark", "fairy"), start=1)},
    **{(s, n): f"{s}-{name}" for s in (585, 586)
       for n, name in enumerate(("summer", "autumn", "winter"), start=1)},
    **{(s, n): f"{s}-{color}" for s in (669, 670, 671) for n, color in enumerate(FLOWER_COLORS)},
    (670, 5): 10061,  # Eternal Flower
    **{(666, n): 666 if pattern == "meadow" else f"666-{pattern}"
       for n, pattern in enumerate(VIVILLON_PATTERNS)},
    **{(676, n): f"676-{trim}" for n, trim in enumerate(FURFROU_TRIMS, start=1)},
    (493, 18): "493-unknown", (648, 1): 10018, (658, 1): 10117, (658, 2): 10116,
    (720, 1): 10086, (741, 1): 10123, (741, 2): 10124, (741, 3): 10125,
    **{(774, n): key for n, key in enumerate(range(10130, 10143), start=1)},
    (901, 1): 10272, (916, 1): 10254,
    (925, 0): 10257, (925, 1): 925,  # The game stores Family of Three first; PokéAPI defaults to Four.
    (931, 1): 10260, (931, 2): 10261, (931, 3): 10262, (964, 1): 10256,
    (978, 1): 10258, (978, 2): 10259, (982, 1): 10255, (999, 1): 10263,
    (1012, 1): "1012-artisan", (1013, 1): "1013-masterpiece",
    (1017, 1): 10273, (1017, 2): 10274, (1017, 3): 10275,
    (1024, 1): 10276, (1024, 2): 10277,
    # Mega Evolutions and Primal Reversions.
    (3, 1): 10033, (6, 1): 10034, (6, 2): 10035, (9, 1): 10036, (15, 1): 10090, (18, 1): 10073,
    (26, 2): 10304, (26, 3): 10305, (36, 1): 10278, (65, 1): 10037, (71, 1): 10279, (80, 1): 10071,
    (94, 1): 10038, (115, 1): 10039, (121, 1): 10280, (127, 1): 10040, (130, 1): 10041,
    (142, 1): 10042, (149, 1): 10281, (150, 1): 10043, (150, 2): 10044, (154, 1): 10282,
    (160, 1): 10283, (181, 1): 10045, (208, 1): 10072, (212, 1): 10046, (214, 1): 10047,
    (227, 1): 10284, (229, 1): 10048, (248, 1): 10049, (254, 1): 10065, (257, 1): 10050,
    (260, 1): 10064, (282, 1): 10051, (302, 1): 10066, (303, 1): 10052, (306, 1): 10053,
    (308, 1): 10054, (310, 1): 10055, (319, 1): 10070, (323, 1): 10087, (334, 1): 10067,
    (354, 1): 10056, (358, 1): 10306, (359, 1): 10057, (359, 2): 10307, (362, 1): 10074,
    (373, 1): 10089, (376, 1): 10076, (380, 1): 10062, (381, 1): 10063, (382, 1): 10077,
    (383, 1): 10078, (384, 1): 10079, (398, 1): 10308, (428, 1): 10088, (445, 1): 10058,
    (445, 2): 10309, (448, 1): 10059, (448, 2): 10310, (460, 1): 10060, (475, 1): 10068,
    (478, 1): 10285, (485, 1): 10311, (491, 1): 10312, (500, 1): 10286, (530, 1): 10287,
    (531, 1): 10069, (545, 1): 10288, (560, 1): 10289, (604, 1): 10290, (609, 1): 10291,
    (623, 1): 10313, (652, 1): 10292, (655, 1): 10293, (658, 3): 10294, (668, 1): 10295,
    (670, 6): 10296, (678, 2): 10314, (678, 3): 10326, (687, 1): 10297, (689, 1): 10298,
    (691, 1): 10299, (701, 1): 10300, (718, 5): 10301, (719, 1): 10075, (740, 1): 10315,
    (768, 1): 10316, (780, 1): 10302, (801, 2): 10317, (801, 3): 10318, (807, 1): 10319,
    (870, 1): 10303, (952, 1): 10320, (970, 1): 10321,
    (978, 3): 10322, (978, 4): 10323, (978, 5): 10324, (998, 1): 10325,
    # Forms that share artwork or have no separate pixel sprite in PokéAPI's default set.
    (59, 2): 10230, (101, 2): 10232, (549, 2): 10237, (713, 2): 10243, (900, 1): 900,
    (414, 1): 414, (414, 2): 414,
    **{(s, n): s for s in (664, 665) for n in range(1, len(VIVILLON_PATTERNS))},
    **{(s, n): s for s in (1007, 1008) for n in range(1, 5)},
    (1017, 4): 1017, (1017, 5): 10273, (1017, 6): 10274, (1017, 7): 10275,
}


GEN3_DEOXYS_FORM = {"firered": 1, "leafgreen": 2, "emerald": 3}


def display_form(game: str, species: int, form: int = 0, version: str = "") -> int:
    """Gen 3 Deoxys has no form byte; display the selected cartridge's form."""
    if game in ("frlg", "rse") and species == 386 and not form:
        return GEN3_DEOXYS_FORM.get(version, 0)
    return form


def sprite_key(species: int, form: int = 0, gigantamax: bool = False, sweet: int | None = None) -> int | str | None:
    # Every cream of Alcremie Gigantamaxes into the one shape.
    if gigantamax and (key := GIGANTAMAX_SPRITES.get((species, 0 if species == 869 else form))):
        return key
    if species == 869 and 0 <= form < len(ALCREMIE_CREAMS):
        decoration = ALCREMIE_SWEETS[sweet] if sweet is not None and 0 <= sweet < len(ALCREMIE_SWEETS) else "strawberry"
        return f"869-{ALCREMIE_CREAMS[form]}-{decoration}-sweet"
    return FORM_SPRITES.get((species, form), None if form else species)
