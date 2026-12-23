import json
import sqlite3
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import claude
import openfoodfacts as off
import server
from store import NameTakenError, Store, StoreError

TOFU = "4012359114303"
PENNE = "8076800195736"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "pantry.db")
    yield s
    s.close()


@pytest.fixture
def app(store):
    return server.App(store, {"claude_api_key": "", "claude_model": "m"})


def product(name, brand="", **extra):
    return {"name": name, "generic": "", "brand": brand, "size": "", "vegan": "vegan", "categories": [], **extra}


# ---------- Barcodes ----------
def test_barcode_check():
    assert off.normalize_barcode(PENNE) == PENNE
    assert off.normalize_barcode("96385074") == "96385074"
    assert off.normalize_barcode("036000291452") == "0036000291452"
    for bad in ("8076800195737", "123", "", "abc", "٨٠٧٦٨٠٠١٩٥٧٣٦"):
        assert off.normalize_barcode(bad) is None


# ---------- Stock ----------
def test_use_until_missing_and_undo(store):
    penne = store.ensure("Penne")
    store.book(penne, "add", 2)
    assert store.article(penne)["missing"] is False
    store.book(penne, "use")
    last = store.book(penne, "use")
    assert (last["article"]["quantity"], last["article"]["missing"]) == (0, True)
    assert store.undo(last["booking"])["article"]["quantity"] == 1
    with pytest.raises(StoreError):
        store.undo(last["booking"])


def test_minimum_stock_default_and_override(tmp_path):
    store = Store(tmp_path / "p.db", default_min=2)
    a = store.ensure("Penne")
    store.book(a, "add", 1)
    assert store.article(a)["missing"] is True
    assert store.update(a, {"min_stock": 1})["missing"] is False
    assert store.update(a, {"min_stock": 5, "restock": "never"})["missing"] is False
    store.close()


def test_loose_articles_are_there_or_gone(store):
    bananas = store.ensure("Banane")
    assert store.article(bananas)["counting"] == "loose"
    assert store.book(bananas, "add", 6)["article"]["quantity"] == 1
    assert store.book(bananas, "add")["delta"] == 0
    assert store.book(bananas, "use")["article"]["missing"] is True


def test_used_up_without_stock_is_missing(store):
    a = store.ensure("Senf")
    assert store.article(a)["missing"] is False
    assert store.book(a, "use")["article"]["missing"] is True


def test_undone_first_booking_is_not_missing(store):
    a = store.ensure("Senf")
    assert store.undo(store.book(a, "add")["booking"])["article"]["missing"] is False


# ---------- Names ----------
def test_rename_keeps_old_spelling_and_catalog_name(store):
    a = store.ensure("Tofu natur")
    store.update(a, {"name": "Tofu pur"})
    assert store.ensure("Naturtofu") == a
    assert store.ensure("Tofu natur") == a
    assert store.ensure("tofu PUR") == a


def test_merge(store):
    a, b = store.ensure("Spaghetti"), store.ensure("Lange Nudeln")
    store.book(a, "add", 2)
    store.link_product(PENNE, b, {"name": "Lange Nudeln XY"})
    store.book(b, "add", 1, barcode=PENNE)
    with pytest.raises(NameTakenError) as err:
        store.update(b, {"name": "spaghetti"})
    merged = store.merge(b, err.value.article_id)
    assert (merged["id"], merged["quantity"]) == (a, 3)
    assert store.product(PENNE)["article_id"] == a
    assert store.ensure("Lange Nudeln") == a
    assert len(store.history()) == 2


def test_delete_removes_everything(store):
    a = store.ensure("Spaghetti")
    store.link_product(PENNE, a, {"name": "x"})
    store.book(a, "add")
    store.delete(a)
    assert (store.articles(), store.history(), store.product(PENNE)) == ([], [], None)


def test_wrong_link_can_be_forgotten(store):
    a = store.ensure("Senf")
    store.link_product(PENNE, a, {"name": "Seltsames Produkt"})
    store.unlink_product(PENNE)
    assert "seltsames produkt" not in store.own_names()


def test_data_survives_restart(tmp_path):
    first = Store(tmp_path / "p.db")
    first.book(first.ensure("Penne"), "add", 3)
    first.close()
    second = Store(tmp_path / "p.db")
    assert second.articles()[0]["quantity"] == 3
    second.close()


def test_newer_database_is_not_touched(tmp_path):
    db = sqlite3.connect(tmp_path / "p.db")
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(RuntimeError):
        Store(tmp_path / "p.db")


# ---------- Scanning ----------
def test_first_scan_asks_second_scan_books(app, monkeypatch):
    monkeypatch.setattr(off, "lookup", lambda code: product("Räuchertofu 200 g", "Taifun"))
    first = app.scan({"barcode": TOFU, "mode": "add"}, "Lucas")
    assert (first["status"], first["suggestion"], first["sure"]) == ("unknown", "Räuchertofu", True)
    app.confirm({"barcode": TOFU, "mode": "add", "name": "Räuchertofu", "product": first["product"]}, "Lucas")

    def offline(code):
        raise AssertionError("a known barcode must not need the internet")
    monkeypatch.setattr(off, "lookup", offline)
    second = app.scan({"barcode": TOFU, "mode": "add"}, "Lucas")
    assert (second["status"], second["article"]["quantity"]) == ("booked", 2)
    assert app.scan({"barcode": TOFU, "mode": "use"}, "")["article"]["quantity"] == 1


def test_confirmed_name_is_remembered_for_other_barcodes(app, monkeypatch):
    monkeypatch.setattr(off, "lookup", lambda code: product("Sonderbare Creme 200 g", "Marke"))
    app.confirm({"barcode": TOFU, "mode": "add", "name": "Brotaufstrich",
                 "product": {"name": "Sonderbare Creme 200 g", "brand": "Marke"}}, "")
    result = app.scan({"barcode": PENNE, "mode": "add"}, "")
    assert (result["suggestion"], result["sure"]) == ("Brotaufstrich", True)


def test_scan_works_without_internet(app, monkeypatch):
    def fail(code):
        raise off.LookupFailedError("offline")
    monkeypatch.setattr(off, "lookup", fail)
    assert app.scan({"barcode": PENNE, "mode": "add"}, "")["note"] == "offline"


def test_claude_is_only_asked_when_unsure(store, monkeypatch):
    app = server.App(store, {"claude_api_key": "k", "claude_model": "m"})
    calls = []
    monkeypatch.setattr(claude, "suggest_name", lambda *a: calls.append(a) or "Kräutertofu")
    monkeypatch.setattr(off, "lookup", lambda code: product("Penne 500 g"))
    app.scan({"barcode": PENNE, "mode": "add"}, "")
    assert calls == []
    monkeypatch.setattr(off, "lookup", lambda code: product("Tofu Basilikum"))
    result = app.scan({"barcode": TOFU, "mode": "add"}, "")
    assert (len(calls), result["suggestion"], result["alternatives"][0]) == (1, "Kräutertofu", "Tofu Basilikum")


def test_suggestions(app):
    assert app.suggest("räuch")[0] == "Räuchertofu"
    assert "Karotten" in app.suggest("möhr")
    assert app.suggest("!") == []


# ---------- HTTP ----------
@pytest.fixture
def call(app):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def request(method, path, body=None, ctype="application/json", headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": ctype, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read()
                is_json = "json" in resp.headers["Content-Type"]
                return resp.status, json.loads(raw) if is_json else raw
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())
    yield request
    httpd.shutdown()
    httpd.server_close()


def test_http_round_trip(call):
    user = "Jörg".encode().decode("latin-1")
    status, data = call("POST", "/api/add", {"text": "2x Penne, Bananen"}, headers={"X-Remote-User-Display-Name": user})
    assert (status, len(data["results"])) == (200, 2)
    article_id = data["results"][0]["article"]["id"]
    assert call("POST", f"/api/articles/{article_id}/book", {"reason": "use"})[1]["article"]["quantity"] == 1
    assert call("POST", f"/api/articles/{article_id}", {"min_stock": 2})[1]["missing"] is True
    assert call("GET", "/api/history")[1]["history"][-1]["user"] == "Jörg"
    assert call("GET", f"/api/articles/{article_id}")[1]["products"] == []
    assert call("DELETE", f"/api/articles/{article_id}") == (200, {"ok": True})
    assert len(call("GET", "/api/state")[1]["articles"]) == 1


def test_http_errors(call):
    assert call("POST", "/api/add", {"text": " , "})[0] == 400
    assert call("POST", "/api/add", {"text": "x"}, ctype="text/plain")[0] == 400
    assert call("POST", "/api/scan", {"barcode": "123", "mode": "add"})[0] == 400
    assert call("POST", "/api/articles/99/book", {"reason": "add"})[0] == 404
    assert call("GET", "/api/nothing")[0] == 404
    assert call("GET", "/static/../server.py")[0] == 404
    assert b"<title>Vorrat</title>" in call("GET", "/")[1]


@pytest.mark.parametrize("amount", [-1, 1.5, "2", True, 5000])
def test_invalid_amounts(call, amount):
    article_id = call("POST", "/api/add", {"text": "Penne"})[1]["results"][0]["article"]["id"]
    assert call("POST", f"/api/articles/{article_id}/book", {"reason": "add", "amount": amount})[0] == 400
