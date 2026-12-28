"""Live HTTP tracker of an Archipelago bridge, drawn as FireRed / LeafGreen screens (the files in web/).

Town Map: checks by region. Trainer Card: progress and badges. Bag: received items. Wireless: link state,
log, and the bridge commands.
"""

from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

from pokeldn.frlg.archipelago import catalog
from pokeldn.frlg.archipelago.protocol import GOAL_NAMES

BADGE_NAMES = ("Boulder", "Cascade", "Thunder", "Rainbow", "Soul", "Marsh", "Volcano", "Earth")

WEB = Path(__file__).with_name("web")
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/tracker.css": ("tracker.css", "text/css; charset=utf-8"),
    "/tracker.js": ("tracker.js", "text/javascript; charset=utf-8"),
    "/art.js": ("art.js", "text/javascript; charset=utf-8"),
    "/pixel.woff2": ("pixel.woff2", "font/woff2"),
}
POCKETS = {"progression": "KEY ITEMS", "trap": "TRAPS"}


def build_state_snapshot(bridge) -> dict:
    """Serialize live bridge + engine + telemetry state for the web tracker."""
    eng = bridge.engine
    rfu_state = bridge.session.rfu.state if bridge.session else "IDLE"
    recv_idx = eng.console_recv_idx or 0
    badges = [name for i, name in enumerate(BADGE_NAMES) if eng.badges_mask & (1 << i)]
    badge_flags = [{"name": name, "earned": bool(eng.badges_mask & (1 << i))} for i, name in enumerate(BADGE_NAMES)]
    locations = [
        {
            "bit": loc.bit,
            "ap_id": loc.ap_id,
            "name": loc.name,
            "region": loc.region,
            "checked": loc.bit in eng.checked_bits,
        }
        for loc in catalog.LOCATIONS
    ]
    received_items = []
    for qi in eng.received_items:
        lbl = qi.label or f"Item #{qi.wire_id}"
        name, sender = lbl, "Archipelago"
        if lbl not in catalog.ITEMS_BY_NAME and lbl.endswith(")") and " (" in lbl:
            name, rest = lbl.rsplit(" (", 1)
            sender = rest[:-1]
        known = catalog.ITEMS_BY_NAME.get(name)
        received_items.append({
            "index": qi.index,
            "name": name,
            "sender": sender,
            "pocket": POCKETS.get(known.classification if known else "", "ITEMS"),
            "label": lbl,
            "delivered": qi.index < recv_idx,
        })
    regions = [{"name": name} for name in OrderedDict.fromkeys(loc.region for loc in catalog.LOCATIONS)]
    events = list(getattr(bridge, "event_log", [])[-50:])
    return {
        "player": bridge.slot_name,
        "rfu_state": rfu_state,
        "ap_connected": eng.ap_connected,
        "hello_seen": eng.hello_seen,
        "goal": GOAL_NAMES[eng.goal_mode],
        "goal_reached": eng.goal_reported,
        "seed_hash": f"0x{eng.seed_hash:08X}",
        "map_section": eng.map_section,
        "map_name": eng.map_name,
        "party_count": eng.party_count,
        "badges_mask": eng.badges_mask,
        "badges": badges,
        "all_badges": list(BADGE_NAMES),
        "dex_caught": eng.dex_caught,
        "money": eng.money,
        "checks_done": len(eng.checked_bits),
        "checks_total": len(catalog.LOCATIONS),
        "total_locations": len(catalog.LOCATIONS),
        "items_delivered": recv_idx,
        "items_total": len(eng.received_items),
        "locations": locations,
        "received_items": received_items,
        "items": received_items,
        "regions": regions,
        "telemetry": {
            "map_section": eng.map_section,
            "map_name": eng.map_name,
            "party_count": eng.party_count,
            "badges": badge_flags,
            "dex_caught": eng.dex_caught,
            "money": eng.money,
        },
        "catalog_items": list(OrderedDict.fromkeys(it.name for it in catalog.ITEMS)),
        "log": events,
        "events": events,
    }


class TrackerServer:
    """Background HTTP server hosting the live Archipelago tracker dashboard."""

    def __init__(self, bridge, host: str = "127.0.0.1", port: int = 8765):
        self.bridge = bridge
        self.host = host
        self.port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> str:
        bridge = self.bridge

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, code: int, body: bytes, ctype: str):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in FILES:
                    name, ctype = FILES[self.path]
                    self._send(200, (WEB / name).read_bytes(), ctype)
                elif self.path == "/api/state":
                    data = json.dumps(build_state_snapshot(bridge)).encode("utf-8")
                    self._send(200, data, "application/json")
                else:
                    self._send(404, b"not found", "text/plain")

            def do_POST(self):
                if self.path != "/api/command":
                    self._send(404, b"not found", "text/plain")
                    return
                # A page of another site can post any other type here without the browser asking first.
                if self.headers.get_content_type() != "application/json":
                    self._send(415, b"application/json only", "text/plain")
                    return
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(min(length, 4096))
                try:
                    payload = json.loads(raw.decode("utf-8"))
                    cmd = str(payload.get("cmd", "")).strip()
                    result = bridge.handle_command(cmd)
                    self._send(200, json.dumps({"ok": True, "result": result}).encode("utf-8"),
                               "application/json")
                except Exception as exc:
                    self._send(400, json.dumps({"ok": False, "error": str(exc)}).encode("utf-8"),
                               "application/json")

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stop(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
