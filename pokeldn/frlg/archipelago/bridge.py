"""Live LDN/IP host bridging FRLG RFU <-> Archipelago MultiServer WebSocket.

Supports:
  - Real Switch over ESP32 (--live)
  - Patched Ryubing emulator over local LAN (--over-ip)
  - Real Archipelago server (--server wss://...) or local MockAPServer (--mock-server)
"""

import sys
import threading
import time
import zlib

from pokeldn.frlg.archipelago import catalog
from pokeldn.frlg.archipelago.protocol import ArchipelagoEngine, GOAL_NAMES, QueuedItem
from pokeldn.frlg.archipelago.tracker import TrackerServer
from pokeldn.frlg.archipelago.ws_client import ArchipelagoClient, MockAPServer
from pokeldn.frlg.config import TrainerProfile
from pokeldn.frlg.link import host_session
from pokeldn.frlg.link.host_beacon import (
    BeaconInjector, NullBeaconInjector, build_union_room_app_data,
)
from pokeldn.host_support import resolve_keys
from pokeldn.ldn import transport
from pokeldn.ldn.host_pia import HostPeerProtocol
from pokeldn.ldn.ldn_mitm_host import IpHostTransport
from pokeldn.ldn.transport import board_radio

AP_DISCOVERY_NAME = "PKAP"


class ArchipelagoBridge:
    """Connects an ArchipelagoEngine (over LDN or IP) to an ArchipelagoClient (WebSocket)."""

    def __init__(self, *, server_url=None, slot_name="Player", password="",
                 death_link=False, mock_server=False, over_ip=None,
                 keys_path=None, phy="auto", channel=6, tick_hz=60.0,
                 local_comm_id=None, web_port=0, log=print):
        self.log = log
        self.info = getattr(log, "info", log)
        self.over_ip = over_ip
        self.keys_path = keys_path
        self.phy = phy
        self.channel = channel
        self.tick_hz = float(tick_hz)
        self.local_comm_id = local_comm_id
        self.web_port = int(web_port or 0)
        self.tracker = None
        self.event_log: list[str] = []

        self.mock = MockAPServer() if mock_server else None
        self.server_url = server_url
        self.slot_name = slot_name
        self.password = password
        self.death_link = death_link

        self.client = None
        self.engine = ArchipelagoEngine(
            on_checks=self._on_checks,
            on_death=self._on_console_death,
            on_goal=self._on_console_goal,
            log=log,
        )
        self._stop = False
        self.network = None
        self.injector = None
        self.session = None
        self.peer = None

    def _on_checks(self, location_ids):
        if self.client is not None:
            self.client.send_checks(location_ids)

    def _on_console_death(self):
        if self.client is not None:
            self.client.send_death()

    def _on_console_goal(self):
        if self.client is not None:
            self.client.send_goal()

    def _on_ap_connected(self, msg):
        slot_data = msg.get("slot_data") or {}
        seed_name = self.client.seed_name or str(slot_data.get("seed", ""))
        seed_hash = zlib.crc32(f"{seed_name}:{self.slot_name}".encode()) & 0xFFFFFFFF
        self.engine.set_ap_connected(True, seed_hash=seed_hash)
        if "goal" in slot_data:
            self.engine.set_goal_mode(int(slot_data["goal"]))
        if slot_data.get("death_link") and self.client is not None:
            self.client.death_link = True

    def handle_command(self, line):
        """Process an interactive terminal command (/status, /give, /death, /items, /checks, or AP chat)."""
        text = line.strip()
        if not text:
            return
        if text == "/status":
            rfu_st = self.session.rfu.state if self.session else "NONE"
            goal_str = "DONE" if self.engine.goal_reported else GOAL_NAMES.get(self.engine.goal_mode, str(self.engine.goal_mode))
            self.info(
                f"[AP] RFU={rfu_st} AP={'connected' if self.engine.ap_connected else 'offline'} "
                f"console_recv={self.engine.console_recv_idx}/{len(self.engine.received_items)} "
                f"checks={len(self.engine.checked_bits)}/{len(catalog.LOCATIONS)} "
                f"goal={goal_str}"
            )
        elif text == "/goal":
            goal_str = GOAL_NAMES.get(self.engine.goal_mode, str(self.engine.goal_mode))
            badges = sum(1 for b in range(8) if b in self.engine.checked_bits)
            self.info(f"[AP] Goal: {goal_str} ({'COMPLETE' if self.engine.goal_reported else 'in progress'}), badges={badges}/8")
        elif text == "/missing":
            missing = [loc for loc in catalog.LOCATIONS if loc.bit not in self.engine.checked_bits]
            self.info(f"[AP] {len(missing)} remaining check(s); next: " + ", ".join(loc.name for loc in missing[:10]))
        elif text == "/items":
            recv = self.engine.console_recv_idx or 0
            if not self.engine.received_items:
                self.info("[AP] No items received yet.")
                return
            for item in self.engine.received_items:
                mark = "DONE" if item.index < recv else "PENDING"
                self.info(f"  [{item.index}] ({mark}) {item.label}")
        elif text == "/checks":
            names = [
                catalog.LOCATIONS_BY_BIT[b].name
                for b in sorted(self.engine.checked_bits)
                if b in catalog.LOCATIONS_BY_BIT
            ]
            self.info(f"[AP] {len(names)}/{len(catalog.LOCATIONS)} check(s): " + ", ".join(names[-10:]))
        elif text.startswith("/give "):
            query = text[6:].strip().lower()
            matches = [it for it in catalog.ITEMS if query in it.name.lower()]
            if not matches:
                self.info(f"[AP] No catalog item matching '{query}'.")
                return
            item = matches[0]
            if self.mock is not None:
                self.mock.give_item(item.ap_id)
                self.info(f"[AP] MockAPServer sent: {item.name}")
            else:
                idx = len(self.engine.received_items)
                self.engine.push_received_item(QueuedItem.from_ap_id(idx, item.ap_id, sender="Host"))
                self.info(f"[AP] Queued directly for console: {item.name}")
        elif text.startswith("/toast "):
            msg = text[7:].strip()
            if msg:
                self.engine.queue_toast(msg)
                self._record_event(f"Toast -> console: {msg}")
                self.info(f"[AP] Queued in-game toast: {msg}")
        elif text.startswith("/death"):
            cause = text[6:].strip() or "Triggered from host"
            if self.mock is not None:
                self.mock.send_death_link(source="Host", cause=cause)
            else:
                self.engine.trigger_death_link()
            self.info(f"[AP] Triggered DeathLink ({cause}).")
        elif text == "/help":
            self.info("[AP] Commands: /status, /goal, /items, /checks, /missing, /give <item>, /toast <msg>, /death [cause], or AP chat / !hint ...")
        elif self.client is not None:
            self.client.send_say(text)

    def _start_stdin_loop(self):
        if not sys.stdin or not sys.stdin.isatty():
            return
        def _reader():
            self.info("[AP] Interactive commands ready (/status, /give <item>, /death, /items, /checks, !hint ...)")
            while not self._stop:
                try:
                    line = sys.stdin.readline()
                except Exception:
                    break
                if not line:
                    break
                self.handle_command(line)
        threading.Thread(target=_reader, name="ap-stdin", daemon=True).start()

    def _on_ap_items(self, items):
        self.engine.set_received_items(items)
        self.info(f"[AP] Received items list updated: {len(items)} item(s) total.")

    def _on_ap_death(self, source, cause):
        self.info(f"[AP] DeathLink received from {source}: {cause}")
        self.engine.trigger_death_link()

    def _record_event(self, text):
        self.event_log.append(text)
        if len(self.event_log) > 100:
            self.event_log = self.event_log[-100:]

    def _on_ap_print(self, text):
        self.info(f"[AP] {text}")
        self._record_event(text)
        if "[Hint]" in text and self.engine.hello_seen:
            self.engine.queue_toast(text.replace("[Hint]", "Hint:").strip()[:29])

    def _new_profile(self):
        return TrainerProfile(
            name=AP_DISCOVERY_NAME,
            tid=0xA901,
            sid=0x0001,
            language="english",
            version="firered",
        )

    def _build_session(self):
        self.session = host_session.HostSession(
            engine=self.engine,
            rfu_kwargs={"skip_parent_ni": True},
            log=self.log,
        )
        profile = self._new_profile()
        inactive, active = build_union_room_app_data(
            profile, self.session.rfu.host_session_id,
        )
        return profile, inactive, active

    def _send_pending(self, datagrams):
        for outbound in datagrams:
            self.network.send(outbound.data, outbound.destination)

    def stop(self):
        self._stop = True

    def run(self):
        if self.mock is not None:
            self.mock.start()
            url = self.mock.url
            self.info(f"[AP] Started local MockAPServer at {url}")
        else:
            url = self.server_url

        if url:
            self.client = ArchipelagoClient(
                url, self.slot_name, password=self.password, death_link=self.death_link,
                on_connected=self._on_ap_connected, on_items=self._on_ap_items,
                on_death=self._on_ap_death, on_print=self._on_ap_print, log=self.log,
            )
            self.client.start()

        profile, inactive, active = self._build_session()
        if self.over_ip:
            self.network = IpHostTransport(
                app_data=inactive, nickname=profile.discovery_name,
                local_comm_id=self.local_comm_id,
                max_participants=6,
                our_ip=None if self.over_ip == "auto" else self.over_ip,
                log=self.log,
            )
            self.injector = NullBeaconInjector(channel=self.channel, log=self.log)
        else:
            keys = resolve_keys(self.keys_path)
            phy = self.phy
            if phy == "auto" and not board_radio():
                phy = transport.find_ap_phy(log=self.log)
            self.network = transport.HostTransport(
                app_data=inactive, nickname=profile.discovery_name,
                keys_path=keys, local_comm_id=self.local_comm_id,
                phyname=phy, channel=self.channel, log=self.log,
            )
            factory = NullBeaconInjector if board_radio() else BeaconInjector
            self.injector = factory(channel=self.channel, log=self.log)

        self.peer = HostPeerProtocol(
            self.network, profile, self.session, active,
            native_nonce_sequence=True,
            session_response_first=True,
            protocol_tick_seconds=1.0 / self.tick_hz,
            log=self.log,
        )

        self.network.start(preflight=False)
        self.injector.start()
        if self.web_port > 0:
            self.tracker = TrackerServer(self, port=self.web_port)
            self.tracker.start()
            self.info(f"[AP] Live Web Tracker available at {self.tracker.url}")
        self._start_stdin_loop()
        self.info(
            f"[AP] Hosting RFU bridge '{AP_DISCOVERY_NAME}' "
            f"(pid=0x{int.from_bytes(self.session.rfu.host_session_id, 'little'):04X}). "
            "Waiting for Switch FRLG Archipelago mod..."
        )

        joined_once = False
        last_rfu_state = None
        try:
            while not self._stop:
                if self.network.participants and not joined_once:
                    joined_once = True
                    self.peer.on_participant_joined()
                    self.info("[AP] Console joined LDN host!")

                if joined_once and not self.network.participants:
                    self.info("[AP] Console left LDN; resetting session for reconnect.")
                    self.session.on_ldn_leave()
                    joined_once = False
                    last_rfu_state = None
                    self._reset_session()
                    continue

                for datagram, src_ip in self.network.recv():
                    events = self.peer.receive(datagram, src_ip)
                    self._send_pending(self.peer.drain())
                    if "connect" in events:
                        self.info("[AP] Console opened RFU link!")
                    if "child_ni_complete" in events or "child_ni_complete_no_parent_ni" in events:
                        self.info("[AP] Console CHILD_NI complete -> entering UNI!")
                    if "disconnect" in events:
                        self.info("[AP] Console sent RFU disconnect (waiting for LDN leave).")

                if self.session.rfu.state != last_rfu_state:
                    last_rfu_state = self.session.rfu.state
                    self.info(f"[AP] RFU state -> {last_rfu_state}")

                now = time.monotonic()
                self._send_pending(self.peer.tick(now))
                timeout = self.peer.next_deadline(now, 0.05)
                self.network.wait_readable(timeout)
        except KeyboardInterrupt:
            self.info("[AP] Stopping bridge.")
        finally:
            if self.tracker is not None:
                self.tracker.stop()
            self.injector.stop()
            self.network.stop()
            if self.client is not None:
                self.client.stop()
            if self.mock is not None:
                self.mock.stop()

    def _reset_session(self):
        """Rebuild HostSession + HostPeerProtocol so the console can reconnect seamlessly."""
        self.engine.hello_seen = False
        profile, inactive, active = self._build_session()
        if hasattr(self.network, "set_app_data"):
            self.network.set_app_data(inactive)
        self.peer = HostPeerProtocol(
            self.network, profile, self.session, active,
            native_nonce_sequence=True,
            session_response_first=True,
            protocol_tick_seconds=1.0 / self.tick_hz,
            log=self.log,
        )
