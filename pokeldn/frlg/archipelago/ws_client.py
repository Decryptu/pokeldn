"""Archipelago MultiServer WebSocket client + local MockAPServer for offline and emulator tests.

Speaks the standard Archipelago network protocol (JSON arrays over ws:// or wss://)
in a background thread so pokeldn's 60 Hz LDN host loop never blocks.
"""

import asyncio
import json
import ssl
import threading
import time
import uuid

import websockets

from pokeldn.frlg.archipelago import GAME_NAME, catalog
from pokeldn.frlg.archipelago.protocol import QueuedItem

CLIENT_GOAL = 30
AP_VERSION = {"major": 0, "minor": 6, "build": 0, "class": "Version"}


class ArchipelagoClient:
    """Thread-safe Archipelago MultiServer WebSocket client."""

    def __init__(self, server_url, slot_name, *, password="", death_link=False,
                 on_connected=None, on_items=None, on_death=None, on_print=None, log=print):
        self.server_url = self._normalize_url(server_url)
        self.slot_name = slot_name
        self.password = password
        self.death_link = bool(death_link)
        self.on_connected = on_connected or (lambda info: None)
        self.on_items = on_items or (lambda items: None)
        self.on_death = on_death or (lambda source, cause: None)
        self.on_print = on_print or (lambda text: None)
        self.log = log
        self.info = getattr(log, "info", log)

        self._loop = None
        self._thread = None
        self._ws = None
        self._stop = threading.Event()
        self._outbox = None
        self._items: list[QueuedItem] = []
        self._players: dict[int, str] = {}
        self.connected = False
        self.slot_id = 0
        self.team_id = 0
        self.seed_name = ""

    @staticmethod
    def _normalize_url(url):
        if not url.startswith(("ws://", "wss://")):
            return f"wss://{url}"
        return url

    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_thread, name="ap-ws", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._loop is not None and not self._loop.is_closed():
            if self._ws is not None:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
            if self._outbox is not None:
                self._loop.call_soon_threadsafe(self._outbox.put_nowait, None)
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def send_checks(self, location_ids):
        if not location_ids:
            return
        self._enqueue([{"cmd": "LocationChecks", "locations": list(location_ids)}])

    def send_goal(self):
        self._enqueue([{"cmd": "StatusUpdate", "status": CLIENT_GOAL}])

    def send_say(self, text):
        if text:
            self._enqueue([{"cmd": "Say", "text": str(text)}])

    def send_death(self, cause="Whited out in Kanto"):
        if not self.death_link:
            return
        self._enqueue([{
            "cmd": "Bounce",
            "tags": ["DeathLink"],
            "data": {"time": time.time(), "source": self.slot_name, "cause": cause},
        }])

    def _enqueue(self, packets):
        if self._loop is not None and self._outbox is not None:
            self._loop.call_soon_threadsafe(self._outbox.put_nowait, packets)

    def _run_thread(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._outbox = asyncio.Queue()
        try:
            self._loop.run_until_complete(self._connect_loop())
        except RuntimeError:
            pass
        finally:
            self._loop.close()

    async def _connect_loop(self):
        while not self._stop.is_set():
            try:
                ssl_ctx = ssl.create_default_context() if self.server_url.startswith("wss://") else None
                self.info(f"[AP] Connecting to {self.server_url} as {self.slot_name}...")
                async with websockets.connect(self.server_url, ssl=ssl_ctx, ping_interval=20) as ws:
                    self._ws = ws
                    sender = asyncio.create_task(self._sender_loop(ws))
                    try:
                        async for raw in ws:
                            if self._stop.is_set():
                                break
                            for msg in json.loads(raw):
                                await self._handle_message(ws, msg)
                    finally:
                        sender.cancel()
                        self.connected = False
                        self._ws = None
            except Exception as exc:
                self.connected = False
                if not self._stop.is_set():
                    self.info(f"[AP] Connection error: {exc} (retrying in 3s)")
                    await asyncio.sleep(3.0)

    async def _sender_loop(self, ws):
        while not self._stop.is_set():
            packets = await self._outbox.get()
            if packets is None:
                break
            await ws.send(json.dumps(packets))

    async def _handle_message(self, ws, msg):
        cmd = msg.get("cmd")
        if cmd == "RoomInfo":
            self.seed_name = msg.get("seed_name", "")
            tags = ["DeathLink"] if self.death_link else []
            await ws.send(json.dumps([{
                "cmd": "Connect",
                "password": self.password,
                "game": GAME_NAME,
                "name": self.slot_name,
                "uuid": str(uuid.uuid4()),
                "version": AP_VERSION,
                "items_handling": 0b111,
                "tags": tags,
            }]))
        elif cmd == "Connected":
            self.connected = True
            self.slot_id = msg.get("slot", 0)
            self.team_id = msg.get("team", 0)
            self._players = {
                p["slot"]: p.get("alias") or p.get("name") or f"P{p['slot']}"
                for p in msg.get("players", [])
            }
            self.info(f"[AP] Connected! Slot={self.slot_name} (#{self.slot_id}), seed={self.seed_name}")
            self.on_connected(msg)
        elif cmd == "ConnectionRefused":
            self.info(f"[AP] Connection refused: {msg.get('errors')}")
        elif cmd == "ReceivedItems":
            start_idx = msg.get("index", 0)
            if start_idx == 0:
                self._items = []
            for offset, net_item in enumerate(msg.get("items", [])):
                idx = start_idx + offset
                sender = self._players.get(net_item.get("player", 0), "")
                qitem = QueuedItem.from_ap_id(idx, net_item["item"], sender=sender)
                if idx == len(self._items):
                    self._items.append(qitem)
                elif idx < len(self._items):
                    self._items[idx] = qitem
            self.on_items(list(self._items))
        elif cmd == "Bounced":
            if "DeathLink" in msg.get("tags", []):
                data = msg.get("data", {})
                source = data.get("source", "?")
                if source != self.slot_name:
                    self.on_death(source, data.get("cause", ""))
        elif cmd == "PrintJSON":
            text = "".join(part.get("text", "") for part in msg.get("data", []))
            if text:
                self.on_print(text)


class MockAPServer:
    """In-process Archipelago WebSocket server for offline tests and local emulator runs.

    When the client checks any location, it immediately sends back a configured item
    (default: a cycling list of useful/progression items) so you can test the full
    console <-> RFU <-> pokeldn <-> WebSocket <-> AP loop locally.
    """

    def __init__(self, host="127.0.0.1", port=0, *, rewards=None, seed_name="LOCAL_TEST"):
        self.host = host
        self.port = port
        self.seed_name = seed_name
        self.rewards = list(rewards) if rewards is not None else [
            catalog.ITEMS_BY_NAME["Rare Candy x3"].ap_id,
            catalog.ITEMS_BY_NAME["Master Ball"].ap_id,
            catalog.ITEMS_BY_NAME["HM03 Surf"].ap_id,
            catalog.ITEMS_BY_NAME["Poke Dollars $5000"].ap_id,
            catalog.ITEMS_BY_NAME["Gift Eevee (Lv.25)"].ap_id,
        ]
        self.checked_locations: list[int] = []
        self.goal_reached = False
        self.deaths_received = 0
        self._loop = None
        self._thread = None
        self._server = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._sent_count = 0
        self._clients = set()

    def give_item(self, item_id, sender_slot=1):
        """Push an item immediately to all connected mock clients."""
        if self._loop is None or self._loop.is_closed():
            return
        idx = self._sent_count
        self._sent_count += 1
        payload = json.dumps([{
            "cmd": "ReceivedItems",
            "index": idx,
            "items": [{"item": int(item_id), "location": 0, "player": sender_slot, "flags": 1}],
        }])
        for ws in list(self._clients):
            asyncio.run_coroutine_threadsafe(ws.send(payload), self._loop)

    def send_death_link(self, source="MockServer", cause="Test DeathLink"):
        if self._loop is None or self._loop.is_closed():
            return
        payload = json.dumps([{
            "cmd": "Bounced",
            "tags": ["DeathLink"],
            "data": {"time": time.time(), "source": source, "cause": cause},
        }])
        for ws in list(self._clients):
            asyncio.run_coroutine_threadsafe(ws.send(payload), self._loop)

    @property
    def url(self):
        return f"ws://{self.host}:{self.port}"

    def start(self):
        self._thread = threading.Thread(target=self._run, name="mock-ap", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        async def _serve():
            self._server = await websockets.serve(self._handler, self.host, self.port)
            sock = self._server.sockets[0]
            self.port = sock.getsockname()[1]
            self._ready.set()
            while not self._stop.is_set():
                await asyncio.sleep(0.05)
            self._server.close()
            await self._server.wait_closed()

        try:
            self._loop.run_until_complete(_serve())
        except RuntimeError:
            pass
        finally:
            self._loop.close()

    async def _handler(self, ws):
        self._clients.add(ws)
        try:
            await ws.send(json.dumps([{
                "cmd": "RoomInfo",
                "seed_name": self.seed_name,
                "version": AP_VERSION,
                "games": [GAME_NAME],
            }]))
            async for raw in ws:
                for msg in json.loads(raw):
                    cmd = msg.get("cmd")
                    if cmd == "Connect":
                        await ws.send(json.dumps([{
                            "cmd": "Connected",
                            "team": 0,
                            "slot": 1,
                            "players": [{"team": 0, "slot": 1, "alias": msg.get("name", "Player"), "name": msg.get("name", "Player")}],
                            "checked_locations": list(self.checked_locations),
                            "missing_locations": [loc.ap_id for loc in catalog.LOCATIONS if loc.ap_id not in self.checked_locations],
                            "slot_data": {"seed": self.seed_name, "goal": 0},
                        }]))
                        # Send initial starter gift so console immediately sees an item arrive
                        if self._sent_count == 0 and self.rewards:
                            await self._send_next_reward(ws)
                    elif cmd == "LocationChecks":
                        for loc_id in msg.get("locations", []):
                            if loc_id not in self.checked_locations:
                                self.checked_locations.append(loc_id)
                                await self._send_next_reward(ws)
                    elif cmd == "StatusUpdate":
                        if msg.get("status") == CLIENT_GOAL:
                            self.goal_reached = True
                    elif cmd == "Say":
                        text = msg.get("text", "")
                        await ws.send(json.dumps([{
                            "cmd": "PrintJSON",
                            "data": [{"text": f"Server: {text}"}],
                        }]))
                    elif cmd == "Bounce":
                        if "DeathLink" in msg.get("tags", []):
                            self.deaths_received += 1
        finally:
            self._clients.discard(ws)

    async def _send_next_reward(self, ws):
        if not self.rewards:
            return
        item_id = self.rewards[self._sent_count % len(self.rewards)]
        idx = self._sent_count
        self._sent_count += 1
        await ws.send(json.dumps([{
            "cmd": "ReceivedItems",
            "index": idx,
            "items": [{"item": item_id, "location": 0, "player": 1, "flags": 1}],
        }]))
