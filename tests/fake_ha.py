"""A small fake of the Home Assistant REST API with a Bring! list and a Picnic cart.

It copies two habits of the real integrations: Picnic fails once after a dropped connection, and a second
refresh only happens after a cooldown.
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BRING = "todo.familie"
PICNIC = "todo.picnic_warenkorb"


class FakeHA:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.items: list[dict] = []
        self.cart: list[str] = []
        self.calls: list[tuple[str, dict]] = []
        self.known_barcodes: set[str] = set()
        self.unknown_searches = {"gutschein"}
        self.fail: dict[str, int] = {}  # service -> HTTP status
        self.stale = False  # the next refresh of Picnic fails
        self.picnic_state = "0"
        self.serial = 0
        self.gone = ""  # a list that is unavailable

    def put(self, name: str, description: str = "", status: str = "needs_action") -> dict:
        self.serial += 1
        item = {"uid": f"u{self.serial}", "summary": name, "description": description, "status": status}
        self.items.append(item)
        return item

    def open(self) -> dict[str, str]:
        return {i["summary"]: i["description"] for i in self.items if i["status"] == "needs_action"}

    def states(self) -> list[dict]:
        return [{"entity_id": BRING, "state": "1", "attributes": {"friendly_name": "Familie"}},
                {"entity_id": PICNIC, "state": self.picnic_state, "attributes": {"friendly_name": "Picnic Warenkorb"}},
                {"entity_id": "todo.putzplan", "state": "0", "attributes": {"friendly_name": "Putzplan"}}]

    def template(self, text: str) -> str:
        if "config_entry_id" in text:
            return "entry1"
        return json.dumps([BRING] if "'bring'" in text else [PICNIC, "sensor.picnic"])

    def service(self, name: str, data: dict) -> tuple[int, object]:
        with self.lock:
            self.calls.append((name, data))
            if name in self.fail:
                return self.fail[name], {"message": "kaputt"}
            handler = getattr(self, "do_" + name.replace(".", "_"), None)
            return handler(data) if handler else (200, [])

    def do_homeassistant_update_entity(self, data):
        self.picnic_state = "unavailable" if self.stale else str(len(self.cart))
        self.stale = False
        return 200, []

    def do_homeassistant_reload_config_entry(self, data):
        self.picnic_state = "0"
        return 200, []

    def do_todo_get_items(self, data):
        entity = data["entity_id"]
        if entity == self.gone:
            return 200, {"service_response": {}}
        items = self.items if entity == BRING else [
            {"uid": str(i), "summary": n, "status": "needs_action"} for i, n in enumerate(self.cart)]
        return 200, {"service_response": {entity: {"items": [i for i in items if i["status"] in data["status"]]}}}

    def do_todo_add_item(self, data):
        if data["entity_id"] == BRING:
            self.put(data["item"], data.get("description", ""))
        elif data["item"].lower() in self.unknown_searches:
            return 400, {"message": "No product found or no product ID given"}
        else:
            self.cart.append(f"Treffer für {data['item']}")
        return 200, []

    def _item(self, uid):
        return next(i for i in self.items if i["uid"] == uid)

    def do_todo_update_item(self, data):
        self._item(data["item"]).update({k: data[k] for k in ("status", "description") if k in data})
        return 200, []

    def do_todo_remove_item(self, data):
        self.items = [i for i in self.items if i["uid"] not in data["item"]]
        return 200, []

    def do_picnic_add_product(self, data):
        if data["gtin"] not in self.known_barcodes:
            return 400, {"message": "gtin_not_found"}
        self.cart.extend([f"Barcode {data['gtin']}"] * data["amount"])
        return 200, []


def serve(fake: FakeHA, port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, payload):
            body = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/states":
                self._send(200, fake.states())
                return
            state = next((s for s in fake.states() if s["entity_id"] == self.path.rsplit("/", 1)[1]), None)
            self._send(200 if state else 404, state or {"message": "Entity not found."})

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            path = self.path.partition("?")[0]
            if path == "/api/template":
                self._send(200, fake.template(data["template"]))
            else:
                self._send(*fake.service(path.removeprefix("/api/services/").replace("/", "."), data))

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    demo = FakeHA()
    demo.stale = True
    demo.known_barcodes = {"4012359114303"}
    for entry in (("Milch",), ("Möhren", "2x"), ("Gutschein",), ("Penne",), ("Räuchertofu",)):
        demo.put(*entry)
    serve(demo, int(sys.argv[1]))
    threading.Event().wait()
