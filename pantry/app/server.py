"""HTTP server for the Ingress user interface and its JSON API."""

import base64
import binascii
import contextlib
import json
import logging
import mimetypes
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import catalog
import claude
import names
import openfoodfacts as off
from ha import HAError, HomeAssistant
from kitchen import Kitchen
from shopping import Shopping
from sorting import Sorter, by_tags
from store import LOW, NameTakenError, NotFoundError, Store, StoreError
from tandoor import TandoorError
from vision import MAX_NAMES, Vision

log = logging.getLogger("pantry")

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC_DIR = (Path(__file__).parent / "static").resolve()
PORT = int(os.environ.get("PORT", "8099"))
ALLOWED_CLIENTS = {"172.30.32.2", "127.0.0.1", "::1"}  # Ingress gateway and health check
MAX_BODY = 128 * 1024
MAX_PHOTO_BODY = 3 * 1024 * 1024  # the browser scales photos down to about 200 KB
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
    options = {"min_stock": 1, "claude_api_key": "", "claude_model": "claude-haiku-5-5",
               "max_quantity": 10, "notification": False, "notify_service": "",
               "recipe_model": "claude-sonnet-5-6", "suggestion_count": 4, "max_web_searches": 3,
               "recipe_web_search": False, "photo_claude": True,
               "tandoor_url": "", "tandoor_token": "", "tandoor_keyword": "KI-Vorschlag",
               "pantry_basics": "Salz, Pfeffer, Pflanzenöl, Wasser, Zucker, gängige getrocknete Gewürze"}
    try:
        saved = json.loads(path.read_text("utf-8"))
        options.update({k: v for k, v in saved.items() if v is not None})
    except FileNotFoundError:
        log.info("%s not found, using defaults", path)
    return options


class App:
    def __init__(self, store: Store, options: dict, ha: HomeAssistant | None = None) -> None:
        self.store = store
        self.options = options
        self.shopping = Shopping(store, ha or HomeAssistant(), options)
        self.kitchen = Kitchen(store, options)
        self.vision = Vision(store, options)
        self.sorter = Sorter(store, options)

    def state(self) -> dict:
        rows = self.store.shopping()
        articles = [{**a, "list": self.shopping.status(a["id"], rows)} for a in self.store.articles()]
        return {"articles": articles, "categories": catalog.CATEGORIES, "min_stock": self.store.default_min,
                "sorting": self.sorter.busy,
                "shopping": {"connected": bool(self.shopping.bring), "error": self.shopping.error}}

    def _book(self, article_id: int, reason: str, amount: int = 1, barcode: str | None = None, user: str = "") -> dict:
        before = self.store.article(article_id)["missing"]
        result = self.store.book(article_id, reason, amount, barcode=barcode, user=user)
        self.shopping.after_change(result["article"], reason, before, amount)
        return {**result, "listed": self._listed(result["article"])}

    def _listed(self, article: dict) -> bool:
        """Is the article on its way to the Bring! list or already there?"""
        return article["missing"] and self.shopping.status(article["id"], self.store.shopping()) in ("pending", "bring")

    def change_amount(self, booking_id: int, body: dict) -> dict:
        """Corrects the number of a booking, so that three packages need only one scan."""
        missing = {a["id"]: a["missing"] for a in self.store.articles()}
        result = self.store.change_amount(booking_id, _int(body.get("amount")))
        article = result["article"]
        change = result["change"]
        if change:
            # Less than booked before is a correction, not a purchase or something used up
            grown = (change > 0) == (result["reason"] == "add")
            self.shopping.after_change(article, result["reason"] if grown else "undo", missing[article["id"]],
                                       abs(change))
        return {**result, "listed": self._listed(article)}

    def undo(self, booking_id: int) -> dict:
        missing = {a["id"]: a["missing"] for a in self.store.articles()}
        result = self.store.undo(booking_id)
        article = result["article"]
        self.shopping.after_change(article, "undo", missing[article["id"]])
        return result

    def update(self, article_id: int, body: dict) -> dict:
        before = self.store.article(article_id)["missing"]
        article = self.store.update(article_id, body)
        if article["missing"] != before:
            self.shopping.after_change(article, "edit", before)
        return article

    def connect(self, body: dict) -> dict:
        self.shopping.connect(str(body.get("bring") or ""), str(body.get("picnic") or ""))
        return {"ok": True}

    def request(self, body: dict) -> dict:
        ids = body.get("articles")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_IMPORT:
            raise BadRequestError("Bitte mindestens einen Artikel auswählen.")
        self.shopping.request([_int(i) for i in ids])
        return self.state()

    def set_term(self, body: dict) -> dict:
        self.store.set_term(str(body.get("name") or ""), body.get("search"), body.get("by"))
        return {"terms": self.store.terms()}

    def buy_missing(self, body: dict) -> dict:
        """Puts the missing ingredients of a recipe on the Bring! list."""
        if not self.shopping.bring:
            raise StoreError("Wähle zuerst in den Einstellungen deine Bring-Liste aus.")
        wanted = self.kitchen.missing(self.kitchen.raw_recipe(str(body.get("source")), str(body.get("id"))))
        if not wanted:
            raise StoreError("Es fehlt nichts mehr.")
        ids = [self.store.ensure(name) for name in wanted]
        self.shopping.request(ids)
        return {"names": [self.store.article(i)["name"] for i in ids]}

    def used(self, body: dict, user: str) -> dict:
        """Books what was used up while cooking."""
        ids = body.get("articles")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_IMPORT:
            raise BadRequestError("Bitte mindestens einen Artikel auswählen.")
        for ident in ids:
            self.store.article(_int(ident))
        return {"results": [self._book(ident, "use", user=user) for ident in ids]}

    def sync(self, body: dict) -> dict:
        items = body.get("items")
        if not isinstance(items, list) or not all(isinstance(i, dict) and i.get("uid") for i in items):
            raise BadRequestError("Ungültige Anfrage.")
        return self.shopping.start_sync({str(i["uid"]): _int(i.get("quantity")) for i in items})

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
            result = self._book(known["article_id"], mode, barcode=barcode, user=user)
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
                "product": {**{k: product[k] for k in ("name", "brand", "size", "vegan")},
                            "category": by_tags(product["categories"])}}

    def confirm(self, body: dict, user: str) -> dict:
        barcode, mode = _barcode(body), _mode(body)
        product = body.get("product")
        product = product if isinstance(product, dict) else {}
        info = {k: " ".join(str(product.get(k) or "").split())[:120] for k in ("name", "brand", "size")}
        vegan = product.get("vegan")
        info["vegan"] = vegan if vegan in ("vegan", "non-vegan", "maybe") else "unknown"
        if product.get("category") in ("", *catalog.CATEGORIES):
            info["category"] = product["category"]
        article_id = self.store.ensure(str(body.get("name") or ""))
        self.store.link_product(barcode, article_id, info)
        return self._book(article_id, mode, barcode=barcode, user=user)

    def add(self, body: dict, user: str) -> dict:
        entries = names.split_entries(str(body.get("text") or ""))
        if not entries:
            raise BadRequestError("Bitte einen Artikel eingeben.")
        if len(entries) > MAX_IMPORT:
            raise BadRequestError(f"Bitte höchstens {MAX_IMPORT} Artikel auf einmal.")
        return {"results": [self._book(self.store.ensure(name), "add", amount, user=user)
                            for name, amount in entries]}

    def photo(self, body: dict) -> dict:
        try:
            jpeg = base64.b64decode(str(body.get("image") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise BadRequestError("Das Foto ist nicht lesbar.") from None
        return self.vision.recognize(jpeg)

    def photo_book(self, body: dict, user: str) -> dict:
        """Books what the user confirmed. Only a photo with a single article is remembered."""
        mode, token, chosen = _mode(body), str(body.get("photo") or ""), body.get("names")
        if not isinstance(chosen, list) or not 0 < len(chosen) <= MAX_NAMES \
                or not all(isinstance(n, str) and names.key(n) for n in chosen):
            raise BadRequestError("Bitte mindestens einen Artikel auswählen.")
        vector = self.vision.vector(token)
        ids = list(dict.fromkeys(self.store.ensure(name) for name in chosen))
        results = [self._book(ident, mode, user=user) for ident in ids]
        if len(ids) == 1 and vector:
            self.store.learn_photo(ids[0], results[0]["booking"], vector)
        self.vision.close(token)
        return {"results": results}

    def book(self, article_id: int, body: dict, user: str) -> dict:
        if body.get("reason") == LOW:  # only a hint, the article is still there
            return {**self.store.book(article_id, LOW, user=user), "listed": False}
        return self._book(article_id, str(body.get("reason")), body.get("amount", 1), user=user)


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
        def _body(self, limit: int) -> dict:
            # JSON only: simple form posts from other websites fail (CSRF protection)
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                raise BadRequestError("Ungültige Anfrage.")
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= limit:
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
            except (HAError, TandoorError, claude.ClaudeError) as err:
                self._json({"error": str(err)}, 502)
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
            body = {}
            if self.command == "POST":
                body = self._body(MAX_PHOTO_BODY if path == "/api/photo" else MAX_BODY)
            simple = {
                "GET /api/state": lambda: app.state(),
                "GET /api/history": lambda: {"history": app.store.history()},
                "GET /api/suggest": lambda: {"names": app.suggest(parse_qs(url.query).get("q", [""])[0])},
                "POST /api/scan": lambda: app.scan(body, self._user()),
                "POST /api/confirm": lambda: app.confirm(body, self._user()),
                "POST /api/photo": lambda: app.photo(body),
                "POST /api/photo/claude": lambda: app.vision.ask_claude(str(body.get("photo") or "")),
                "POST /api/photo/book": lambda: app.photo_book(body, self._user()),
                "POST /api/add": lambda: app.add(body, self._user()),
                "GET /api/shopping": lambda: app.shopping.overview(),
                "GET /api/shopping/setup": lambda: app.shopping.setup(),
                "POST /api/shopping/connect": lambda: app.connect(body),
                "POST /api/shopping/request": lambda: app.request(body),
                "GET /api/shopping/terms": lambda: {"terms": app.store.terms()},
                "POST /api/shopping/terms": lambda: app.set_term(body),
                "GET /api/cook": lambda: app.kitchen.status(),
                "POST /api/cook/ideas": lambda: app.kitchen.start(body),
                "POST /api/cook/recipe": lambda: app.kitchen.recipe(str(body.get("id")), body.get("refresh") is True),
                "POST /api/cook/save": lambda: app.kitchen.save(str(body.get("id"))),
                "POST /api/cook/buy": lambda: app.buy_missing(body),
                "POST /api/cook/used": lambda: app.used(body, self._user()),
                "GET /api/sync": lambda: app.shopping.sync_status(),
                "POST /api/sync": lambda: app.sync(body),
                "GET /api/syncs": lambda: {"syncs": app.store.syncs()},
            }
            if route in simple:
                self._json(simple[route]())
                return
            m = re.fullmatch(r"(GET|POST|DELETE) /api/(articles|products|bookings|tandoor|photos)/(\d{1,15})"
                             r"(?:/(book|merge|undo|amount))?", route, re.ASCII)
            if m:
                method, kind, ident, action = m.groups()
                with_id = {
                    ("GET", "articles", None): lambda: app.store.details(int(ident)),
                    ("POST", "articles", None): lambda: app.update(int(ident), body),
                    ("DELETE", "articles", None): lambda: app.store.delete(int(ident)),
                    ("POST", "articles", "book"): lambda: app.book(int(ident), body, self._user()),
                    ("POST", "articles", "merge"): lambda: app.store.merge(int(ident), _int(body.get("into"))),
                    ("GET", "tandoor", None): lambda: app.kitchen.own_recipe(int(ident)),
                    ("DELETE", "photos", None): lambda: app.store.forget_photos(int(ident)),
                    ("DELETE", "products", None): lambda: app.store.unlink_product(ident),
                    ("POST", "bookings", "amount"): lambda: app.change_amount(int(ident), body),
                    ("POST", "bookings", "undo"): lambda: app.undo(int(ident)),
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
    app = App(store, options)
    threading.Thread(target=app.shopping.run, daemon=True).start()
    threading.Thread(target=app.sorter.run, daemon=True).start()
    app.shopping.wake.set()  # make changes that were still open before a restart
    handler = make_handler(app, os.environ.get("ALLOW_ALL_CLIENTS") == "1")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), handler)
    server.daemon_threads = True
    log.info("Pantry is running on port %s (Claude fallback: %s)", PORT, "on" if options["claude_api_key"] else "off")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == "__main__":
    main()
