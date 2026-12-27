"""Application runtime for hosting one FRLG Mystery Gift distribution."""

import os
from dataclasses import replace

from pokeldn import progress
from pokeldn.frlg import config as configmod
from pokeldn.frlg.gift import game_data_log, gift_registry, mystery_gift_attempts, wonder_card, wonder_news
from pokeldn.frlg.link import host_session
from pokeldn.frlg.rom import buffer_script, builds, mystery_event
from pokeldn.frlg.text import charmap, easychat
from pokeldn.ldn import ldntrace
from pokeldn.frlg.link.host_app import HostApplication
from pokeldn.frlg.link.host_beacon import build_wonder_card_app_data, build_wonder_news_app_data
from pokeldn.frlg.gift.host_mystery_gift import (
    MG_CLOSE, MG_DONE, MG_GIFT, MG_START, HostMysteryGiftEngine,
    MysteryGiftTiming,
)
from pokeldn.ldn.host_pia import HostPeerProtocol
from pokeldn.frlg.link.linkplayer import HOST_NAME_PAD, LANGUAGE_JAPANESE
from pokeldn.frlg.gift.mg_server import (
    BUFFER_EXPECT_TRAINER_ID, SERVER_RESULT_NAMES, SVR_MSG_CARD_SENT, SVR_MSG_GIFT_SENT_1,
    SVR_MSG_NEWS_SENT, SVR_MSG_STAMP_SENT)
from pokeldn.ldn import show_done
from pokeldn.app import screen

MysteryGiftPayload = configmod.MysteryGiftPayload
MysteryGiftDistribution = configmod.MysteryGiftDistribution
MysteryGiftRunConfig = configmod.MysteryGiftRunConfig
WonderNewsPayload = configmod.WonderNewsPayload


def _reference_roms(app):
    """rom-checksum: the image each served build's sums are compared with."""
    plan = getattr(app, "plan", None)
    if plan is None or plan.per_build is None:
        return app.distribution.buffer_reference or "nothing"
    return ", ".join(f"{code}: {chosen.buffer_reference or 'nothing'}"
                     for code, chosen in plan.per_build.items() if not isinstance(chosen, str))


def _log_build_plan(app):
    """Which cartridges the run serves, and with what [config.plan_builds]."""
    plan = getattr(app, "plan", None)
    if plan is None or plan.per_build is None:
        app.info("Cartridge: these bytes carry no build address, so any console is served.")
        return
    for code, chosen in plan.per_build.items():
        app.info(f"Cartridge {code} ({builds.BUILDS[code].name}): "
                 + (f"REFUSED, {chosen}" if isinstance(chosen, str) else "its own bytes"))
    app.info("The console's game code picks one at SVR_COPY_GAME_DATA, before anything "
             "build-dependent is sent; any other code is refused with nothing sent.")


def _serves_japanese(app):
    """The Japanese cartridges list a Friend under other activity numbers than the rest
    (docs/frlg_rom_map.md, Japanese layout): the served builds decide, else the trainer language."""
    plan = getattr(app, "plan", None)
    if plan is not None and plan.build is not None:
        return plan.build.language == "japanese"
    served = {builds.BUILDS[code].language == "japanese" for code in (plan.codes if plan else ())}
    if len(served) == 1:
        return served.pop()
    return app.profile.to_link_player().language == LANGUAGE_JAPANESE


def _log_advertised_activity(app):
    menu = "Wonder News" if getattr(app, "ACTIVITY_NOUN", None) == "Wonder News" else "Wonder Cards"
    japanese = _serves_japanese(app)
    app.info(f"Advertising {menu} for {'Japanese' if japanese else 'non-Japanese'} cartridges. "
             f"On the Switch choose Mystery Gift -> {menu} -> Friend.")
    if not japanese:
        app.info("A Japanese cartridge lists this host only with --console-build BPRJ or BPGJ, "
                 "or --language japanese (in the app: Language, Japanese).")


class MysteryGiftHostApplication(HostApplication):
    SUCCESS_RESULTS = (SVR_MSG_CARD_SENT, SVR_MSG_STAMP_SENT, SVR_MSG_GIFT_SENT_1)
    ACTIVITY_NOUN = "Wonder Card"

    # What starts the gift [places.py]; the command line's --trigger replaces it.
    place = "person"

    def _placed(self, engine):
        """`engine` for `self.place`: an ordinary gift's server gets a session before its own."""
        from pokeldn.frlg.gift import places
        if self.place == places.PERSON:
            return engine
        if hasattr(engine.server, "place"):
            engine.server.place = self.place
        else:
            engine.server = places.PlacedGiftServer(
                self.place, engine.server, expect_console=getattr(self.config, "expect_console", None), log=self.log)
        return engine

    def _at(self, sentence):
        """`sentence` about Mom, about what stands in for her."""
        from pokeldn.frlg.gift import places
        return sentence if self.place == places.PERSON else f"{self.NAME} is loaded! Use {places.PLACES[self.place].where}."

    def __init__(self, config, *, distribution=None, plan=None, **kwargs):
        super().__init__(config, **kwargs)
        self.card = None
        self.ram_script = None
        self.distribution = None
        self.plan = None
        self._prepared_distribution = distribution
        self._prepared_plan = plan
        self._last_state = None
        self._result_logged = False

    def _build_payload(self):
        return self.config.payload.build()

    def _build_plan(self):
        """-> what each cartridge is sent [config.plan_builds]."""
        if self._prepared_plan is not None:
            return self._prepared_plan
        if self._prepared_distribution is not None:
            return configmod.BuildPlan(self._prepared_distribution, None)
        return configmod.plan_builds(
            self.config.payload, getattr(self.config, "console_build", "auto"),
            getattr(self.config, "console_version", None))

    def _build_distribution(self):
        return self._build_plan().distribution

    def _build_components(self):
        phy, keys = self._resolve_phy_and_keys()
        link_player = self.profile.to_link_player()
        self.plan = self._build_plan()
        self.distribution = self.plan.distribution if self.plan is not None else None
        self.card = getattr(self.distribution, "card", None)
        self.ram_script = getattr(self.distribution, "ram_script", None)
        timing = None
        overrides = {}
        if self.config.client_ready_idle_frames is not None:
            overrides["client_ready_idle_frames"] = self.config.client_ready_idle_frames
        if self.config.inter_block_gap_frames is not None:
            overrides["inter_block_gap_frames"] = self.config.inter_block_gap_frames
        if self.config.block_repeat is not None:
            overrides["block_repeat"] = self.config.block_repeat
        if self.config.ram_script_block_repeat is not None:
            overrides["ram_script_block_repeat"] = self.config.ram_script_block_repeat
        if overrides:
            timing = MysteryGiftTiming(**overrides)
        engine = self._placed(self._build_engine(link_player, timing))
        self.session = host_session.HostSession(engine=engine, log=self.log)
        inactive, active = self._build_app_data()
        self.tracer = (ldntrace.Tracer(self.ldn.capture_path, log=self.log)
                       if self.ldn.capture_path else None)
        self.network = self.transport_factory(
            app_data=inactive, password=self.ldn.password,
            nickname=self.profile.discovery_name, keys_path=keys,
            local_comm_id=self.ldn.local_comm_id,
            scene_id=self.options.scene_id,
            max_participants=self.options.max_participants,
            phyname=phy, channel=self.options.channel,
            skip_encryption=self.options.skip_encryption,
            accept_decrypted_ccmp=self.options.accept_decrypted_ccmp,
            tracer=self.tracer, log=self.log)
        self.peer = HostPeerProtocol(
            self.network, self.profile, self.session, active,
            native_nonce_sequence=self.options.native_nonce_sequence,
            session_response_first=self.options.session_response_first,
            protocol_tick_seconds=1.0 / self.options.protocol_tick_hz,
            tracer=self.tracer, log=self.log)
        self._last_state = self.session.activity.state
        return link_player

    def _build_engine(self, link_player, timing):
        return HostMysteryGiftEngine(
            distribution=self.distribution, link_player=link_player,
            trust_pia=self.config.trust_pia, timing=timing,
            expect_console=getattr(self.config, "expect_console", None),
            per_build=self.plan.per_build, log=self.log)

    def _build_app_data(self):
        """Which of the console's menus lists this host: only the activity byte differs."""
        return build_wonder_card_app_data(
            self.profile, self.session.rfu.host_session_id, japanese=_serves_japanese(self))

    def _log_identity(self, link_player):
        wire = link_player.pack(name_pad=HOST_NAME_PAD)
        payload = self.config.payload
        self.info(f"Host identity: OT={self.profile.name!r}, "
                  f"TID=0x{self.profile.tid:04x}, SID=0x{self.profile.sid:04x}")
        self.info("Host LinkPlayer display identity: "
                  f"name_bytes={wire[8:16].hex()} "
                  f"language={int.from_bytes(wire[26:28], 'little')}")
        self.info(f"RFU parent identity: raw={self.session.rfu.host_session_id.hex()} "
                  f"u16=0x{int.from_bytes(self.session.rfu.host_session_id, 'little'):04x}")
        details = ("imported gift file" if hasattr(payload, "file") else
                   gift_registry.GIFT_REGISTRY.describe(payload.gift))
        card_title = wonder_card.text_fields(self.card)[0]
        self.info(f"Gift: {payload.gift!r}; {details}; card title {card_title!r}; "
                  f"Wonder Card flagId {payload.flag_id} "
                  f"(receipt flag 0x{payload.receipt_flag:03x}), "
                  f"card {len(self.card)}B + RAM script {len(self.ram_script)}B")
        distribution = getattr(self, "distribution", None)
        if distribution is not None and distribution.has_trainer:
            trainer = distribution.trainer
            self.info(
                "Visiting trainer rides with this card: "
                f"{charmap.decode(trainer[4:12])[:5]!r} (facility class {trainer[1]}), "
                f"{len(trainer)}B -> battleTower.ereaderTrainer; the console battles it in the "
                "house on SEVEN ISLAND")
        if distribution is not None and distribution.has_mevent:
            self.info(
                "A Mystery Event script rides with this card: "
                f"{len(distribution.mevent)}B -> CLI_RUN_MEVENT_SCRIPT; "
                + mystery_event.describe(distribution.mevent))
            self.info("The console runs it at the Mystery Gift menu and answers with the script's "
                      "own status in MG_LINKID_RESPONSE; watch for the "
                      "'Mystery Event script status' line below.")
        if distribution is not None and distribution.is_gated:
            self.info("QUESTIONNAIRE GATE: nothing is sent unless the console is already holding "
                      + easychat.describe_words(distribution.questionnaire))
            self.info("A console that is not gets our refusal message and keeps everything it has. "
                      "Word ids are per-language outside the species and move groups, so the "
                      "phrase must have been read off this console first.")
        if self.config.client_ready_idle_frames is not None:
            self.info("Mystery Gift timing override: "
                      f"client_ready_idle_frames={self.config.client_ready_idle_frames}")
        if self.config.inter_block_gap_frames is not None:
            self.info("Mystery Gift timing override: "
                      f"inter_block_gap_frames={self.config.inter_block_gap_frames}")
        if self.config.block_repeat is not None:
            self.info("Mystery Gift timing override: "
                      f"block_repeat={self.config.block_repeat}")
        _log_build_plan(self)
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return ("Hosting Mystery Gift. On the Switch choose "
                "Mystery Gift -> Wonder Cards -> Friend.")

    def _screen_card(self):
        """-> (header, line, species) for the board's screen. The card's icon is a Gen-3 internal
        species, equal to the national number only up to 251 [wonder_card.py]."""
        icon = int.from_bytes(self.card[2:4], "little")
        species = icon if 1 <= icon <= 251 else None
        return "Mystery Gift", wonder_card.text_fields(self.card)[0].strip(), species

    def _show_screen(self):
        title, line, species = self._screen_card()
        screen.gift(title, line, species=species)

    def _rfu_ready_message(self):
        return ("RFU NI handshake complete; parent UNI and Mystery Gift "
                "LinkPlayer startup are active.")

    def _close_grace_message(self):
        return ("The console left LDN after confirming Mystery Gift close; "
                "finishing the host grace period.")

    def _completion_message(self):
        return "Mystery Gift close grace completed; host peer traffic stopped cleanly."

    def _log_activity_progress(self):
        engine = self.session.activity
        state = engine.state
        if state != self._last_state:
            self._last_state = state
            message = {
                MG_START: "LinkPlayer exchange complete; waiting for the console's gift client.",
                MG_GIFT: f"Sending the {self.ACTIVITY_NOUN} conversation.",
                MG_CLOSE: "Gift conversation finished; closing the RFU link.",
                MG_DONE: "Mystery Gift session complete.",
            }.get(state)
            if message:
                self.info(message)
        if engine.result is not None and not self._result_logged:
            self._result_logged = True
            self.info("Result: " + SERVER_RESULT_NAMES.get(
                engine.result, f"code {engine.result}"))

    def _success_message(self, result):
        distribution = getattr(self, "distribution", None)
        if distribution is not None and distribution.is_gated:
            return ("The console was holding the phrase, so the gift went out. A console that was "
                    "not would have read the refusal message and kept everything it has.")
        if distribution is not None and distribution.has_mevent:
            status = self.session.activity.server.mevent_status
            if status == mystery_event.STATUS_INCOMPATIBLE:
                return ("Mystery Event script returned status 3. For givepokemon, the party was "
                        "full, so no Pokemon was added. Make room in the party and retry.")
            if status != mystery_event.STATUS_SUCCESS:
                return (f"Mystery Event script returned status {status}; Pokemon delivery is "
                        "unconfirmed. Check the host log and the console's party.")
            return ("Mystery Event script ran on the console; it answered with status "
                    "2. The console saved by itself, so whatever the script wrote is now in "
                    "the save.")
        if result == SVR_MSG_GIFT_SENT_1:
            return ("Visiting trainer delivered. On the Switch, go to SEVEN ISLAND and talk to "
                    "the old woman in the house in town to battle it; the Wonder Card's own "
                    "message is with the delivery man in any Pokemon Center.")
        noun = "Stamp" if result == SVR_MSG_STAMP_SENT else "Wonder Card"
        return (f"{noun} delivered. On the Switch, talk to the delivery man "
                "on the second floor of any Pokemon Center to receive the gift.")

    def _save_received(self):
        """Nothing to save: the gift travels outward only."""

    def run(self):
        joined = super().run()
        engine = self.session.activity if self.session is not None else None
        self.delivery_succeeded = bool(
            engine is not None and engine.result in self.SUCCESS_RESULTS)
        if (self.delivery_succeeded and self.distribution is not None
                and self.distribution.has_mevent
                and engine.server.mevent_status != mystery_event.STATUS_SUCCESS):
            self.delivery_succeeded = False
        if self.delivery_succeeded:
            show_done("delivery")
            screen.delivered(self._screen_card()[1])
            screen.drain()
            print(self._success_message(engine.result))
            if self.place != "person":
                from pokeldn.frlg.gift import places
                print(f"Until the game is closed, {places.PLACES[self.place].where} starts it too.")
        elif (engine is not None and self.distribution is not None
              and self.distribution.has_mevent and engine.server.mevent_status is not None):
            print(self._success_message(engine.result))
        elif engine is not None and engine.result is not None:
            print("Session finished without delivering anything: "
                  + SERVER_RESULT_NAMES.get(engine.result, f"code {engine.result}"))
        if joined and self.config.attempt_log_dir:
            try:
                path, attempt = mystery_gift_attempts.append_attempt(
                    self.config.attempt_log_dir,
                    received_result=self.delivery_succeeded,
                    trainer=(engine.child_link_player if engine is not None else None))
                self.info(f"Attempt ledger: recorded attempt {attempt} in {path}")
            except OSError as exc:
                self.info(f"Attempt ledger write failed: {exc}")
        self._record_game_data(engine)
        return joined

    def _record_game_data(self, engine):
        """Keep what the console said about itself [pokeldn/frlg/gift/game_data_log.py]."""
        path = getattr(self.config, "game_data_log", None)
        data = getattr(getattr(engine, "server", None), "game_data", None)
        if not path or data is None:
            return
        try:
            previous = game_data_log.read(path) if os.path.exists(path) else ()
            capture = getattr(self.config.ldn, "capture_path", None)
            tag = os.path.splitext(os.path.basename(capture))[0] if capture else None
            _, entry = game_data_log.append(path, data, tag=tag)
        except OSError as exc:
            self.info(f"Game-data ledger write failed: {exc}")
            return
        self.info(f"Game-data ledger: session {len(previous) + 1} in {path}")
        earlier = [item for item in previous
                   if game_data_log.console_key(item) == game_data_log.console_key(entry)]
        if earlier:
            for line in game_data_log.changes(earlier[-1], entry):
                self.info(f"  since the last session: {line}")


class WonderNewsHostApplication(MysteryGiftHostApplication):
    """The Wonder News half of the Mystery Gift menu: the Wonder Card host with activity byte 22
    (the News screen lists nothing else) and the news server script (docs/frlg_gift.md)."""

    SUCCESS_RESULTS = (SVR_MSG_NEWS_SENT,)
    ACTIVITY_NOUN = "Wonder News"

    def _build_app_data(self):
        return build_wonder_news_app_data(
            self.profile, self.session.rfu.host_session_id, japanese=_serves_japanese(self))

    def _log_identity(self, link_player):
        wire = link_player.pack(name_pad=HOST_NAME_PAD)
        payload = self.config.payload
        news = self.distribution.news
        self.info(f"Host identity: OT={self.profile.name!r}, "
                  f"TID=0x{self.profile.tid:04x}, SID=0x{self.profile.sid:04x}")
        self.info("Host LinkPlayer display identity: "
                  f"name_bytes={wire[8:16].hex()} "
                  f"language={int.from_bytes(wire[26:28], 'little')}")
        self.info(f"RFU parent identity: raw={self.session.rfu.host_session_id.hex()} "
                  f"u16=0x{int.from_bytes(self.session.rfu.host_session_id, 'little'):04x}")
        name = payload.gift if hasattr(payload, "file") else payload.news
        description = "imported gift file" if hasattr(payload, "file") else payload.spec.description
        self.info(f"News: {name!r}; {description}; "
                  + wonder_news.describe(news) + f", {len(news)}B")
        self.info("A console that already holds these exact 444 bytes answers "
                  "MG_LINKID_RESPONSE with TRUE and keeps what it has; pass --news-id to make the "
                  "same text new again.")
        _log_build_plan(self)
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return ("Hosting Wonder News. On the Switch choose "
                "Mystery Gift -> Wonder News -> Friend.")

    def _screen_card(self):
        return "Wonder News", wonder_news.parse(self.distribution.news)["title"].strip(), None

    def _success_message(self, result):
        return ("Wonder News delivered. On the Switch it is under Mystery Gift -> Wonder News; "
                "the man in the house in CERULEAN CITY hands over a BERRY for it.")


class BufferScriptHostApplication(MysteryGiftHostApplication):
    """CLI_RUN_BUFFER_SCRIPT: the console executes native ARM code we hand it, reached from
    Wonder Cards -> Friend; only the server script differs from the Wonder Card host."""

    SUCCESS_RESULTS = (SVR_MSG_GIFT_SENT_1,)
    ACTIVITY_NOUN = "buffer script"

    def _log_identity(self, link_player):
        wire = link_player.pack(name_pad=HOST_NAME_PAD)
        payload = self.config.payload
        code = self.distribution.buffer_code
        self.info(f"Host identity: OT={self.profile.name!r}, "
                  f"TID=0x{self.profile.tid:04x}, SID=0x{self.profile.sid:04x}")
        self.info("Host LinkPlayer display identity: "
                  f"name_bytes={wire[8:16].hex()} "
                  f"language={int.from_bytes(wire[26:28], 'little')}")
        self.info(f"RFU parent identity: raw={self.session.rfu.host_session_id.hex()} "
                  f"u16=0x{int.from_bytes(self.session.rfu.host_session_id, 'little'):04x}")
        description = "imported console code" if hasattr(payload, "file") else payload.spec.description
        self.info(f"Buffer script: {payload.script!r}; {description}; "
                  f"{len(code)}B of ARM, {code.hex()}")
        self.info("The console copies it into gDecompressionBuffer and CALLS IT as "
                  "func(&param, gSaveBlock2Ptr, gSaveBlock1Ptr) "
                  "[decomp:src/mystery_gift_client.c:276]. No Wonder Card is sent and none is "
                  "replaced, so a console holding any card takes this path unprompted.")
        if payload.script == buffer_script.MEMORY_SCAN:
            asked = buffer_script.scan_parameters(code)
            frames = buffer_script.scan_call_count(
                asked["start"], asked["end"], asked["blocks"])
            self.info(
                f"Searching 0x{asked['start']:08X}..0x{asked['end']:08X} for "
                f"0x{asked['needle']:08X}, {asked['blocks']} blocks of "
                f"{buffer_script.SCAN_BLOCK_BYTES} bytes a frame. The payload returns 0 to be "
                "called again next frame [mystery_gift_client.c:277], so this takes about "
                f"{frames} frames, {frames / 60:.1f} s, with the link held open throughout; the "
                f"watchdog ends it after {asked['max_calls']}. The evidence line is 'scan:'.")
        if payload.script == buffer_script.ROM_CHECKSUM:
            asked = buffer_script.rom_checksum_parameters(code)
            frames = buffer_script.rom_checksum_call_count(
                asked["start"], asked["end"], asked["budget"])
            self.info(
                f"Checksumming 0x{asked['start']:08X}..0x{asked['end']:08X} in "
                f"{(asked['end'] - asked['start']) // asked['block']} blocks of "
                f"0x{asked['block']:X} bytes, {asked['budget']} chunks of "
                f"{buffer_script.ROM_CHECKSUM_CHUNK_BYTES} bytes a frame: about {frames} frames, "
                f"{frames / 60:.1f} s; the watchdog ends it after {asked['max_calls']}. The sums "
                f"are compared with {_reference_roms(self)}. The evidence line is "
                "'rom-checksum:'.")
        if payload.script == buffer_script.STRING_GATHER:
            asked = buffer_script.gather_parameters(code)
            self.info(
                f"Following {asked['count']} pointer(s) from 0x{asked['src']:08X}, "
                f"{asked['stride']} bytes apart, and sending back the STRINGS themselves rather "
                f"than a window around them - up to {asked['budget']} bytes of them, whole "
                "strings only. A string longer than "
                f"{asked['maxlen']} bytes means the pointer was not one. The evidence line is "
                "'gather:'.")
        if payload.script == buffer_script.CREATE_MON:
            asked = buffer_script.create_mon_parameters(code)
            self.info(
                (f"CALLING 0x{asked['function']:08X} with EIGHT arguments - four in r0..r3 and "
                 "FOUR ON THE STACK, which no payload here has passed before - to build species "
                 f"{asked['species']} at level {asked['level']}"
                 if asked["function"] else
                 "Calling nothing: this checks the send path and the answer's shape with the ROM "
                 "left out of it")
                + (f", IVs all {asked['fixed_iv']}"
                   if asked["fixed_iv"] < buffer_script.USE_RANDOM_IVS else ", IVs rolled")
                + (f", personality 0x{asked['fixed_personality']:08X}"
                   if asked["has_fixed_personality"] else ", personality rolled")
                + ". The 100 bytes are built INSIDE OUR OWN IMAGE"
                + (" and then NOTHING: this is the DRY RUN of the party append. It computes "
                   "the slot from gSaveBlock1Ptr and reads back what is there, with the two "
                   "stores that would change the save left out"
                   if asked["party_append"] == buffer_script.PARTY_APPEND_DRY_RUN else
                   " and then APPENDED TO THE PLAYER'S PARTY at playerParty[playerPartyCount], "
                   "which WRITES THEIR LIVE SAVE and reaches flash when the console saves; the "
                   "slot is the first FREE one, so no Pokemon can be overwritten"
                   if asked["party_append"] else
                   f" and then copied to 0x{asked['destination']:08X}, which WRITES THE CONSOLE'S "
                   "LIVE MEMORY" if asked["destination"] else
                   ", so nothing on the console is written")
                + ". The evidence line is 'create-mon:'.")
        if payload.script == buffer_script.RNG_TRACE:
            asked = buffer_script.trace_parameters(code)
            self.info(
                f"Sampling 0x{asked['address']:08X} once a frame, {asked['samples']} times "
                f"(~{asked['samples'] / 60:.1f} s), "
                + (f"CALLING 0x{asked['function']:08X} between the two reads of each sample - the "
                   "LCG recurrence between them is the proof that the address is gRngValue and "
                   "that our ARM code called the console's THUMB ROM and came back"
                   if asked["function"] else "calling nothing")
                + ". The evidence line is 'rng-trace:'.")
        expect = payload.expect
        self.info("The evidence line is 'Buffer script status:'. Expecting "
                  + ("the trainer id the console's own game data carried"
                     if expect == BUFFER_EXPECT_TRAINER_ID else
                     "any answer at all" if expect is None else f"0x{int(expect):08X}"))
        _log_build_plan(self)
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return ("Hosting a buffer script. On the Switch choose "
                "Mystery Gift -> Wonder Cards -> Friend.")

    def _screen_card(self):
        return "Mystery Gift", self.config.payload.script, None

    def run(self):
        joined = super().run()
        self._write_dump()
        return joined

    def _write_dump(self):
        engine = self.session.activity if self.session is not None else None
        dump = getattr(getattr(engine, "server", None), "buffer_dump", None)
        if not dump:
            return
        path = getattr(self.config.payload, "dump_file", None)
        if path is None:
            return
        try:
            with open(path, "wb") as handle:
                handle.write(dump)
        except OSError as exc:
            self.info(f"could not write the dump to {path}: {exc}")
            return
        print(f"wrote {len(dump)} bytes of console memory to {path}")

    def _success_message(self, result):
        engine = self.session.activity if self.session is not None else None
        status = getattr(getattr(engine, "server", None), "buffer_status", None)
        return ("NATIVE CODE RAN ON THE CONSOLE. It returned "
                + (f"0x{status:08X}" if status is not None else "an answer")
                + ", which matched. The console printed our message and saved.")


class RomTransferHostApplication(MysteryGiftHostApplication):
    """Write a ROM image into the console's ROM copy and boot it [rom_transfer.py]: no card is sent
    and the save is not touched."""

    ACTIVITY_NOUN = "ROM transfer"

    def __init__(self, config, *, image, live, back=None, boot=True, base=None, patch_librfu=True, **kwargs):
        super().__init__(config, **kwargs)
        self.back = back
        self.image, self.live, self.boot, self.base = image, live, boot, base
        self.patch_librfu = patch_librfu
        self._shown = -1

    def _build_plan(self):
        return None

    def _progress(self, done, total):
        progress.show(done, total, "Writing the ROM", "items")
        if done // 16 == self._shown and done < total:
            return
        self._shown = done // 16
        print(f"[rom] {done} of {total} blocks", flush=True)

    def _build_engine(self, link_player, timing):
        from pokeldn.frlg.gift import rom_transfer
        server = rom_transfer.RomTransferServer(
            self.image, live=self.live, back=self.back, boot=self.boot, base=self.base, patch_librfu=self.patch_librfu,
            progress=self._progress, log=self.log,
            expect_console=getattr(self.config, "expect_console", None))
        return HostMysteryGiftEngine(server=server, link_player=link_player,
                                     trust_pia=self.config.trust_pia, timing=timing, log=self.log)

    def _log_identity(self, link_player):
        self.info(f"ROM transfer: {len(self.image)} bytes into the console's ROM copy, "
                  + ("then a soft reset into it." if self.boot else "with no boot."))
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return "Hosting a ROM transfer. On the Switch choose Mystery Gift -> Wonder Cards -> Friend."

    def _screen_card(self):
        return "Mystery Gift", "ROM transfer", None

    def run(self):
        HostApplication.run(self)
        engine = self.session.activity if self.session is not None else None
        outcome = getattr(getattr(engine, "server", None), "outcome", None)
        self.delivery_succeeded = outcome in ("booted", "written")
        print({"booted": "Boot sent: the console restarts into the new ROM.",
               "written": "Every block is written and checked; nothing was booted.",
               "not-written": "Not booted: a block did not write. Starting again goes on from the "
                              "blocks already there, until the game is relaunched.",
               "refused": "Nothing was written: see the log for why."}.get(
            outcome, "The link dropped. Starting again goes on from the blocks already written, "
                     "until the game is relaunched."
                     + (" On an error screen, press A to get back to the title."
                        if getattr(getattr(engine, "server", None), "comes_back", False) else "")))
        return self.delivery_succeeded


class BadAppleHostApplication(MysteryGiftHostApplication):
    """Stream a Bad Apple!! ROM-tail payload to 0x08F40000 and bind Mom's RAM script in one session."""

    ACTIVITY_NOUN = "Bad Apple transfer"
    NAME = "Bad Apple!!"

    def __init__(self, config, *, payload, **kwargs):
        super().__init__(config, **kwargs)
        self.payload = payload

    def _build_plan(self):
        return None

    def _progress(self, done, total):
        progress.show(done, total, "Writing Bad Apple!!", "items")
        print(f"[bad-apple] {done} of {total} blocks", flush=True)

    def _build_engine(self, link_player, timing):
        from pokeldn.frlg.gift import bad_apple_transfer
        server = bad_apple_transfer.BadAppleTransferServer(
            self.payload, progress=self._progress, log=self.log,
            expect_console=getattr(self.config, "expect_console", None))
        return HostMysteryGiftEngine(server=server, link_player=link_player,
                                     trust_pia=self.config.trust_pia, timing=timing, log=self.log)

    def _log_identity(self, link_player):
        blocks = len(self.payload) // 0x1000
        self.info(f"Bad Apple!!: {len(self.payload)} bytes ({blocks} blocks) into 0x08F40000; trigger: {self.place}.")
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return "Hosting Bad Apple!!. On the Switch choose Mystery Gift -> Wonder Cards -> Friend."

    def _screen_card(self):
        return "Mystery Gift", "Bad Apple!!", None

    def run(self):
        HostApplication.run(self)
        engine = self.session.activity if self.session is not None else None
        outcome = getattr(getattr(engine, "server", None), "outcome", None)
        self.delivery_succeeded = outcome == "ready"
        print({"ready": self._at("Bad Apple!! is loaded and Mom is bound. Talk to MOM in Pallet Town!"),
               "not-written": "Bad Apple!! could not be written. Starting again resumes from "
                              "blocks already on the console.",
               "refused": "Nothing was written: see the log for why."}.get(
            outcome, "The link dropped. Starting again resumes from blocks already written."))
        return self.delivery_succeeded


class DoomHostApplication(MysteryGiftHostApplication):
    """Stream DOOM into ROM the game does not use and make a place start it [doom_transfer.py]."""

    ACTIVITY_NOUN = "DOOM transfer"
    NAME = "DOOM"
    READY = "DOOM is loaded and Mom is bound. Talk to MOM in Pallet Town to play!"
    place = "console"
    # Linux and Emerald went to a retail Switch with these [docs/frlg_gift.md, docs/rse_switch_build.md]; a card's pacing
    # takes 2.3 times as long. The stream waits for the console's decoding by itself [rom_transfer.lz_messages].
    GAP_FRAMES, BLOCK_REPEAT = 8, 1

    def __init__(self, config, *, image, **kwargs):
        super().__init__(config, **kwargs)
        self.image = image
        self._shown = -1

    def _build_plan(self):
        return None

    def _progress(self, done, total):
        progress.show(done, total, f"Writing {self.NAME}", "items")
        if done // 16 == self._shown and done < total:
            return
        self._shown = done // 16
        print(f"[{self.NAME.lower()}] {done} of {total} blocks", flush=True)

    @staticmethod
    def _server_class():
        from pokeldn.frlg.gift import doom_transfer
        return doom_transfer.DoomTransferServer

    def _build_engine(self, link_player, timing):
        gap, repeat = self.config.inter_block_gap_frames, self.config.block_repeat
        timing = replace(
            timing or MysteryGiftTiming(), inter_block_gap_frames=self.GAP_FRAMES if gap is None else gap,
            block_repeat=self.BLOCK_REPEAT if repeat is None else repeat)
        server = self._server_class()(
            self.image, progress=self._progress, log=self.log,
            expect_console=getattr(self.config, "expect_console", None))
        return HostMysteryGiftEngine(server=server, link_player=link_player,
                                     trust_pia=self.config.trust_pia, timing=timing, log=self.log)

    def _log_identity(self, link_player):
        self.info(f"{self.NAME}: {len(self.image)} bytes into 0x{0x08000000 + self._server_class().FIRST_BLOCK * 0x1000:08X}; trigger: {self.place}.")
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return f"Hosting {self.NAME}. On the Switch choose Mystery Gift -> Wonder Cards -> Friend."

    def _screen_card(self):
        return "Mystery Gift", self.NAME, None

    def run(self):
        HostApplication.run(self)
        engine = self.session.activity if self.session is not None else None
        outcome = getattr(getattr(engine, "server", None), "outcome", None)
        self.delivery_succeeded = outcome == "ready"
        print({"ready": self._at(self.READY),
               "not-written": f"{self.NAME} could not be written. Starting again resumes from "
                              "blocks already on the console.",
               "refused": "Nothing was written: see the log for why."}.get(
            outcome, "The link dropped. Starting again resumes from blocks already written."))
        return self.delivery_succeeded


class LinuxHostApplication(DoomHostApplication):
    """The same for Linux [linux_transfer.py]."""

    ACTIVITY_NOUN = "Linux transfer"
    NAME = "Linux"
    READY = "Linux is loaded and Mom is bound. Talk to MOM in Pallet Town to start it!"
    place = "pc"

    @staticmethod
    def _server_class():
        from pokeldn.frlg.gift import linux_transfer
        return linux_transfer.LinuxTransferServer


class Kanto3DHostApplication(MysteryGiftHostApplication):
    """Stream Kanto 3D to 0x08F40000, install its resident V-blank hook, and bind Mom. RoamersHostApplication sends
    another payload the same way."""

    ACTIVITY_NOUN = "Kanto 3D transfer"
    NAME, TAG = "Kanto 3D", "kanto3d"
    READY = ("Kanto 3D is loaded! In the field: R+B leans the camera, R+SELECT is first person "
             "(or talk to MOM), R+START flies.")

    @staticmethod
    def _server_class():
        from pokeldn.frlg.gift import kanto3d_transfer
        return kanto3d_transfer.Kanto3DTransferServer

    def __init__(self, config, *, payload, options=(), **kwargs):
        super().__init__(config, **kwargs)
        self.payload, self.mod_options = payload, options

    def _build_plan(self):
        return None

    def _progress(self, done, total):
        progress.show(done, total, f"Writing {self.NAME}", "items")
        print(f"[{self.TAG}] {done} of {total} blocks", flush=True)

    def _build_engine(self, link_player, timing):
        server = self._server_class()(
            self.payload, **({"options": self.mod_options} if self.mod_options else {}), progress=self._progress, log=self.log,
            expect_console=getattr(self.config, "expect_console", None))
        return HostMysteryGiftEngine(server=server, link_player=link_player,
                                     trust_pia=self.config.trust_pia, timing=timing, log=self.log)

    def _log_identity(self, link_player):
        blocks = (len(self.payload) + 0xFFF) // 0x1000
        self.info(f"{self.NAME}: {len(self.payload)} bytes ({blocks} blocks) into "
                  f"0x{0x08000000 + self._server_class().FIRST_BLOCK * 0x1000:08X} + resident hook + Mom trigger.")
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return f"Hosting {self.NAME}. On the Switch choose Mystery Gift -> Wonder Cards -> Friend."

    def _screen_card(self):
        return "Mystery Gift", self.NAME, None

    def run(self):
        HostApplication.run(self)
        engine = self.session.activity if self.session is not None else None
        outcome = getattr(getattr(engine, "server", None), "outcome", None)
        self.delivery_succeeded = outcome == "ready"
        print({"ready": self._at(self.READY),
               "not-written": f"{self.NAME} could not be written. Starting again resumes from "
                              "blocks already on the console.",
               "refused": "Nothing was written: see the log for why."}.get(
            outcome, "The link dropped. Starting again resumes from blocks already written."))
        return self.delivery_succeeded


class RoamersHostApplication(Kanto3DHostApplication):
    """Stream the roaming Pokemon to 0x08F80000, install their resident V-blank hook, and bind Mom."""

    ACTIVITY_NOUN = "roaming Pokemon transfer"
    NAME, TAG = "Roaming Pokemon", "roamers"
    READY = ("The wild Pokemon are out! Walk into one, or press A in front of it, to battle it. "
             "MOM calls them back or lets them out again.")

    @staticmethod
    def _server_class():
        from pokeldn.frlg.gift import roamers_transfer
        return roamers_transfer.RoamersTransferServer


class MinecraftHostApplication(Kanto3DHostApplication):
    """Stream Minecraft to 0x08F90000, install its resident V-blank hook, and bind Mom."""

    ACTIVITY_NOUN = "Minecraft transfer"
    NAME, TAG = "Minecraft", "minecraft"
    READY = ("Minecraft is loaded! On the map R brings out the hotbar: L/R choose a block, hold A to mine, B to place. "
             "MOM puts everything back or brings it out again.")

    @staticmethod
    def _server_class():
        from pokeldn.frlg.gift import minecraft_transfer
        return minecraft_transfer.MinecraftTransferServer


class ModHostApplication(Kanto3DHostApplication):
    """Send a small mod [pokeldn/frlg/mods], beside those the console already holds."""

    ACTIVITY_NOUN = "mod transfer"
    TAG = "mod"

    def __init__(self, config, *, mod, options=None, **kwargs):
        super().__init__(config, payload=mod.program, **kwargs)
        self.mod_options = options or {}
        self.mod, self.NAME, self.place = mod, mod.manifest.name, mod.manifest.place
        self.READY = f"{self.NAME} is on! Talk to MOM in Pallet Town to turn it off or on again."

    def _server_class(self):
        from pokeldn.frlg.mods import transfer
        return lambda _, **kwargs: transfer.server(self.mod, **kwargs)

    def _log_identity(self, link_player):
        self.info(f"{self.NAME} {self.mod.manifest.version}: {len(self.payload)} bytes; trigger: {self.place}.")
        if changed := [f"{o.label}: {o.show(o.read(self.mod_options[o.key]))}" for o in self.mod.manifest.options
                       if o.key in self.mod_options]:
            self.info("Options: " + ", ".join(changed) + ".")
        _log_advertised_activity(self)


class RomModHostApplication(DoomHostApplication):
    """Send a homebrew ROM kept as a mod, as DOOM is sent."""

    ACTIVITY_NOUN = "mod transfer"

    def __init__(self, config, *, mod, **kwargs):
        super().__init__(config, image=mod.program, **kwargs)
        self.mod_options = {}
        self.mod, self.NAME, self.place = mod, mod.manifest.name, mod.manifest.place
        self.READY = f"{self.NAME} is loaded! Talk to MOM in Pallet Town to start it."

    _server_class = ModHostApplication._server_class
    _log_identity = ModHostApplication._log_identity

    @property
    def payload(self):
        return self.image


class SaveTransferHostApplication(MysteryGiftHostApplication):
    """Save backup or restore over Wonder Cards -> Friend [save_transfer.py]: no card is sent and
    none is replaced. `backup` is where the backed-up .sav goes, `restore` the .sav to write."""

    ACTIVITY_NOUN = "save transfer"

    def __init__(self, config, *, backup=None, restore=None, resume_dir=None, emerald=False, rs=False, **kwargs):
        super().__init__(config, **kwargs)
        self.emerald = emerald
        self.rs = rs
        self.under_emerald = config.profile.version == "emerald"
        if (backup is None) == (restore is None):
            raise ValueError("a save session either backs up or restores")
        self.backup_path, self.restore_path, self.resume_dir = backup, restore, resume_dir
        self._shown = -1

    def _build_plan(self):
        return None

    def _progress(self, done, total):
        """One line per 8 KB or per sector, for a reader of the log (the app's progress bar)."""
        step = done // 8192 if self.backup_path else done
        if step == self._shown and done < total:
            return
        self._shown = step
        if self.backup_path:
            print(f"[save] backup {done // 1024} of {total // 1024} KB", flush=True)
        else:
            print(f"[save] restore {done} of {total} sectors", flush=True)

    def _build_engine(self, link_player, timing):
        from pokeldn.frlg.gift import save_transfer
        common = dict(expect_console=getattr(self.config, "expect_console", None),
                      under_emerald=self.under_emerald, progress=self._progress, log=self.log)
        if self.backup_path:
            server = save_transfer.SaveBackupServer(resume_dir=self.resume_dir, **common)
        else:
            with open(self.restore_path, "rb") as handle:
                server = save_transfer.SaveRestoreServer(handle.read(), emerald=self.emerald, rs=self.rs, **common)
        return HostMysteryGiftEngine(server=server, link_player=link_player,
                                     trust_pia=self.config.trust_pia, timing=timing, log=self.log)

    def _log_identity(self, link_player):
        self.info(f"Host identity: OT={self.profile.name!r}, "
                  f"TID=0x{self.profile.tid:04x}, SID=0x{self.profile.sid:04x}")
        if self.backup_path:
            self.info(f"Save backup: the console sends its whole 128 KB save; it goes to "
                      f"{self.backup_path}. The console's save is not changed.")
        elif self.emerald or self.rs:
            game = "Emerald" if self.emerald else "Ruby/Sapphire"
            self.info(f"{game} save: {self.restore_path} goes beside the console's newest save, every "
                      "sector is read back, and the game does not load it.")
        elif self.under_emerald:
            self.info(f"FireRed save: {self.restore_path} goes beside Emerald's save, every sector is read "
                      "back, then the console stores both. Do not save in Emerald afterwards: close the game.")
        else:
            self.info(f"Save restore: {self.restore_path} goes beside the console's newest save, "
                      "every sector is read back, then the game loads it and saves. Until then the "
                      "console keeps the save it had.")
        _log_advertised_activity(self)

    def _hosting_instructions(self):
        return ("Hosting a save " + ("backup" if self.backup_path else "restore")
                + ". On the Switch choose Mystery Gift -> Wonder Cards -> Friend.")

    def _screen_card(self):
        return "Mystery Gift", "Save backup" if self.backup_path else "Save restore", None

    def run(self):
        joined = HostApplication.run(self)
        engine = self.session.activity if self.session is not None else None
        server = getattr(engine, "server", None)
        outcome = getattr(server, "outcome", None)
        if self.backup_path and getattr(server, "save", None) is not None:
            from pokeldn.frlg.gift import save_transfer
            save_transfer.write_backup(self.backup_path, server)
            print(f"[save] wrote {self.backup_path}", flush=True)
        self.delivery_succeeded = outcome in ("backed-up", "restored", "written", "put-back")
        if outcome == "backed-up":
            show_done("backup")
            print("Save backed up. The console showed our message and kept its save as it was.")
        elif outcome == "backed-up-unsound":
            print("The whole chip came over, but neither of its two save copies is whole.")
        elif outcome == "restored":
            show_done("restore")
            print("Save restored. Let the console finish saving; CONTINUE then loads it.")
        elif outcome == "written":
            game = "Emerald" if self.emerald else "Ruby/Sapphire"
            print(f"{game} save written. Run the ROM transfer in this same launch or the next one.")
        elif outcome == "put-back":
            show_done("restore")
            print("The FireRed save is back on the console. Close the game now: FireRed loads it at the next launch.")
        elif outcome == "not-restored" and self.under_emerald:
            print("Not written. Do not save in Emerald: run this again, or close the game to keep the saves it had.")
        elif outcome == "not-restored":
            print("Not restored: the console keeps the save it had.")
        elif outcome == "refused":
            print("Nothing was read or written: see the log for why.")
        elif self.under_emerald and self.restore_path:
            print("The link dropped before the save was back. Do not save in Emerald: run this again, or close "
                  "the game to keep the saves it had.")
        elif self.backup_path and self.resume_dir:
            print("The link dropped before the backup was done. Start it again: it goes on from "
                  "where it stopped.")
        print(f"[save] outcome {outcome or 'lost'}", flush=True)
        self._record_game_data(engine)
        return joined
