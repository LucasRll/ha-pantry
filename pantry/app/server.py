"""HTTP server for the Ingress user interface and its JSON API. Standard library only."""

import contextlib
import json
import logging
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import catalog
import claude
import names
import openfoodfacts as off
from store import NameTakenError, NotFoundError, Store, StoreError

log = logging.getLogger("pantry")

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC_DIR = (Path(__file__).parent / "static").resolve()
PORT = int(os.environ.get("PORT", "8099"))
ALLOWED_CLIENTS = {"172.30.32.2", "127.0.0.1", "::1"}  # Ingress gateway and health check
MAX_BODY = 128 * 1024
MAX_IMPORT = 500

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("text/javascript", ".js")

SECURITY_HEADERS = {
    # 'wasm-unsafe-eval' only allows compiling WebAssembly (barcode decoder), not eval()
    "Content-Security-Policy": ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
                                "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
                                "base-uri 'none'; form-action 'self'; frame-ancestors 'self'"),
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",  # the Ingress URL contains a session token
}


class BadRequestError(Exception):
    pass


def load_options(path: Path) -> dict:
    options = {"min_stock": 1, "claude_api_key": "", "claude_model": "claude-haiku-5-5"}
    try:
        saved = json.loads(path.read_text("utf-8"))
        options.update({k: v for k, v in saved.items() if v is not None})
    except FileNotFoundError:
        log.info("%s not found, using defaults", path)
    return options


class App:
    def __init__(self, store: Store, options: dict) -> None:
        self.store = store
        self.options = options

    def state(self) -> dict:
        return {"articles": self.store.articles(), "categories": catalog.CATEGORIES,
                "min_stock": self.store.default_min}

    def suggest(self, query: str) -> list[str]:
        q = names.key(query)
        if not q:
            return []
        spellings = {**{k: v[0] for k, v in names.CATALOG.items()}, **self.store.own_names()}
        own = set(self.store.own_names().values())
        ranked: dict[str, tuple] = {}
        for spelling, name in spellings.items():
            if spelling.startswith(q):
                rank = 0
            elif f" {q}" in spelling:
                rank = 1
            elif q in spelling:
                rank = 2
            else:
                continue
            score = (rank, name not in own, len(name), name)
            if name not in ranked or score < ranked[name]:
                ranked[name] = score
        return sorted(ranked, key=lambda n: ranked[n])[:8]

    def scan(self, body: dict, user: str) -> dict:
        """Known barcodes are booked right away, unknown ones come back with a suggested name."""
        barcode, mode = _barcode(body), _mode(body)
        known = self.store.product(barcode)
        if known:
            result = self.store.book(known["article_id"], mode, barcode=barcode, user=user)
            return {"status": "booked", "vegan": known["vegan"], **result}
        note = ""
        try:
            product = off.lookup(barcode)
            if product is None:
                note = "Der Barcode ist nicht in Open Food Facts."
        except off.LookupFailedError as err:
            product, note = None, str(err)
        if product is None:
            return {"status": "unknown", "barcode": barcode, "note": note, "product": None,
                    "suggestion": "", "alternatives": [], "sure": False}
        own = self.store.own_names()
        match = names.match_product(product["name"], product["generic"], product["brand"], product["categories"], own)
        alternatives = match.alternatives
        suggestion = match.name
        if not match.sure and self.options["claude_api_key"]:
            articles = sorted({*own.values(), *(n for n, _ in names.CATALOG.values())})
            name = claude.suggest_name(self.options["claude_api_key"], self.options["claude_model"], product, articles)
            if name:
                alternatives = [a for a in [match.name, *alternatives] if names.key(a) != names.key(name)][:4]
                suggestion = name
        return {"status": "unknown", "barcode": barcode, "note": note, "suggestion": suggestion,
                "alternatives": alternatives, "sure": match.sure,
                "product": {k: product[k] for k in ("name", "brand", "size", "vegan")}}

    def confirm(self, body: dict, user: str) -> dict:
        barcode, mode = _barcode(body), _mode(body)
        product = body.get("product")
        product = product if isinstance(product, dict) else {}
        info = {k: " ".join(str(product.get(k) or "").split())[:120] for k in ("name", "brand", "size")}
        vegan = product.get("vegan")
        info["vegan"] = vegan if vegan in ("vegan", "non-vegan", "maybe") else "unknown"
        article_id = self.store.ensure(str(body.get("name") or ""))
        self.store.link_product(barcode, article_id, info)
        return self.store.book(article_id, mode, barcode=barcode, user=user)

    def add(self, body: dict, user: str) -> dict:
        entries = names.split_entries(str(body.get("text") or ""))
        if not entries:
            raise BadRequestError("Bitte einen Artikel eingeben.")
        if len(entries) > MAX_IMPORT:
            raise BadRequestError(f"Bitte höchstens {MAX_IMPORT} Artikel auf einmal.")
        return {"results": [self.store.book(self.store.ensure(name), "add", amount, user=user)
                            for name, amount in entries]}

    def book(self, article_id: int, body: dict, user: str) -> dict:
        return self.store.book(article_id, str(body.get("reason")), body.get("amount", 1), user=user)


def _barcode(body: dict) -> str:
    barcode = off.normalize_barcode(str(body.get("barcode") or ""))
    if barcode is None:
        raise BadRequestError("Das ist kein gültiger Barcode.")
    return barcode


def _mode(body: dict) -> str:
    mode = body.get("mode")
    if mode not in ("add", "use"):
        raise BadRequestError("Ungültige Anfrage.")
    return mode


def make_handler(app: App, allow_all: bool = False) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "Pantry"
        sys_version = ""
        timeout = 30

        def log_message(self, format, *args):
            log.debug("%s - %s", self.client_address[0], format % args)

        # ---------- Answers ----------
        def _send(self, status: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
            self.send_response(status)
            for name, value in SECURITY_HEADERS.items():
                self.send_header(name, value)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload: object, status: int = 200) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _static(self, rel: str) -> None:
            target = (STATIC_DIR / rel).resolve()
            if STATIC_DIR not in target.parents or not target.is_file():
                self._json({"error": "Nicht gefunden"}, 404)
                return
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            # The vendored library only changes with an app update
            self._send(200, target.read_bytes(), ctype, "max-age=604800" if rel.startswith("vendor/") else "no-cache")

        # ---------- Requests ----------
        def _body(self) -> dict:
            # JSON only: simple form posts from other websites fail (CSRF protection)
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                raise BadRequestError("Ungültige Anfrage.")
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= MAX_BODY:
                    raise BadRequestError("Die Anfrage ist zu groß.")
                data = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                raise BadRequestError("Ungültige Anfrage.") from None
            if not isinstance(data, dict):
                raise BadRequestError("Ungültige Anfrage.")
            return data

        def _user(self) -> str:
            raw = self.headers.get("X-Remote-User-Display-Name") or self.headers.get("X-Remote-User-Name") or ""
            return raw.encode("latin-1", "replace").decode("utf-8", "replace")[:60]

        def _handle(self) -> None:
            if not allow_all and self.client_address[0] not in ALLOWED_CLIENTS:
                self._json({"error": "Nur über Home Assistant erreichbar."}, 403)
                return
            try:
                self._route()
            except (BrokenPipeError, ConnectionResetError):
                log.debug("Client closed the connection")
            except NameTakenError as err:
                self._json({"error": str(err), "merge_into": err.article_id}, 409)
            except NotFoundError as err:
                self._json({"error": str(err)}, 404)
            except (BadRequestError, StoreError) as err:
                self._json({"error": str(err)}, 400)
            except Exception:  # last line of defence, details go to the log
                log.exception("Unexpected error: %s %s", self.command, self.path)
                with contextlib.suppress(OSError):
                    self._json({"error": "Interner Fehler. Details stehen im Protokoll der App."}, 500)

        do_GET = do_POST = do_DELETE = _handle  # noqa: N815

        def _route(self) -> None:
            url = urlparse(self.path)
            path = url.path
            route = f"{self.command} {path}"
            if self.command == "GET" and not path.startswith("/api/"):
                self._static("index.html" if path in ("/", "/index.html") else path.removeprefix("/static/"))
                return
            body = self._body() if self.command == "POST" else {}
            simple = {
                "GET /api/state": lambda: app.state(),
                "GET /api/history": lambda: {"history": app.store.history()},
                "GET /api/suggest": lambda: {"names": app.suggest(parse_qs(url.query).get("q", [""])[0])},
                "POST /api/scan": lambda: app.scan(body, self._user()),
                "POST /api/confirm": lambda: app.confirm(body, self._user()),
                "POST /api/add": lambda: app.add(body, self._user()),
            }
            if route in simple:
                self._json(simple[route]())
                return
            m = re.fullmatch(r"(GET|POST|DELETE) /api/(articles|products|bookings)/(\d{1,15})(?:/(book|merge|undo))?",
                             route, re.ASCII)
            if m:
                method, kind, ident, action = m.groups()
                with_id = {
                    ("GET", "articles", None): lambda: app.store.details(int(ident)),
                    ("POST", "articles", None): lambda: app.store.update(int(ident), body),
                    ("DELETE", "articles", None): lambda: app.store.delete(int(ident)),
                    ("POST", "articles", "book"): lambda: app.book(int(ident), body, self._user()),
                    ("POST", "articles", "merge"): lambda: app.store.merge(int(ident), _int(body.get("into"))),
                    ("DELETE", "products", None): lambda: app.store.unlink_product(ident),
                    ("POST", "bookings", "undo"): lambda: app.store.undo(int(ident)),
                }.get((method, kind, action))
                if with_id:
                    self._json(with_id() or {"ok": True})
                    return
            self._json({"error": "Nicht gefunden"}, 404)

    return Handler


def _int(value: object) -> int:
    if type(value) is not int:
        raise BadRequestError("Ungültige Anfrage.")
    return value


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    options = load_options(DATA_DIR / "options.json")
    store = Store(DATA_DIR / "pantry.db", int(options["min_stock"]))
    handler = make_handler(App(store, options), os.environ.get("ALLOW_ALL_CLIENTS") == "1")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), handler)
    server.daemon_threads = True
    log.info("Pantry is running on port %s (Claude fallback: %s)", PORT, "on" if options["claude_api_key"] else "off")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == "__main__":
    main()
