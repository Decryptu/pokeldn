from pokeldn.frlg.gift.gift_composer import (
    FRLG_RULES,
    FlagSet,
    AddVar,
    AllOf,
    CARD_TYPE_LINK_STAT,
    GET_CARD_BATTLES_WON,
    GiveRandomEgg,
    ReadSpecial,
    AnyOf,
    BattleLegendary,
    DeliveryPlan,
    DeliveryStage,
    Exit,
    GiftSpec,
    SHARE_ALWAYS,
    GiveEgg,
    GiveItem,
    GivePokemon,
    Message,
    Not,
    RelativeToPlayer,
    RequireSpecialResult,
    SetVar,
    SPECIAL_HAS_ALL_KANTO_MONS,
    ShowSprite,
    StampRallySpec,
    StampSlot,
    VAR_MYSTERY_GIFT_1,
    VarEquals,
    WonderCardSpec,
    WonderGift,
    build_draw_count_script,
    build_seed_rate_script,
    build_seed_read_script,
    build_ask_script, build_switch_script,
    build_bound_script,
    build_talk_script,
)
import dataclasses

from pokeldn.frlg.rom import builds, native_script
from pokeldn.frlg.rom import rng_script
from pokeldn.frlg.gift import ereader_trainer, stamp_rally, wonder_card
from pokeldn.frlg.rom import mystery_event
from pokeldn.frlg.save import mevent_pokemon, mon as monmod
from pokeldn.frlg.text import charmap
from pokeldn.frlg.rom.scrcmd import VAR_0x8008, VAR_RESULT


def _per_build(definition, script):
    """-> `definition`, rebuilt for each cartridge by `script(build)`, its Mystery Event script,
    which carries a build address [builds.py]. `definition.mevent` is French FireRed's."""
    return dataclasses.replace(definition, for_build=lambda build: dataclasses.replace(
        definition, mevent=script(build), for_build=None))


# pokefirered/include/constants/{items,species,event_objects}.h
ITEM_TM29_PSYCHIC = 317
ITEM_TM46_THIEF = 334
SPECIES_BALTOY = 318
SPECIES_CLAYDOL = 319
SPECIES_PORYGON = 137        # 13 is WEEDLE, which the card icon draws as an Aspicot
OBJ_EVENT_GFX_CLEFAIRY = 113
DIR_WEST = 3
MOVE_ZAP_CANNON = 192
MOVE_ERUPTION = 284
MOVE_REFRESH = 287
MOVE_WATER_SPOUT = 323

GIFT_PORYGON_TMS = "porygon-tm-gift"
GIFT_WORLDS_XP = "worlds-xp"
PORYGON_TM_GIFT_FLAG_ID = 1007
WORLDS_XP_GIFT_FLAG_ID = 1006
VAR_STARTER_MON = 0x4031
WORLDS_XP_STATE_VAR = 0x40BD
WORLDS_XP_STATE_NEW = 0
WORLDS_XP_STATE_BATTLED = 1
WORLDS_XP_STATE_RECEIVED = 2

CELEBI_GIFT = WonderGift(
    slug=wonder_card.GIFT_CELEBI,
    card=WonderCardSpec(
        icon_species=wonder_card.DEFAULT_GIFT_ICON_SPECIES,
        title=wonder_card.DEFAULT_GIFT_TITLE,
        subtitle=wonder_card.DEFAULT_GIFT_SUBTITLE,
        body=wonder_card.DEFAULT_GIFT_BODY,
        footer1=wonder_card.DEFAULT_GIFT_SIGNATURE,
        default_flag_id=1003,
    ),
    intro_message="A special CELEBI delivery has arrived!",
    event=GiftSpec(),
    delivery=DeliveryPlan(delivery=(DeliveryStage(
        GivePokemon(
            wonder_card.SPECIES_CELEBI,
            level=50,
            fateful_encounter=True,
            moves=(
                wonder_card.MOVE_LEECH_SEED,
                wonder_card.MOVE_RECOVER,
                wonder_card.MOVE_HEAL_BELL,
                wonder_card.MOVE_SAFEGUARD,
            ),
            failure_message=(
                "Oh, your party appears to be full.\n"
                "Please make room and come back!"),
        ),
        Message("{PLAYER} received a CELEBI\nfrom the deliveryman!"),
    ),)),
    completed_message="Please look forward to future\nMYSTERY GIFTS!",
)

LEGENDARY_BEAST_GIFT = WonderGift(
    slug=wonder_card.GIFT_BEAST_CUTSCENE,
    card=WonderCardSpec(
        icon_species=wonder_card.SPECIES_CLAYDOL,
        title="LEGENDARY BEAST",
        subtitle="A shocking encounter!",
        body=("Meet the delivery man for", "berries and a beastly battle!"),
        footer1="pokeldn",
        default_flag_id=1003,
    ),
    intro_message=(
        "A MYSTERY GIFT arrived!"),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "You must be {PLAYER}!\n"
                "Something is here for you."),
        ),
        DeliveryStage(GiveItem(wonder_card.ITEM_LANSAT_BERRY)),
        DeliveryStage(GiveItem(wonder_card.ITEM_LIECHI_BERRY)),
        DeliveryStage(
            ShowSprite(
                wonder_card.OBJ_EVENT_GFX_SUICUNE,
                RelativeToPlayer(dx=1),
                direction=wonder_card.DIR_WEST,
                delay_frames=30,
            ),
            condition=VarEquals(VAR_STARTER_MON, 0),
        ),
        DeliveryStage(
            ShowSprite(
                wonder_card.OBJ_EVENT_GFX_ENTEI,
                RelativeToPlayer(dx=1),
                direction=wonder_card.DIR_WEST,
                delay_frames=30,
            ),
            condition=VarEquals(VAR_STARTER_MON, 1),
        ),
        DeliveryStage(
            ShowSprite(
                wonder_card.OBJ_EVENT_GFX_RAIKOU,
                RelativeToPlayer(dx=1),
                direction=wonder_card.DIR_WEST,
                delay_frames=30,
            ),
            condition=Not(AnyOf((
                VarEquals(VAR_STARTER_MON, 0),
                VarEquals(VAR_STARTER_MON, 1),
            ))),
        ),
        DeliveryStage(
            Message(
                "A Legendary Beast appeared!\n"
                "Here, take this."),
        ),
        DeliveryStage(GiveItem(wonder_card.ITEM_MASTER_BALL)),
        DeliveryStage(
            BattleLegendary(
                wonder_card.SPECIES_SUICUNE,
                level=wonder_card.LEGENDARY_BEAST_LEVEL),
            condition=VarEquals(VAR_STARTER_MON, 0),
        ),
        DeliveryStage(
            BattleLegendary(
                wonder_card.SPECIES_ENTEI,
                level=wonder_card.LEGENDARY_BEAST_LEVEL),
            condition=VarEquals(VAR_STARTER_MON, 1),
        ),
        DeliveryStage(
            BattleLegendary(
                wonder_card.SPECIES_RAIKOU,
                level=wonder_card.LEGENDARY_BEAST_LEVEL),
            condition=Not(AnyOf((
                VarEquals(VAR_STARTER_MON, 0),
                VarEquals(VAR_STARTER_MON, 1),
            ))),
        ),
    )),
    completed_message="Please enjoy another encounter!",
)

# Shareable: the receiving console may pass it on (Mystery Gift -> Wonder Cards -> SEND).
LEGENDARY_BEAST_GIFT_SHARE = dataclasses.replace(
    LEGENDARY_BEAST_GIFT,
    slug="beast-cutscene-share",
    event=GiftSpec(repeatable=True, shareable=SHARE_ALWAYS),
)

SUN_MOON_RALLY = WonderGift(
    slug="sun-moon-rally",
    card=WonderCardSpec(
        icon_species=wonder_card.SPECIES_CLAYDOL,
        title="SUN AND MOON RALLY",
        subtitle="Collect both stamps!",
        body=(
            "Collect SOLROCK and LUNATONE",
            "stamps from event hosts.",
            "Claim each Pokemon, then",
            "receive a special grand prize!",
        ),
        footer1="pokeldn",
        default_flag_id=stamp_rally.STAMP_RALLY_FLAG_ID,
    ),
    intro_message="Let me inspect your STAMP RALLY card!",
    event=StampRallySpec(
        slots=(
            StampSlot(
                slug=stamp_rally.GIFT_SOLROCK_STAMP,
                stamp_species=stamp_rally.SPECIES_SOLROCK,
                stamp_id=stamp_rally.SOLROCK_STAMP_ID,
                delivery=DeliveryPlan(
                    pre_stages=(DeliveryStage(
                        Message(
                            "Your SOLROCK STAMP checks out!\n"
                            "Please accept this SOLROCK."),
                        GivePokemon(
                            stamp_rally.SPECIES_SOLROCK,
                            level=stamp_rally.SOLROCK_LEVEL),
                    ),),
                ),
            ),
            StampSlot(
                slug=stamp_rally.GIFT_LUNATONE_STAMP,
                stamp_species=stamp_rally.SPECIES_LUNATONE,
                stamp_id=stamp_rally.LUNATONE_STAMP_ID,
                delivery=DeliveryPlan(
                    pre_stages=(DeliveryStage(
                        Message(
                            "Your LUNATONE STAMP checks out!\n"
                            "Please accept this LUNATONE."),
                        GivePokemon(
                            stamp_rally.SPECIES_LUNATONE,
                            level=stamp_rally.LUNATONE_LEVEL),
                    ),),
                ),
            ),
        ),
        completion=DeliveryPlan(
            pre_stages=(DeliveryStage(
                Message(
                    "Both STAMP rewards are yours!\n"
                    "Please accept the grand prize."),
                GivePokemon(wonder_card.SPECIES_CELEBI,
                            level=stamp_rally.CELEBI_LEVEL),
            ),),
            post_stages=(DeliveryStage(
                Message(
                    "Congratulations! CELEBI is yours!\n"
                    "The STAMP RALLY is complete."),
            ),),
        ),
    ),
    delivery=DeliveryPlan(),
    completed_message=(
        "You completed the STAMP RALLY!\n"
        "Thank you for participating."),
)


PORYGON_TM_GIFT = WonderGift(
    slug=GIFT_PORYGON_TMS,
    card=WonderCardSpec(
        icon_species=SPECIES_PORYGON,
        title="PORYGON TM GIFT",
        subtitle="Two useful techniques",
        body=(
            "CLEFAIRY has two special TMs",
            "waiting for you!",
            "Visit the deliveryman on the",
            "2nd floor of a Pokemon Center.",
        ),
        footer1=" - POKELDN",
        default_flag_id=PORYGON_TM_GIFT_FLAG_ID,
    ),
    intro_message="A special CLEFAIRY delivery has arrived!",
    event=GiftSpec(),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            ShowSprite(
                OBJ_EVENT_GFX_CLEFAIRY,
                RelativeToPlayer(dx=3),
                direction=DIR_WEST,
                delay_frames=20,
            ),
            Message("CLEFAIRY brought you TM29 PSYCHIC!"),
            GiveItem(ITEM_TM29_PSYCHIC),
        ),
        DeliveryStage(
            Message("CLEFAIRY also brought you TM46 THIEF!"),
            GiveItem(ITEM_TM46_THIEF),
        ),
    )),
    completed_message=(
        "CLEFAIRY already delivered both TMs.\n"
        "Use PSYCHIC and THIEF wisely!"),
)


WORLDS_XP_GIFT = WonderGift(
    slug=GIFT_WORLDS_XP,
    card=WonderCardSpec(
        icon_species=SPECIES_CLAYDOL,
        bg_type=1,
        title="FANtastic Mystery Gift - WORLDS 26",
        subtitle="A Legendary Experience!",
        body=(
            "An EGG of ruins is waiting. Talk to the",
            "deliveryman to see why it is attracting",
            "a LEGENDARY aura.",
            "We hope you enjoy this fan-made event!",
        ),
        footer1=" - decryptu.github.io/pokeldn",
        footer2="NOTE. not official use at your own risk",
        default_flag_id=WORLDS_XP_GIFT_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\nGIFT System."),
    event=GiftSpec(repeatable=True, shareable="always"),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Exit(),
            condition=VarEquals(WORLDS_XP_STATE_VAR, WORLDS_XP_STATE_RECEIVED),
        ),
        DeliveryStage(
            SetVar(VAR_MYSTERY_GIFT_1, 0),
            RequireSpecialResult(
                SPECIAL_HAS_ALL_KANTO_MONS,
                1,
                "Finish the DEX!",
            ),
            GivePokemon(
                wonder_card.SPECIES_CELEBI,
                level=50,
            ),
            Message("Congrats! Here is a CELEBI."),
            SetVar(WORLDS_XP_STATE_VAR, WORLDS_XP_STATE_RECEIVED),
            Exit(),
            condition=VarEquals(WORLDS_XP_STATE_VAR, WORLDS_XP_STATE_BATTLED),
        ),
        DeliveryStage(
            GiveEgg(
                SPECIES_BALTOY,
                moves=(
                    MOVE_REFRESH,
                    MOVE_ZAP_CANNON,
                    MOVE_ERUPTION,
                    MOVE_WATER_SPOUT,
                ),
            ),
            Message("This egg has the power of\n"
                    "3 beasts from a time of ruins."),
        ),
        DeliveryStage(
            ShowSprite(
                wonder_card.OBJ_EVENT_GFX_SUICUNE,
                RelativeToPlayer(dx=1),
                direction=wonder_card.DIR_WEST,
                delay_frames=30,
            ),
            condition=VarEquals(VAR_STARTER_MON, 0),
        ),
        DeliveryStage(
            ShowSprite(
                wonder_card.OBJ_EVENT_GFX_ENTEI,
                RelativeToPlayer(dx=1),
                direction=wonder_card.DIR_WEST,
                delay_frames=30,
            ),
            condition=VarEquals(VAR_STARTER_MON, 1),
        ),
        DeliveryStage(
            ShowSprite(
                wonder_card.OBJ_EVENT_GFX_RAIKOU,
                RelativeToPlayer(dx=1),
                direction=wonder_card.DIR_WEST,
                delay_frames=30,
            ),
            condition=Not(AnyOf((
                VarEquals(VAR_STARTER_MON, 0),
                VarEquals(VAR_STARTER_MON, 1),
            ))),
        ),
        DeliveryStage(
            Message("What is that?"),
            GiveItem(wonder_card.ITEM_MASTER_BALL),
            SetVar(WORLDS_XP_STATE_VAR, WORLDS_XP_STATE_BATTLED),
        ),
        DeliveryStage(
            BattleLegendary(
                wonder_card.SPECIES_SUICUNE,
                level=wonder_card.LEGENDARY_BEAST_LEVEL,
            ),
            condition=VarEquals(VAR_STARTER_MON, 0),
        ),
        DeliveryStage(
            BattleLegendary(
                wonder_card.SPECIES_ENTEI,
                level=wonder_card.LEGENDARY_BEAST_LEVEL,
            ),
            condition=VarEquals(VAR_STARTER_MON, 1),
        ),
        DeliveryStage(
            BattleLegendary(
                wonder_card.SPECIES_RAIKOU,
                level=wonder_card.LEGENDARY_BEAST_LEVEL,
            ),
            condition=Not(AnyOf((
                VarEquals(VAR_STARTER_MON, 0),
                VarEquals(VAR_STARTER_MON, 1),
            ))),
        ),
    )),
    completed_message="Visit decryptu.github.io/pokeldn",
)


# The official event sent card and trainer in separate sessions [MysteryEventScript_VisitingTrainer,
# data/mystery_event_msg.s:113]; this sends both. The trainer lands in
# gSaveBlock2Ptr->battleTower.ereaderTrainer.
VISITING_TRAINER_FLAG_ID = 1008
GIFT_VISITING_TRAINER = "visiting-trainer"

VISITING_TRAINER_GIFT = WonderGift(
    slug=GIFT_VISITING_TRAINER,
    card=WonderCardSpec(
        icon_species=ereader_trainer.SPECIES_PIKACHU,
        title="VISITING TRAINER",
        subtitle="A challenger has come to KANTO",
        body=(
            "A TRAINER has arrived in the SEVII",
            "ISLANDS looking for you.",
            "Go to the house on SEVEN ISLAND and",
            "talk to the old woman to battle.",
        ),
        footer1="pokeldn",
        default_flag_id=VISITING_TRAINER_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    # The trainer arrives at the Mystery Gift menu; this stage only says where to find it.
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "A TRAINER has arrived in the SEVII\n"
                "ISLANDS looking for you."),
            Message(
                "{PLAYER}, go to the house on SEVEN\n"
                "ISLAND to take up the challenge."),
        ),
    )),
    completed_message=(
        "The visiting TRAINER is waiting on\n"
        "SEVEN ISLAND."),
    trainer=ereader_trainer.build("red"),
)


# --- The Mystery Event VM ------------------------------------------------------------------------

GIFT_MEVENT_PROBE = "mystery-event-probe"
MEVENT_PROBE_FLAG_ID = 1009

# Marker status; each value's meaning is tabled in docs/frlg_rom.md.
MEVENT_PROBE_STATUS = 42
MEVENT_PROBE_BYTES = b"MEVENT-PROBE-01"


def build_mevent_probe_script(*, status=MEVENT_PROBE_STATUS, probe=MEVENT_PROBE_BYTES):
    """givenationaldex, a marker status, then a read-only checksum over our own bytes. `checksum` is
    terminal, so it goes last and leaves the status intact [docs/frlg_rom.md]."""
    script = mystery_event.MysteryEventScript()
    marker = script.blob(probe)
    script.givenationaldex().setstatus(status).checksum(marker)
    return script.assemble()


MEVENT_PROBE_GIFT = WonderGift(
    slug=GIFT_MEVENT_PROBE,
    card=WonderCardSpec(
        icon_species=SPECIES_PORYGON,
        title="MYSTERY EVENT",
        subtitle="A gift from the MYSTERY EVENT",
        body=(
            "The MYSTERY EVENT system has sent",
            "something to your POKEDEX.",
            "Check whether it can now record",
            "POKEMON from other regions.",
        ),
        footer1="pokeldn",
        default_flag_id=MEVENT_PROBE_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "The MYSTERY EVENT has already been\n"
                "delivered to your POKEDEX."),
        ),
    )),
    completed_message=(
        "The MYSTERY EVENT has already been\n"
        "delivered."),
    mevent=build_mevent_probe_script(),
)


GIFT_MEVENT_CELEBI = "mystery-event-celebi"
MEVENT_CELEBI_FLAG_ID = 1010

SPECIES_CELEBI_MEVENT = 251
SPECIES_CLEFAIRY_MEVENT = 35
MOVE_CONFUSION = 93
MOVE_RECOVER = 105
MOVE_HEAL_BELL = 215
MOVE_ANCIENT_POWER = 246

# Read as three lines of three on the console's mail screen.
MEVENT_CELEBI_MAIL_WORDS = (
    "hello", "friend", "",
    "i_ve_arrived", "", "",
    "thank_you", "enjoy", "",
)


def build_mevent_celebi_script(*, nickname="CELEBI", level=30, build=None):
    """`givepokemon`: a struct Pokemon plus its struct Mail. No `setstatus` follows: givepokemon
    leaves 2 for success and 3 for a full party."""
    mon = mevent_pokemon.build_party_mon(
        SPECIES_CELEBI_MEVENT, level,
        moves=(MOVE_CONFUSION, MOVE_RECOVER, MOVE_HEAL_BELL, MOVE_ANCIENT_POWER),
        pp=(25, 20, 5, 5),
        nickname=nickname,
        ot_name="POKELDN",
        held_item=mevent_pokemon.ITEM_ORANGE_MAIL,
        language=builds.resolve(build).language_id)
    mail = mevent_pokemon.build_mail(
        MEVENT_CELEBI_MAIL_WORDS, player_name="POKELDN",
        species=SPECIES_CELEBI_MEVENT, item_id=mevent_pokemon.ITEM_ORANGE_MAIL)
    payload = mevent_pokemon.build_givepokemon_payload(mon, mail)

    script = mystery_event.MysteryEventScript()
    script.givepokemon(script.blob(payload)).end()
    return script.assemble()


MEVENT_CELEBI_GIFT = WonderGift(
    slug=GIFT_MEVENT_CELEBI,
    card=WonderCardSpec(
        icon_species=SPECIES_CELEBI_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A POKEMON with a letter",
        body=(
            "A POKEMON has been sent straight to",
            "your party, and it is carrying MAIL.",
            "There is no need to visit a POKEMON",
            "CENTER for this one.",
        ),
        footer1="pokeldn",
        default_flag_id=MEVENT_CELEBI_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "The POKEMON was sent straight to\n"
                "your party, {PLAYER}."),
            Message(
                "Read the MAIL it is holding to see\n"
                "the message that came with it."),
        ),
    )),
    completed_message=(
        "The POKEMON went straight to your\n"
        "party."),
    mevent=build_mevent_celebi_script(),
)
MEVENT_CELEBI_GIFT = _per_build(MEVENT_CELEBI_GIFT,
                                lambda build: build_mevent_celebi_script(build=build))


GIFT_MEVENT_NPC = "mystery-event-npc"
MEVENT_NPC_FLAG_ID = 1011

# PALLET TOWN, group 3 map 0 [data/maps/map_groups.json]; local ids start at 1 in map.json order
# [data/maps/PalletTown/map.json].
MAP_GROUP_PALLET_TOWN = 3
MAP_NUM_PALLET_TOWN = 0
PALLET_TOWN_OBJECT_SIGN_LADY = 1
PALLET_TOWN_OBJECT_FAT_MAN = 2

MEVENT_NPC_STATUS = 55          # our marker; initramscript leaves the status untouched

# Pallet Town objects wander [decomp:data/maps/PalletTown/map.json]; the mother never moves or
# hides, so anything the player must talk to at a chosen moment binds to her [docs/frlg_rng.md].
MAP_GROUP_PLAYERS_HOUSE = 4
MAP_NUM_PLAYERS_HOUSE = 0
PLAYERS_HOUSE_OBJECT_MOM = 1

# CERULEAN CAVE B1F, group 1 map 74 [data/maps/map_groups.json]; MEWTWO at (7,12) is object 3
# [data/maps/CeruleanCave_B1F/map.json]. Binding there replaces his encounter script.
MAP_GROUP_CERULEAN_CAVE = 1
MAP_NUM_CERULEAN_CAVE_B1F = 74
CERULEAN_CAVE_B1F_OBJECT_ULTRA_BALL = 1
CERULEAN_CAVE_B1F_OBJECT_MAX_REVIVE = 2
CERULEAN_CAVE_B1F_OBJECT_MEWTWO = 3


def _at_mom(kwargs):
    """Bind to the mother unless the caller names another object."""
    return {"map_group": MAP_GROUP_PLAYERS_HOUSE, "map_num": MAP_NUM_PLAYERS_HOUSE,
            "object_id": PLAYERS_HOUSE_OBJECT_MOM, **kwargs}


def build_mevent_npc_script(*, map_group=MAP_GROUP_PALLET_TOWN, map_num=MAP_NUM_PALLET_TOWN,
                            object_id=PALLET_TOWN_OBJECT_FAT_MAN, lines=None, actions=None,
                            field_script=None):
    """`initramscript`: bind a field script to any map and object; it runs instead of the object's
    own [decomp:src/field_control_avatar.c:458] and takes the delivery man's one RAM script slot.
    Trap: while bound, the menu shows no Wonder Card (ValidateRamScript) [docs/frlg_gift.md]."""
    if actions is not None:
        if field_script is not None or lines is not None:
            raise ValueError("give actions, lines or a field_script, not more than one")
        field_script = build_bound_script(actions, slug=GIFT_MEVENT_NPC)
    elif field_script is None:
        lines = lines or (
            "The MYSTERY EVENT reached me before\n"
            "it reached you, {PLAYER}.",
            "Nobody told me what to say, so I am\n"
            "saying this instead.",
        )
        field_script = build_talk_script(lines, slug=GIFT_MEVENT_NPC)
    elif lines is not None:
        raise ValueError("give lines or a field_script, not both")

    script = mystery_event.MysteryEventScript()
    # initramscript sets no status, so the marker proves the chain reached past it.
    script.initramscript(map_group, map_num, object_id, script.blob(field_script))
    script.setstatus(MEVENT_NPC_STATUS).end()
    return script.assemble()


MEVENT_NPC_GIFT = WonderGift(
    slug=GIFT_MEVENT_NPC,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="Someone in PALLET TOWN knows",
        body=(
            "Word of the MYSTERY EVENT has",
            "reached PALLET TOWN already.",
            "Talk to the man in the south of",
            "town to hear what he was told.",
        ),
        # Not displayed while the script is bound; a Wonder Card session must carry one.
        footer1="pokeldn",
        default_flag_id=MEVENT_NPC_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    # Replaced by the bound script, so never run; a Wonder Card session must carry a RAM script.
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN has heard\n"
                "about the MYSTERY EVENT."),
        ),
    )),
    completed_message=(
        "Talk to the man in the south of\n"
        "PALLET TOWN."),
    mevent=build_mevent_npc_script(),
)


GIFT_RNG_SHINY_DITTO = "rng-shiny-ditto"
RNG_SHINY_DITTO_FLAG_ID = 1013

SPECIES_DITTO = 132
RNG_DITTO_LEVEL = 50

# The gRngValue that makes CreateMon's next four draws a shiny Ditto for this console's TID/SID;
# lcg.draws(seed, 4) recomputes it and rng_script.predict_wild_mon states it.
RNG_DITTO_SEED = 0x81F6816D


def build_rng_shiny_ditto_script(seed=RNG_DITTO_SEED, species=SPECIES_DITTO,
                                 level=RNG_DITTO_LEVEL, build=None, **kwargs):
    """Installs "talk to this man and fight a Pokemon we chose": the field script sets gRngValue
    and calls setwildbattle in one frame, so the mon is a pure function of the seed
    [rng_script.py]."""
    return build_mevent_npc_script(
        field_script=rng_script.build_wild_battle_script(
            seed, species, level, address=builds.resolve(build).rng), **kwargs)


RNG_SHINY_DITTO_GIFT = WonderGift(
    slug=GIFT_RNG_SHINY_DITTO,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A rare POKEMON in PALLET TOWN",
        body=(
            "Something strange has been seen",
            "in the south of PALLET TOWN.",
            "Talk to the man there, and bring",
            "a POKE BALL.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_SHINY_DITTO_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Something strange was seen in\n"
                "the south of PALLET TOWN."),
        ),
    )),
    completed_message=(
        "Talk to the man in the south of\n"
        "PALLET TOWN."),
    mevent=build_rng_shiny_ditto_script(),
)
RNG_SHINY_DITTO_GIFT = _per_build(RNG_SHINY_DITTO_GIFT,
                                  lambda build: build_rng_shiny_ditto_script(build=build))


GIFT_RNG_SEED_READER = "rng-seed-reader"
RNG_SEED_READER_FLAG_ID = 1015


def build_rng_seed_reader_script(build=None, **kwargs):
    """Installs "talk to this man and he tells you the RNG seed": copies gRngValue into
    gSpecialVar_0x8000/0x8001 (0x020370B4) and prints it in one frame, writing nothing
    [gift_composer.build_seed_read_script]."""
    return build_mevent_npc_script(
        field_script=build_seed_read_script(address=builds.resolve(build).rng,
                                            var_address=builds.resolve(build).ewram.get("special_var_8000")),
        **_at_mom(kwargs))


RNG_SEED_READER_GIFT = WonderGift(
    slug=GIFT_RNG_SEED_READER,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A man who reads numbers",
        body=(
            "Your MOM has learned to read a",
            "number nobody is meant to see.",
            "Talk to her at home, and then",
            "talk to her again.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_SEED_READER_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "A man in PALLET TOWN can read\n"
                "a hidden number."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_seed_reader_script(),
)
RNG_SEED_READER_GIFT = _per_build(RNG_SEED_READER_GIFT,
                                  lambda build: build_rng_seed_reader_script(build=build))


GIFT_RNG_RATE_PROBE = "rng-rate-probe"
RNG_RATE_PROBE_FLAG_ID = 1016


def build_rng_rate_probe_script(frames=None, build=None, **kwargs):
    """Installs "talk to this man and he times the RNG": reads gRngValue, waits an exact number of
    frames with `delay`, and reads it again."""
    asked = ({} if frames is None else {"frames": frames})
    return build_mevent_npc_script(
        field_script=build_seed_rate_script(address=builds.resolve(build).rng,
                                            var_address=builds.resolve(build).ewram.get("special_var_8000"), **asked),
        **_at_mom(kwargs))


RNG_RATE_PROBE_GIFT = WonderGift(
    slug=GIFT_RNG_RATE_PROBE,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A man who counts",
        body=(
            "Your MOM will read a number,",
            "wait, and read it again. Talk",
            "to her at home and write both",
            "of them down.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_RATE_PROBE_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "A man in PALLET TOWN counts\n"
                "something nobody can see."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_rate_probe_script(),
)
RNG_RATE_PROBE_GIFT = _per_build(RNG_RATE_PROBE_GIFT,
                                 lambda build: build_rng_rate_probe_script(build=build))


GIFT_RNG_RATE_PROBE_LONG = "rng-rate-probe-3000"
RNG_RATE_PROBE_LONG_FLAG_ID = 1017
RNG_RATE_PROBE_LONG_FRAMES = 3000

# Two models fit 1,202 turns over 600 frames, 2N + 2 and 2.003333N; 3000 frames separates them
# [docs/frlg_rng.md].
RNG_RATE_PROBE_LONG_PREDICTIONS = {"constant overhead (2N+2)": 2 * RNG_RATE_PROBE_LONG_FRAMES + 2,
                                   "rate above 2 (2.003333N)": 6010}

RNG_RATE_PROBE_LONG_GIFT = WonderGift(
    slug=GIFT_RNG_RATE_PROBE_LONG,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="The man counts for longer",
        body=(
            "Your MOM will count again, but",
            "five times as long. Talk to her",
            "at home and wait, then press A.",
            "",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_RATE_PROBE_LONG_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "The man in PALLET TOWN will\n"
                "count for longer this time."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_rate_probe_script(frames=RNG_RATE_PROBE_LONG_FRAMES),
)
RNG_RATE_PROBE_LONG_GIFT = _per_build(
    RNG_RATE_PROBE_LONG_GIFT,
    lambda build: build_rng_rate_probe_script(frames=RNG_RATE_PROBE_LONG_FRAMES, build=build))


GIFT_MEVENT_SWEEP = "mevent-opcode-sweep"
MEVENT_SWEEP_FLAG_ID = 1005

# setenigmaberry, addrareword and addtrainer in one card, a marker after each: status 2 all ran,
# 1 the berry did not validate [IsEnigmaBerryValid, src/berry.c:984], 42 stopped before
# setenigmaberry, 41 before addtrainer. Description pointers are per build [Build.enigma_desc].
MEVENT_SWEEP_BERRY_DESC1, MEVENT_SWEEP_BERRY_DESC2 = builds.DEFAULT.enigma_desc
MEVENT_SWEEP_RARE_WORD = 0
MEVENT_SWEEP_MARK_RAREWORD = 41
MEVENT_SWEEP_MARK_TRAINER = 42


def build_sweep_berry(name="PKLDN", build=None):
    """struct Berry2, 28 bytes: the console's own growth data under a name of ours."""
    desc1, desc2 = builds.resolve(build).enigma_desc
    encoded = charmap.encode(name).ljust(6, b"\x00")[:6] + b"\xFF"
    return (encoded
            + bytes([0])                                    # firmness
            + (0).to_bytes(2, "little")                     # size
            + bytes([2, 1])                                 # maxYield, minYield - both nonzero
            + desc1.to_bytes(4, "little")
            + desc2.to_bytes(4, "little")
            + bytes([24])                                   # stageDuration: nonzero, or invalid
            + bytes([40, 40, 40, 40, 40, 40])               # spicy dry sweet bitter sour smoothness
            + bytes([0]))                                   # pad to 28


def build_mevent_sweep_script(build=None):
    script = mystery_event.MysteryEventScript()
    script.addrareword(MEVENT_SWEEP_RARE_WORD)
    script.setstatus(MEVENT_SWEEP_MARK_RAREWORD)
    script.addtrainer(script.blob(ereader_trainer.build("red")))
    script.setstatus(MEVENT_SWEEP_MARK_TRAINER)
    script.setenigmaberry(script.blob(build_sweep_berry(build=build)))
    script.end()
    return script.assemble()


MEVENT_SWEEP_GIFT = WonderGift(
    slug=GIFT_MEVENT_SWEEP,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="Three things at once",
        body=(
            "A BERRY, a word for the",
            "questionnaire, and a TRAINER",
            "waiting on SEVEN ISLAND.",
            "Check all three.",
        ),
        footer1="pokeldn",
        default_flag_id=MEVENT_SWEEP_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Three gifts arrived together\n"
                "from far away."),
        ),
    )),
    completed_message="Look in your BERRY POUCH.",
    mevent=build_mevent_sweep_script(),
)
MEVENT_SWEEP_GIFT = _per_build(MEVENT_SWEEP_GIFT, build_mevent_sweep_script)


GIFT_RESIDENT_HOOK = "resident-hook"
RESIDENT_HOOK_FLAG_ID = 1003

# Installs a per-frame hook from the save: talking to MOM after any reset puts it back, with no
# link. docs/frlg_rom.md, Code that outlives the session.


def build_resident_hook_script(build=None, **kwargs):
    return build_mevent_npc_script(
        field_script=native_script.build_install_hook_script(build=build), **_at_mom(kwargs))


RESIDENT_HOOK_GIFT = WonderGift(
    slug=GIFT_RESIDENT_HOOK,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="Something that keeps running",
        body=(
            "Your MOM was given something to",
            "hold on to. Talk to her and she",
            "will pass it on. Talk again any",
            "time you switch off and back on.",
        ),
        footer1="pokeldn",
        default_flag_id=RESIDENT_HOOK_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN is holding\n"
                "something for you."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_resident_hook_script(),
)
RESIDENT_HOOK_GIFT = _per_build(RESIDENT_HOOK_GIFT,
                                lambda build: build_resident_hook_script(build=build))


GIFT_SAVE_LOADER = "save-loader"
SAVE_LOADER_FLAG_ID = 1003

# A loader in the script body copies a blob out of filler_B20 (--buffer-script save-write) into
# EWRAM and runs it; shares resident-hook's flag id. docs/frlg_rom.md, Code that outlives the
# session.


def build_save_loader_script(build=None, **kwargs):
    return build_mevent_npc_script(
        field_script=native_script.build_loader_script(build=build), **_at_mom(kwargs))


SAVE_LOADER_GIFT = WonderGift(
    slug=GIFT_SAVE_LOADER,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="Something larger",
        body=(
            "Your MOM is holding the key to",
            "something that was left with",
            "you earlier. Talk to her, and",
            "again after you switch off.",
        ),
        footer1="pokeldn",
        default_flag_id=SAVE_LOADER_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN is holding\n"
                "a key for you."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_save_loader_script(),
)
SAVE_LOADER_GIFT = _per_build(SAVE_LOADER_GIFT,
                              lambda build: build_save_loader_script(build=build))


GIFT_RESIDENT_SAVE = "resident-save"

# The loader pointed at a resident hook kept in the save (--buffer-script save-write --resident
# NAME); same flag id as save-loader. docs/frlg_rom.md, A resident hook kept in the save.


def build_resident_save_script(build=None, **kwargs):
    """MOM runs install-kept out of the RAM script body, through the ram-jump trampoline."""
    from pokeldn.frlg.rom import buffer_script
    tail = (bytes([native_script.SCR_PLAYSE]) + native_script.SE_SUCCESS.to_bytes(2, "little")
            + bytes([native_script.SCR_WAITSE, native_script.SCR_END]))
    return build_mevent_npc_script(
        field_script=native_script.build_body_script(
            buffer_script.build_install_kept(build)[buffer_script.INSTALL_KEPT_THUMB_ENTRY:],
            tail, build=build), **_at_mom(kwargs))


RESIDENT_SAVE_GIFT = WonderGift(
    slug=GIFT_RESIDENT_SAVE,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A helper at home",
        body=(
            "Your MOM keeps something for",
            "you. Talk to her after you",
            "switch on, and it is back.",
        ),
        footer1="pokeldn",
        default_flag_id=SAVE_LOADER_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN is holding\n"
                "a key for you."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_resident_save_script(),
)
RESIDENT_SAVE_GIFT = _per_build(RESIDENT_SAVE_GIFT,
                                lambda build: build_resident_save_script(build=build))


GIFT_BAD_APPLE = "bad-apple"

# 24-byte THUMB guard stub: checks *(u32 *)0x08F40000 == 0x41444142 ("BADA") and tail-branches
# to 0x08F40005 (asm/bad-apple.s), or returns cleanly if the ROM tail is not loaded.
#   ldr r0, =0x08F40000; ldr r1, [r0]; ldr r2, =0x41444142; cmp r1, r2; bne 1f;
#   adds r0, #5; bx r0; 1: bx lr; .word 0x08F40000, 0x41444142
BAD_APPLE_GUARD_STUB = bytes.fromhex("03480168034a914201d10530004770470000f40842414441")


def build_bad_apple_script(**kwargs):
    """MOM runs the Bad Apple!! player loaded at 0x08F40000 (tools/frlg/bad_apple.py)."""
    field_script = (native_script.stage(BAD_APPLE_GUARD_STUB)
                    + native_script.callnative_at(native_script.SCRATCH)
                    + bytes([native_script.SCR_END]))
    return build_mevent_npc_script(field_script=field_script, **_at_mom(kwargs))


BAD_APPLE_GIFT = WonderGift(
    slug=GIFT_BAD_APPLE,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="BAD APPLE!!",
        subtitle="Shadow art at home",
        body=(
            "Talk to your MOM in PALLET",
            "TOWN to play Bad Apple!!",
            "Press B or START to exit.",
        ),
        footer1="pokeldn",
        default_flag_id=SAVE_LOADER_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Talk to your MOM in PALLET TOWN\n"
                "to watch Bad Apple!!"),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_bad_apple_script(),
)


GIFT_KANTO3D = "kanto3d"

# 24-byte THUMB guard stub: checks *(u32 *)0x08F40000 == 0x44334B50 ("PK3D") and tail-branches
# to 0x08F40041 (asm/rom/kanto3d.c), or returns cleanly if the ROM tail is not loaded.
KANTO3D_GUARD_STUB = bytes.fromhex("03480168034a914201d14130004770470000f408504b3344")


def build_kanto3d_script(**kwargs):
    """MOM launches the Kanto 3D first-person raycaster loaded at 0x08F40000."""
    field_script = (native_script.stage(KANTO3D_GUARD_STUB)
                    + native_script.callnative_at(native_script.SCRATCH)
                    + bytes([native_script.SCR_END]))
    return build_mevent_npc_script(field_script=field_script, **_at_mom(kwargs))


KANTO3D_GIFT = WonderGift(
    slug=GIFT_KANTO3D,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="KANTO 3D",
        subtitle="Three ways to see KANTO",
        body=(
            "R + B: lean the camera back",
            "R + SELECT: first person",
            "R + START: fly over the map",
        ),
        footer1="pokeldn",
        default_flag_id=SAVE_LOADER_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Hold R and press B, SELECT or\n"
                "START to see KANTO in 3D!"),
        ),
    )),
    completed_message="Hold R, press B, SELECT or START.",
    mevent=build_kanto3d_script(),
)


GIFT_ROAMERS = "roamers"
ROAMERS_QUESTION = "Should wild POKéMON walk about\nwhere you can see them?"
ROAMERS_ON = "There they go! Touch one to\nbattle it."
ROAMERS_OFF = "They went back into hiding."
ROAMERS_GONE = "They are gone: the game was closed.\nSend them again to see them."


def build_roamers_script(**kwargs):
    """MOM asks; her YES or NO in VAR_RESULT is what roamers_mom reads [asm/rom/roamers.c]."""
    from pokeldn.frlg.gift import roamers_transfer
    field_script = build_switch_script(
        ROAMERS_QUESTION, native_script.callnative_at(roamers_transfer.CODE_ADDR), ROAMERS_ON, ROAMERS_OFF,
        ROAMERS_GONE, guard=(roamers_transfer.BASE, roamers_transfer.MAGIC[0]), slug="roamers")
    return build_mevent_npc_script(field_script=field_script, **_at_mom(kwargs))


GIFT_MINECRAFT = "minecraft"
MINECRAFT_QUESTION = "Do you want to mine and build\nall over KANTO?"
MINECRAFT_ON = "Press R on the map. And please,\nleave the house standing!"
MINECRAFT_OFF = "Everything is back as it was."
MINECRAFT_GONE = "The blocks are gone: the game was\nclosed. Send them again to build."


def build_minecraft_script(**kwargs):
    """MOM asks; her YES or NO in VAR_RESULT is what mc_mom reads [asm/rom/minecraft.c]."""
    from pokeldn.frlg.gift import minecraft_transfer
    field_script = build_switch_script(
        MINECRAFT_QUESTION, native_script.callnative_at(minecraft_transfer.CODE_ADDR), MINECRAFT_ON, MINECRAFT_OFF,
        MINECRAFT_GONE, guard=(minecraft_transfer.BASE, minecraft_transfer.MAGIC[0]), slug="minecraft")
    return build_mevent_npc_script(field_script=field_script, **_at_mom(kwargs))


# 24-byte THUMB guard stub: branches to asm/doom-launch.s (ARM, 0x089DA400) if the word after its first
# is "DOOM", or returns: the ROM copy is the cartridge's again once the game has been closed.
DOOM_GUARD_STUB = bytes.fromhex("03480168034a914201d104380047704704a49d08444f4f4d")
DOOM_QUESTION = "Play DOOM? The game restarts, and\nunsaved progress is lost."
DOOM_GONE = "DOOM is gone: the game was closed.\nSend it again to play."


def doom_field_script(otherwise=None):
    """The question and what YES runs; `otherwise` as in build_ask_script."""
    launch = native_script.stage(DOOM_GUARD_STUB) + native_script.callnative_at(native_script.SCRATCH)
    return build_ask_script(DOOM_QUESTION, launch, DOOM_GONE, otherwise=otherwise, slug="doom")


def build_doom_script(**kwargs):
    """MOM asks, then restarts the console into DOOM [doom_transfer.py]."""
    return build_mevent_npc_script(field_script=doom_field_script(), **_at_mom(kwargs))


# The same stub for the program at 0x08800000 itself [asm/rom/linux/core.s], whose tag is "LINX"; the address is the tag's.
LINUX_GUARD_STUB = DOOM_GUARD_STUB[:16] + (0x08800004).to_bytes(4, "little") + b"LINX"
LINUX_QUESTION = "Start Linux? The game stops, and\nunsaved progress is lost."
LINUX_GONE = "Linux is gone: the game was closed.\nSend it again to use it."


def linux_field_script(otherwise=None):
    """The question and what YES runs; `otherwise` as in build_ask_script."""
    launch = native_script.stage(LINUX_GUARD_STUB) + native_script.callnative_at(native_script.SCRATCH)
    return build_ask_script(LINUX_QUESTION, launch, LINUX_GONE, otherwise=otherwise, slug="linux")


def build_linux_script(**kwargs):
    """MOM asks, then the console runs Linux in place of the game [linux_transfer.py]."""
    return build_mevent_npc_script(field_script=linux_field_script(), **_at_mom(kwargs))


GIFT_RNG_SHINY_HUNT = "rng-shiny-hunt"
RNG_SHINY_HUNT_FLAG_ID = 1012

# Stages 80 bytes of THUMB with `setptr` and runs them with `callnative`, so the search runs on the
# console at the encounter [docs/frlg_rng.md]. Ditto at 50: shininess shows as the battle starts.
RNG_SHINY_HUNT_SPECIES = 132
RNG_SHINY_HUNT_LEVEL = 50


def build_rng_shiny_hunt_script(build=None, **kwargs):
    return build_mevent_npc_script(
        field_script=native_script.build_shiny_hunt_script(
            RNG_SHINY_HUNT_SPECIES, RNG_SHINY_HUNT_LEVEL, build=build), **_at_mom(kwargs))


RNG_SHINY_HUNT_GIFT = WonderGift(
    slug=GIFT_RNG_SHINY_HUNT,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A POKEMON that shines",
        body=(
            "Your MOM knows where a rare",
            "POKEMON is. Talk to her and",
            "fight what turns up. Talk",
            "again for another.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_SHINY_HUNT_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN has\n"
                "found something that shines."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_shiny_hunt_script(),
)
RNG_SHINY_HUNT_GIFT = _per_build(RNG_SHINY_HUNT_GIFT,
                                 lambda build: build_rng_shiny_hunt_script(build=build))


GIFT_RNG_MON_HUNT = "rng-mon-hunt"
RNG_MON_HUNT_FLAG_ID = 1019

# asm/field/mon-seek.s tests all four draws, so nature and IV floors cost only search
# [native_script.search_cost]. Jolly with a SPEED floor crosses the IV word seam; a level 5 Magikarp
# is easy to catch for the party-dump check [docs/frlg_rng.md].
RNG_MON_HUNT_SPECIES = 129              # SPECIES_MAGIKARP
RNG_MON_HUNT_LEVEL = 5
RNG_MON_HUNT_NATURE = 13                # NATURE_JOLLY [rng_countdown.NATURE_NAMES]
RNG_MON_HUNT_SPEED_FLOOR = 20
RNG_MON_HUNT_CRITERIA = native_script.MonCriteria(
    natures=(RNG_MON_HUNT_NATURE,),
    iv_minimums=(0, 0, 0, RNG_MON_HUNT_SPEED_FLOOR, 0, 0))


def build_rng_mon_hunt_script(criteria=None, *, species=None, level=None, cap=None,
                              max_freeze_frames=native_script.MAX_FREEZE_FRAMES, build=None,
                              **kwargs):
    return build_mevent_npc_script(
        field_script=native_script.build_mon_hunt_script(
            RNG_MON_HUNT_SPECIES if species is None else species,
            RNG_MON_HUNT_LEVEL if level is None else level,
            criteria=RNG_MON_HUNT_CRITERIA if criteria is None else criteria,
            cap=cap, max_freeze_frames=max_freeze_frames, build=build), **_at_mom(kwargs))


def build_rng_mon_hunt_gift(criteria=None, *, species=None, level=None, cap=None,
                            max_freeze_frames=native_script.MAX_FREEZE_FRAMES, **kwargs):
    """-> the card with a search composed from the command line; same slug, flagId and card, only
    the stub's two parameter words differ."""
    def script(build):
        return build_rng_mon_hunt_script(criteria, species=species, level=level, cap=cap,
                                         max_freeze_frames=max_freeze_frames, build=build,
                                         **kwargs)
    return _per_build(dataclasses.replace(RNG_MON_HUNT_GIFT, mevent=script(None)), script)


RNG_MON_HUNT_GIFT = WonderGift(
    slug=GIFT_RNG_MON_HUNT,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A POKEMON to order",
        body=(
            "Your MOM knows of a POKEMON",
            "that shines and is quick with",
            "it. Talk to her, then CATCH",
            "what turns up.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_MON_HUNT_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN has\n"
                "found something choosy."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_mon_hunt_script(),
)
RNG_MON_HUNT_GIFT = _per_build(RNG_MON_HUNT_GIFT,
                               lambda build: build_rng_mon_hunt_script(build=build))


GIFT_RNG_MON_HUNT_FAR = "rng-mon-hunt-far"
RNG_MON_HUNT_FAR_FLAG_ID = 1000

# The search lives in the body behind a 36-byte trampoline: a RAM script runs in place
# [GetRamScript, decomp:src/script.c:514]. The stub sums 559 filler bytes first, so an ordinary
# Magikarp means the tail did not arrive [docs/frlg_rng.md].
RNG_MON_HUNT_FAR_FILLER = "the far end of the body, summed before the search will run"


def build_rng_mon_hunt_far_script(criteria=None, *, species=None, level=None, cap=None,
                                  max_freeze_frames=native_script.MAX_FREEZE_FRAMES,
                                  payload_bytes=None, build=None, **kwargs):
    return build_mevent_npc_script(
        field_script=native_script.build_mon_hunt_far_script(
            RNG_MON_HUNT_SPECIES if species is None else species,
            RNG_MON_HUNT_LEVEL if level is None else level,
            criteria=RNG_MON_HUNT_CRITERIA if criteria is None else criteria,
            cap=cap, max_freeze_frames=max_freeze_frames,
            payload_bytes=payload_bytes, build=build), **_at_mom(kwargs))


def build_rng_mon_hunt_far_gift(criteria=None, *, species=None, level=None, cap=None,
                                max_freeze_frames=native_script.MAX_FREEZE_FRAMES,
                                payload_bytes=None, **kwargs):
    """-> the body-hosted search card; `payload_bytes` shortens the payload to bisect a partial
    delivery."""
    def script(build):
        return build_rng_mon_hunt_far_script(
            criteria, species=species, level=level, cap=cap,
            max_freeze_frames=max_freeze_frames, payload_bytes=payload_bytes, build=build,
            **kwargs)
    return _per_build(dataclasses.replace(RNG_MON_HUNT_FAR_GIFT, mevent=script(None)), script)


RNG_MON_HUNT_FAR_GIFT = WonderGift(
    slug=GIFT_RNG_MON_HUNT_FAR,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A POKEMON to order",
        body=(
            "Your MOM knows of a POKEMON",
            "that shines and is quick with",
            "it. Talk to her, then CATCH",
            "what turns up.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_MON_HUNT_FAR_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN has\n"
                "found something choosy."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_mon_hunt_far_script(),
)
RNG_MON_HUNT_FAR_GIFT = _per_build(RNG_MON_HUNT_FAR_GIFT,
                                   lambda build: build_rng_mon_hunt_far_script(build=build))


GIFT_RNG_MON_HUNT_BOTH = "rng-mon-hunt-both"
RNG_MON_HUNT_BOTH_FLAG_ID = 1001

# asm/field/mon-seek-both.s tests the IV floors at both placements, so a stray Random() between
# personality and IVs cannot fool it. The cap is 95% [native_script.BOTH_CONFIDENCE]: a miss costs
# one more A press [docs/frlg_rng.md].

def build_rng_mon_hunt_both_script(criteria=None, *, species=None, level=None, cap=None,
                                   max_freeze_frames=native_script.MAX_FREEZE_FRAMES,
                                   payload_bytes=None, build=None, **kwargs):
    return build_mevent_npc_script(
        field_script=native_script.build_mon_hunt_both_script(
            RNG_MON_HUNT_SPECIES if species is None else species,
            RNG_MON_HUNT_LEVEL if level is None else level,
            criteria=RNG_MON_HUNT_CRITERIA if criteria is None else criteria,
            cap=cap, max_freeze_frames=max_freeze_frames,
            payload_bytes=payload_bytes, build=build), **_at_mom(kwargs))


def build_rng_mon_hunt_both_gift(criteria=None, *, species=None, level=None, cap=None,
                                 max_freeze_frames=native_script.MAX_FREEZE_FRAMES,
                                 payload_bytes=None, **kwargs):
    """-> the card carrying the stray-draw-proof search, with whatever was asked for on the line."""
    def script(build):
        return build_rng_mon_hunt_both_script(
            criteria, species=species, level=level, cap=cap,
            max_freeze_frames=max_freeze_frames, payload_bytes=payload_bytes, build=build,
            **kwargs)
    return _per_build(dataclasses.replace(RNG_MON_HUNT_BOTH_GIFT, mevent=script(None)), script)


RNG_MON_HUNT_BOTH_GIFT = WonderGift(
    slug=GIFT_RNG_MON_HUNT_BOTH,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A POKEMON to order",
        body=(
            "Your MOM knows of a POKEMON",
            "that shines and is quick with",
            "it. Talk to her, then CATCH",
            "what turns up.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_MON_HUNT_BOTH_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN has\n"
                "found something choosy."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_mon_hunt_both_script(),
)
RNG_MON_HUNT_BOTH_GIFT = _per_build(RNG_MON_HUNT_BOTH_GIFT,
                                    lambda build: build_rng_mon_hunt_both_script(build=build))


GIFT_RNG_MON_HUNT_LOG = "rng-mon-hunt-log"
RNG_MON_HUNT_LOG_FLAG_ID = 1002

# The stub logs {marker, start, found, iterations, cap} at SaveBlock1 + 0x348C
# [native_script.decode_hunt_log, docs/frlg_rng.md].

def build_rng_mon_hunt_log_script(criteria=None, *, species=None, level=None, cap=None,
                                  max_freeze_frames=native_script.MAX_FREEZE_FRAMES,
                                  payload_bytes=None, build=None, **kwargs):
    return build_mevent_npc_script(
        field_script=native_script.build_mon_hunt_log_script(
            RNG_MON_HUNT_SPECIES if species is None else species,
            RNG_MON_HUNT_LEVEL if level is None else level,
            criteria=RNG_MON_HUNT_CRITERIA if criteria is None else criteria,
            cap=cap, max_freeze_frames=max_freeze_frames,
            payload_bytes=payload_bytes, build=build), **_at_mom(kwargs))


def build_rng_mon_hunt_log_gift(criteria=None, *, species=None, level=None, cap=None,
                                max_freeze_frames=native_script.MAX_FREEZE_FRAMES,
                                payload_bytes=None, **kwargs):
    """-> the card carrying the self-measuring search."""
    def script(build):
        return build_rng_mon_hunt_log_script(
            criteria, species=species, level=level, cap=cap,
            max_freeze_frames=max_freeze_frames, payload_bytes=payload_bytes, build=build,
            **kwargs)
    return _per_build(dataclasses.replace(RNG_MON_HUNT_LOG_GIFT, mevent=script(None)), script)


RNG_MON_HUNT_LOG_GIFT = WonderGift(
    slug=GIFT_RNG_MON_HUNT_LOG,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="A POKEMON to order",
        body=(
            "Your MOM knows of a POKEMON",
            "that shines and is quick with",
            "it. Talk to her, then CATCH",
            "what turns up.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_MON_HUNT_LOG_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "Someone in PALLET TOWN has\n"
                "found something choosy."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_mon_hunt_log_script(),
)
RNG_MON_HUNT_LOG_GIFT = _per_build(RNG_MON_HUNT_LOG_GIFT,
                                   lambda build: build_rng_mon_hunt_log_script(build=build))


GIFT_RNG_DRAW_COUNT = "rng-draw-count"
RNG_DRAW_COUNT_FLAG_ID = 1018

# Method 1 predicts a draw distance of 4; the stray draw [docs/frlg_rng.md] shows as 5 or 6.
RNG_DRAW_COUNT_SPECIES = 132
RNG_DRAW_COUNT_LEVEL = 50
RNG_DRAW_COUNT_PREDICTION = 4


def build_rng_draw_count_script(build=None, **kwargs):
    return build_mevent_npc_script(
        field_script=build_draw_count_script(species=RNG_DRAW_COUNT_SPECIES,
                                             level=RNG_DRAW_COUNT_LEVEL,
                                             address=builds.resolve(build).rng,
                                             var_address=builds.resolve(build).ewram.get("special_var_8000")),
        **_at_mom(kwargs))


RNG_DRAW_COUNT_GIFT = WonderGift(
    slug=GIFT_RNG_DRAW_COUNT,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY EVENT",
        subtitle="The man counts a POKEMON",
        body=(
            "Your MOM will read a number,",
            "make a POKEMON, and read it",
            "again. Write both down, then",
            "fight what turns up.",
        ),
        footer1="pokeldn",
        default_flag_id=RNG_DRAW_COUNT_FLAG_ID,
    ),
    intro_message=(
        "Thank you for using the MYSTERY\n"
        "GIFT System."),
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message(
                "A man in PALLET TOWN counts\n"
                "what it costs to make a POKEMON."),
        ),
    )),
    completed_message="Talk to your MOM at home.",
    mevent=build_rng_draw_count_script(),
)
RNG_DRAW_COUNT_GIFT = _per_build(RNG_DRAW_COUNT_GIFT,
                                 lambda build: build_rng_draw_count_script(build=build))


GIFT_BATTLE_COUNT = "battle-count-card"
BATTLE_COUNT_FLAG_ID = 1005
ITEM_POTION = 13
BATTLE_COUNT_PRIZE_WINS = 3
# The prize is gated on the first card-scoped slot var, not FLAG_MYSTERY_GIFT_DONE, so the card
# stays talkable under three wins.

# MysteryEventScript_BattleCard [decomp:data/mystery_event_msg.s:162] reads a counter through
# GetMysteryGiftCardStat. The console arms the counters only in a Union Room card exchange carrying
# its flag id: frlg_trade_host.py --card-flag-id [docs/frlg_gift.md].
def battle_count_gift(rules=FRLG_RULES):
    return WonderGift(
        slug=GIFT_BATTLE_COUNT,
        card=WonderCardSpec(
            icon_species=SPECIES_CLEFAIRY_MEVENT,
            # IncrementCardStat is a no-op for any other card type [decomp:src/mystery_gift.c:461].
            card_type=CARD_TYPE_LINK_STAT,
            title="BATTLE COUNT CARD",
            subtitle="Your record against holders",
            body=(
                "This CARD keeps track of your",
                "battles against TRAINERS who",
                "hold the same CARD.",
                "Win three for a prize!",
            ),
            footer1="pokeldn",
            default_flag_id=BATTLE_COUNT_FLAG_ID,
        ),
        intro_message="Thank you for using the MYSTERY\nGIFT System.",
        event=GiftSpec(repeatable=True),
        delivery=DeliveryPlan(delivery=(
            DeliveryStage(
                # gSpecialVar_Result selects the stat GetMysteryGiftCardStat reads
                # [decomp:src/field_specials.c:1957].
                SetVar(VAR_RESULT, GET_CARD_BATTLES_WON),
                ReadSpecial(VAR_0x8008, rules.special_card_stat),
            ),
            DeliveryStage(
                Message(
                    "Congratulations!\n"
                    "You have won a prize for winning\n"
                    "three battles!"),
                GiveItem(ITEM_POTION),
                SetVar(rules.slot_vars[0], 1),
                condition=AllOf((
                    VarEquals(VAR_0x8008, BATTLE_COUNT_PRIZE_WINS),
                    Not(VarEquals(rules.slot_vars[0], 1)),
                )),
            ),
            DeliveryStage(
                Message(
                    "Look for and battle TRAINERS who\n"
                    "have the same CARD as you."),
            ),
        )),
        completed_message="Look for and battle TRAINERS who\nhave the same CARD as you.",
    )


BATTLE_COUNT_GIFT = battle_count_gift()


GIFT_ALTERING_CAVE = "altering-cave"
ALTERING_CAVE_FLAG_ID = 1004

# VAR_ALTERING_CAVE_WILD_SET [decomp:include/constants/vars.h:71], read at the encounter:
# `i += alteringCaveId` picks one of NUM_ALTERING_CAVE_TABLES consecutive wild headers, and an id
# at or above the count is clamped to 0 [decomp:src/wild_encounter.c:192].
VAR_ALTERING_CAVE_WILD_SET = 0x4024
NUM_ALTERING_CAVE_TABLES = 9
# The official script wraps at 10, not at 9 [decomp:data/mystery_event_msg.s:328]: id 9 is one the
# reader clamps back to table 0, so a full cycle shows table 0 twice. Ported as it is written.
ALTERING_CAVE_WRAP = 10
SPECIES_ZUBAT = 41

# The whole official Altering Cave event [decomp:data/mystery_event_msg.s:325]; `end`, not `endram`,
# so each talk advances one set. The var is at SaveBlock1 + 0x1048 [docs/frlg_gift.md].
ALTERING_CAVE_GIFT = WonderGift(
    slug=GIFT_ALTERING_CAVE,
    card=WonderCardSpec(
        icon_species=SPECIES_ZUBAT,
        title="MYSTERY GIFT",
        subtitle="Rumors from ALTERING CAVE",
        body=(
            "Rare POKEMON are rumored to",
            "appear in ALTERING CAVE.",
            "Talk to the delivery man on the",
            "2nd floor of a POKEMON CENTER.",
        ),
        footer1="pokeldn",
        default_flag_id=ALTERING_CAVE_FLAG_ID,
    ),
    intro_message="Thank you for using the MYSTERY\nGIFT System.",
    event=GiftSpec(repeatable=True),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            AddVar(VAR_ALTERING_CAVE_WILD_SET, 1),
        ),
        DeliveryStage(
            SetVar(VAR_ALTERING_CAVE_WILD_SET, 0),
            condition=VarEquals(VAR_ALTERING_CAVE_WILD_SET, ALTERING_CAVE_WRAP),
        ),
        DeliveryStage(
            Message(
                "There are rumors of rare POKEMON\n"
                "in ALTERING CAVE."),
        ),
    )),
    completed_message="There are rumors of rare POKEMON\nin ALTERING CAVE.",
)


GIFT_MASTER_BALL = "master-ball"
MASTER_BALL_FLAG_ID = 1014

# A plain item delivery; it also takes the RAM script slot back from a bound script.
MASTER_BALL_GIFT = WonderGift(
    slug=GIFT_MASTER_BALL,
    card=WonderCardSpec(
        icon_species=SPECIES_CLEFAIRY_MEVENT,
        title="MYSTERY GIFT",
        subtitle="A replacement MASTER BALL",
        body=(
            "A MASTER BALL is on its way to",
            "replace the one you used.",
            "Talk to the delivery man on the",
            "2nd floor of a POKEMON CENTER.",
        ),
        footer1="pokeldn",
        default_flag_id=MASTER_BALL_FLAG_ID,
    ),
    intro_message="A MASTER BALL delivery has arrived!",
    event=GiftSpec(),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(
            Message("You received a MASTER BALL!"),
            GiveItem(wonder_card.ITEM_MASTER_BALL),
        ),
    )),
    completed_message="You already collected the MASTER BALL.",
)


# The JPAJ distribution eggs, ported from the bytes in GB-Link-Switch-LDN `web/js/gift/official.js`
# (github.com/GB-Link). Plain field scripts: one build serves all four cartridges.
SPECIES_EGG = 412
MOVE_WISH = 273
DISTRIBUTION_INTRO = "Thank you for using the MYSTERY\nGIFT System."

# (species, the egg's four moves; 0 empties a slot). Each list is one distribution's eggs, a payload
# per species in official.js; the console picks one here with `random`.
WISH_EGGS = (
    (113, (230, MOVE_WISH, 0, 0)),      # CHANSEY: SWEET_SCENT
    (96, (187, MOVE_WISH, 0, 0)),       # DROWZEE: BELLY_DRUM
    (102, (230, MOVE_WISH, 0, 0)),      # EXEGGCUTE: SWEET_SCENT
    (83, (281, MOVE_WISH, 0, 0)),       # FARFETCHD: YAWN
    (115, (281, MOVE_WISH, 0, 0)),      # KANGASKHAN: YAWN
    (108, (215, MOVE_WISH, 0, 0)),      # LICKITUNG: HEAL_BELL
)
POKEPARK_EGGS = (
    (344, (40, 43, 71, 227)),           # CACNEA: POISON_STING LEER ABSORB ENCORE
    (326, (145, 346, 0, 0)),            # CORPHISH: BUBBLE WATER_SPORT
    (351, (150, 253, 0, 0)),            # SPOINK: SPLASH UPROAR
    (311, (145, 300, 0, 0)),            # SURSKIT: BUBBLE MUD_SPORT
    (304, (64, 45, 116, 297)),          # TAILLOW: PECK GROWL FOCUS_ENERGY FEATHER_DANCE
    (370, (1, 253, 298, 0)),            # WHISMUR: POUND UPROAR TEETER_DANCE
    (360, (150, 204, 227, 321)),        # WYNAUT: SPLASH CHARM ENCORE TICKLE
    (222, (33, 300, 0, 0)),             # CORSOLA: TACKLE MUD_SPORT
    (174, (47, 204, 111, 321)),         # IGGLYBUFF: SING CHARM DEFENSE_CURL TICKLE
    (354, (45, 86, 300, 0)),            # MINUN: GROWL THUNDER_WAVE MUD_SPORT
    (172, (84, 204, 266, 0)),           # PICHU: THUNDER_SHOCK CHARM FOLLOW_ME
    (353, (45, 86, 346, 0)),            # PLUSLE: GROWL THUNDER_WAVE WATER_SPORT
    (54, (346, 10, 39, 300)),           # PSYDUCK: WATER_SPORT SCRATCH TAIL_WHIP MUD_SPORT
    (315, (45, 33, 39, 205)),           # SKITTY: GROWL TACKLE TAIL_WHIP ROLLOUT
    (308, (33, 253, 47, 0)),            # SPINDA: TACKLE UPROAR SING
)
PC_JAPAN_EGGS = (
    (69, (22, 298, 0, 0)),              # BELLSPROUT: VINE_WHIP TEETER_DANCE
    (52, (10, 45, 80, 0)),              # MEOWTH: SCRATCH GROWL PETAL_DANCE
    (43, (71, 73, 0, 0)),               # ODDISH: ABSORB LEECH_SEED
    (60, (145, 186, 0, 0)),             # POLIWAG: BUBBLE SWEET_KISS
)
def _egg_gift(slug, title, subtitle, eggs, flag_id):
    return WonderGift(
        slug=slug,
        card=WonderCardSpec(
            icon_species=SPECIES_EGG,
            title=title,
            subtitle=subtitle,
            body=("Go to the second floor of the POKéMON",
                  "CENTER and meet the delivery person in",
                  "green. Receive the POKéMON EGG and",
                  "then save the game!!"),
            footer1="Do not toss this Present Card",
            footer2="before receiving the POKéMON EGG!!",
            default_flag_id=flag_id,
        ),
        intro_message=DISTRIBUTION_INTRO,
        event=GiftSpec(),
        delivery=DeliveryPlan(delivery=(
            DeliveryStage(
                GiveRandomEgg(eggs, fateful_encounter=True,
                              failure_message="Oh, your party appears to be full.\n"
                                              "Please store a POKéMON on a PC."),
                Message("Please raise it with love and\nkindness."),
            ),
        )),
    )


WISH_EGG_GIFT = _egg_gift("wish-egg", "“WISH EGG”", "POKéMON CENTER NEW YORK", WISH_EGGS, 1005)
POKEPARK_EGG_GIFT = _egg_gift("pokepark-egg", "POKéMON EGG Present Card", "POKéPARK MARKET FANTASIA",
                              POKEPARK_EGGS, 1003)
PC_JAPAN_EGG_GIFT = _egg_gift("pc-japan-egg", "POKéMON EGG Present Card", "POKéMON CENTER JAPAN",
                              PC_JAPAN_EGGS, 1003)


GIFT_EVENT_POKEMON = "event-pokemon"
EVENT_POKEMON_FLAG_ID = 1010
# A WISHMKR Jirachi PKHeX made by the event's own PID/IV method (EncounterGift3, BACD_R): the card
# `--gift event-pokemon` sends when no `--event-pokemon NAME` asks PKHeX for a fresh one.
WISHMKR_JIRACHI_PK3 = bytes.fromhex(
    "b6d580654b4e0000c4c3ccbbbdc2c3ff00000202d1c3cdc2c7c5cc009f3d00009901aa009c0000000064000011015d00"
    "9c0000000a190a0000000000000000000000000000ff0521e979b42100000000000000000500190019000f0011000f00"
    "10000d00")


DEFAULT_EVENT_POKEMON = "WISHMKR Jirachi"


def build_event_pokemon_gift(pk3=WISHMKR_JIRACHI_PK3, *, name=DEFAULT_EVENT_POKEMON):
    """A distribution Pokemon as `givepokemon` [decomp:src/mystery_event_script.c:234]: the record
    goes into the party as it is, PID, IVs, OT and ribbons kept. Relative blob offsets, so one
    build serves every cartridge."""
    raw = bytearray(monmod.Mon.from_pk3(pk3).party_bytes())
    raw[85] = mevent_pokemon.MAIL_NONE
    script = mystery_event.MysteryEventScript()
    script.givepokemon(script.blob(mevent_pokemon.build_givepokemon_payload(bytes(raw)))).end()
    species = monmod.decode_mon(bytes(raw))["species"]
    return WonderGift(
        slug=GIFT_EVENT_POKEMON,
        card=WonderCardSpec(
            icon_species=species,
            title="EVENT POKéMON",
            subtitle=name.upper(),
            body=("A POKéMON from a past event has",
                  "been sent straight to your party.",
                  "With a full party, make room and",
                  "receive this card again."),
            footer1="pokeldn",
            default_flag_id=EVENT_POKEMON_FLAG_ID,
        ),
        intro_message=DISTRIBUTION_INTRO,
        event=GiftSpec(repeatable=True),
        delivery=DeliveryPlan(delivery=(
            DeliveryStage(Message("The POKéMON was sent straight to\nyour party, {PLAYER}.")),
        )),
        completed_message="The POKéMON was sent straight to\nyour party, {PLAYER}.",
        mevent=script.assemble(),
    )


EVENT_POKEMON_GIFT = build_event_pokemon_gift()


# GB-Link Team cards with no native code (GB-Link-Switch-LDN `cards/build.mjs`), ported to the composer.
DEX_STATE_VAR = 0x8008      # EnableNationalPokedex returns nothing; the var only receives r0

def national_dex_gift(rules=FRLG_RULES):
    return WonderGift(
        slug="national-dex",
        card=WonderCardSpec(
            icon_species=137,
            title="NATIONAL POKéDEX",
            subtitle="Every POKéMON, right away",
            body=("Upgrade your POKéDEX to the", "NATIONAL POKéDEX now. Visit", "the delivery man on the 2nd",
                  "floor of a POKéMON CENTER."),
            footer1="pokeldn",
            default_flag_id=1011,
        ),
        intro_message=DISTRIBUTION_INTRO,
        event=GiftSpec(),
        delivery=DeliveryPlan(delivery=(
            DeliveryStage(Exit(), condition=FlagSet(rules.flag_national_dex)),
            DeliveryStage(ReadSpecial(DEX_STATE_VAR, rules.special_enable_national_dex),
                          Message("Done! Your POKéDEX is now the\nNATIONAL POKéDEX.")),
        )),
        completed_message="Your POKéDEX is the\nNATIONAL POKéDEX!",
    )


NATIONAL_DEX_GIFT = national_dex_gift()

ITEM_LANSAT_BERRY, ITEM_STARF_BERRY, ITEM_ENIGMA_BERRY = 173, 174, 175
RARE_BERRIES_GIFT = WonderGift(
    slug="rare-berries",
    card=WonderCardSpec(
        icon_species=288,
        title="RARE BERRIES",
        subtitle="ENIGMA, LANSAT and STARF",
        body=("Three BERRIES that were only", "ever given out at events.", "Visit the delivery man on 2F",
              "of a POKéMON CENTER."),
        footer1="pokeldn",
        default_flag_id=1008,
    ),
    intro_message=DISTRIBUTION_INTRO,
    event=GiftSpec(),
    delivery=DeliveryPlan(delivery=tuple(DeliveryStage(GiveItem(item)) for item in
                                         (ITEM_ENIGMA_BERRY, ITEM_LANSAT_BERRY, ITEM_STARF_BERRY))),
)

# Bulbasaur, Charmander, Squirtle, Chikorita, Cyndaquil, Totodile, Treecko, Torchic, Mudkip; each egg
# keeps the moves `giveegg` gives it.
STARTERS = (1, 4, 7, 152, 155, 158, 277, 280, 283)
STARTER_EGG_GIFT = WonderGift(
    slug="starter-egg",
    card=WonderCardSpec(
        icon_species=SPECIES_EGG,
        title="STARTER EGG",
        subtitle="Which one will hatch?",
        body=("An EGG with one of the nine", "first partners inside. Visit", "the delivery man on the 2nd",
              "floor of a POKéMON CENTER."),
        footer1="pokeldn",
        default_flag_id=1009,
    ),
    intro_message=DISTRIBUTION_INTRO,
    event=GiftSpec(),
    delivery=DeliveryPlan(delivery=(
        DeliveryStage(GiveRandomEgg(tuple((species, ()) for species in STARTERS)),
                      Message("Take good care of it!")),
    )),
)


def _box_egg(slug, species, moves, line, flag_id):
    """A Pokemon Box Ruby & Sapphire bonus egg: internal species, its official moves [PKHeX
    EncountersWC3]."""
    return WonderGift(
        slug=slug,
        card=WonderCardSpec(icon_species=species, title="POKéMON EGG", subtitle="POKéMON BOX BONUS",
                            body=line, default_flag_id=flag_id),
        intro_message=DISTRIBUTION_INTRO,
        event=GiftSpec(),
        delivery=DeliveryPlan(delivery=(DeliveryStage(GiveEgg(species, moves=moves, fateful_encounter=True)),)),
    )


BOX_EGG_GIFTS = (
    _box_egg("box-swablu", 358, (64, 45, 206), ("An EGG of a SWABLU with FALSE SWIPE.",), 1008),
    _box_egg("box-zigzagoon", 288, (33, 45, 39, 245), ("An EGG of a ZIGZAGOON that knows", "EXTREMESPEED."),
             1009),
    _box_egg("box-skitty", 315, (45, 33, 39, 6), ("An EGG of a SKITTY with PAY DAY.",), 1010),
    _box_egg("surf-pichu", 172, (84, 204, 57), ("An EGG of a PICHU that knows SURF.",), 1006),
)

ITEM_RARE_CANDY = 68
RARE_CANDY_GIFT = WonderGift(
    slug="rare-candy",
    card=WonderCardSpec(icon_species=25, title="RARE CANDY", body=("Five RARE CANDIES for you.",),
                        default_flag_id=1005),
    intro_message=DISTRIBUTION_INTRO,
    event=GiftSpec(),
    delivery=DeliveryPlan(delivery=(DeliveryStage(GiveItem(ITEM_RARE_CANDY, 5)),)),
)


def gba_cards(rules=FRLG_RULES):
    """{slug: definition} of the Wonder Cards FireRed, LeafGreen and Emerald all offer, each to be
    compiled under `rules`."""
    return {gift.slug: gift for gift in (
        MASTER_BALL_GIFT, RARE_CANDY_GIFT, WISH_EGG_GIFT, POKEPARK_EGG_GIFT, PC_JAPAN_EGG_GIFT,
        STARTER_EGG_GIFT, RARE_BERRIES_GIFT, national_dex_gift(rules), battle_count_gift(rules),
        *BOX_EGG_GIFTS)}


__all__ = [
    "CELEBI_GIFT", "DIR_WEST", "GIFT_MEVENT_PROBE", "GIFT_PORYGON_TMS",
    "GIFT_VISITING_TRAINER",
    "GIFT_MEVENT_CELEBI", "MEVENT_CELEBI_GIFT", "MEVENT_CELEBI_FLAG_ID",
    "GIFT_MEVENT_NPC", "MEVENT_NPC_GIFT", "MEVENT_NPC_FLAG_ID",
    "GIFT_MASTER_BALL", "MASTER_BALL_GIFT", "MASTER_BALL_FLAG_ID",
    "GIFT_ALTERING_CAVE", "ALTERING_CAVE_GIFT", "ALTERING_CAVE_FLAG_ID",
    "WISH_EGG_GIFT", "POKEPARK_EGG_GIFT", "PC_JAPAN_EGG_GIFT", "GIFT_EVENT_POKEMON",
    "EVENT_POKEMON_GIFT", "NATIONAL_DEX_GIFT", "RARE_BERRIES_GIFT", "STARTER_EGG_GIFT", "STARTERS", "EVENT_POKEMON_FLAG_ID", "DEFAULT_EVENT_POKEMON", "build_event_pokemon_gift", "WISH_EGGS", "POKEPARK_EGGS", "PC_JAPAN_EGGS",
    "GIFT_BATTLE_COUNT", "BATTLE_COUNT_GIFT", "BATTLE_COUNT_FLAG_ID",
    "BATTLE_COUNT_PRIZE_WINS", "ITEM_POTION", "battle_count_gift", "national_dex_gift",
    "BOX_EGG_GIFTS", "RARE_CANDY_GIFT", "ITEM_RARE_CANDY", "gba_cards",
    "VAR_ALTERING_CAVE_WILD_SET", "NUM_ALTERING_CAVE_TABLES", "ALTERING_CAVE_WRAP",
    "GIFT_RNG_SHINY_DITTO", "RNG_SHINY_DITTO_GIFT", "RNG_SHINY_DITTO_FLAG_ID",
    "RNG_DITTO_SEED", "SPECIES_DITTO", "build_rng_shiny_ditto_script",
    "build_mevent_npc_script",
    "MEVENT_PROBE_GIFT", "MEVENT_PROBE_FLAG_ID", "MEVENT_PROBE_STATUS",
    "build_mevent_celebi_script",
    "build_mevent_probe_script",
    "GIFT_WORLDS_XP",
    "ITEM_TM29_PSYCHIC",
    "ITEM_TM46_THIEF", "LEGENDARY_BEAST_GIFT", "LEGENDARY_BEAST_GIFT_SHARE", "OBJ_EVENT_GFX_CLEFAIRY",
    "PORYGON_TM_GIFT", "PORYGON_TM_GIFT_FLAG_ID", "SPECIES_BALTOY",
    "SPECIES_PORYGON", "SUN_MOON_RALLY", "VAR_STARTER_MON",
    "WORLDS_XP_STATE_BATTLED", "WORLDS_XP_STATE_NEW", "WORLDS_XP_STATE_RECEIVED",
    "WORLDS_XP_STATE_VAR",
    "VISITING_TRAINER_GIFT", "VISITING_TRAINER_FLAG_ID",
    "WORLDS_XP_GIFT", "WORLDS_XP_GIFT_FLAG_ID",
]
