import sqlite3

import pytest

import catalog as c
import claude
import openfoodfacts as off
import server
import sorting
from fake_services import FakeServices, serve
from store import MIGRATIONS, Store

TOFU = "4012359114303"
PENNE = "8076800195736"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "pantry.db")
    yield s
    s.close()


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(sorting, "LOOKUP_PAUSE_S", 0)
    fake = FakeServices()
    http = serve(fake)
    monkeypatch.setattr(claude, "API_URL", f"http://127.0.0.1:{http.server_port}/v1/messages")
    yield fake
    http.shutdown()


@pytest.mark.parametrize(("name", "category"), [
    ("Plätzchen", c.SNACKS), ("Milchpulver", c.BAKING), ("Kamillentee", c.DRINKS), ("Müsli Schoko", c.BREAD),
    ("Milchreis Vanille", c.STAPLES), ("Brokkoli Röschen gefroren", c.FROZEN), ("Kürbissuppe", c.STAPLES),
    ("Vegane Schnitzel", c.CHILLED), ("Hummus Paprika", c.CHILLED), ("Backofenreiniger", c.HOUSEHOLD),
    ("Windeln", c.BABY), ("Katzenfutter Lachs", c.PETS), ("Reis", c.STAPLES), ("Eis Vanille", c.FROZEN),
    ("Rucola", c.PRODUCE), ("Kekse mit Hafermilch", c.SNACKS), ("Weinstein", c.OTHER), ("Gutschein", c.OTHER)])
def test_words(name, category):
    assert sorting.by_name(name) == category


def test_built_in_list_wins():
    assert {n: sorting.by_name(n) for n, _, _ in c.ENTRIES} == {n: category for n, category, _ in c.ENTRIES}


@pytest.mark.parametrize(("tags", "category"), [
    ("plant-based-foods legumes legume-seeds seeds pulses chickpeas", c.STAPLES),
    ("plant-based-foods legumes canned-foods canned-legumes", c.STAPLES),
    ("meat-alternatives tofu legumes", c.CHILLED), ("condiments sauces dips spreads hummus", c.CHILLED),
    ("beverages plant-based-beverages plant-based-milk-alternatives coconut-milks", c.STAPLES),
    ("frozen-foods meals pizzas", c.FROZEN), ("nuts plant-based-foods", c.SNACKS),
    ("snacks sweet-snacks cocoa-and-its-products chocolates", c.SNACKS), ("something-new", ""), ("", "")])
def test_tags(tags, category):
    assert sorting.by_tags([f"en:{t}" for t in tags.split()]) == category


def test_sorter_uses_products_then_claude_and_asks_only_once(store, fake, monkeypatch):
    asked = []

    def lookup(code):
        asked.append(code)
        return {"categories": ["en:snacks"]}

    monkeypatch.setattr(off, "lookup", lookup)
    knabber, grass, voucher, odd = (store.ensure(n) for n in ("Knabberzeug", "Zitronengras", "Gutschein", "Dings"))
    store.link_product(TOFU, knabber, {"name": "Knabberzeug"})
    assert store.unsorted_added.is_set()
    server.App(store, {"claude_api_key": "k", "claude_model": "m"}).sorter.process()
    assert [store.article(i)["category"] for i in (knabber, grass, voucher, odd)] == [
        c.SNACKS, c.PRODUCE, c.OTHER, c.OTHER]
    assert store.article(grass)["counting"] == "loose"
    assert [a["name"] for a in store.unsorted()] == ["Dings"]  # an invalid answer is not accepted
    calls = len(fake.prompts)
    store.sort_article(odd, c.OTHER)
    server.App(store, {"claude_api_key": "k", "claude_model": "m"}).sorter.process()
    assert (asked, len(fake.prompts)) == ([TOFU], calls)


def test_without_key_nothing_is_sent_and_articles_stay_unsorted(store, fake):
    store.ensure("Zitronengras")
    server.App(store, {"claude_api_key": ""}).sorter.process()
    assert (fake.prompts, len(store.unsorted())) == ([], 1)


def test_choice_of_the_user_stays(store):
    thing = store.ensure("Dings")
    store.update(thing, {"category": c.SNACKS})
    store.update(thing, {"category": c.OTHER})
    store.sort_article(thing, c.DRINKS)
    assert (store.article(thing)["category"], store.unsorted()) == (c.OTHER, [])


def test_scanned_product_brings_its_category(store, monkeypatch):
    monkeypatch.setattr(off, "lookup", lambda code: {
        "name": "Zack", "generic": "", "brand": "", "size": "", "vegan": "vegan",
        "categories": ["en:biscuits-and-cakes"]})
    app = server.App(store, {"claude_api_key": ""})
    found = app.scan({"barcode": PENNE, "mode": "add"}, "")
    result = app.confirm({"barcode": PENNE, "mode": "add", "name": "Zack", "product": found["product"]}, "")
    assert result["article"]["category"] == c.SNACKS
    forged = {"name": "x", "category": "Erfunden"}
    result = app.confirm({"barcode": TOFU, "mode": "add", "name": "Dings", "product": forged}, "")
    assert result["article"]["category"] == c.OTHER


def test_update_from_the_previous_version(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    for script in MIGRATIONS[:4]:
        db.executescript(script)
    db.execute("PRAGMA user_version = 4")
    db.executemany("INSERT INTO articles (id, name, key, category, counting, quantity) VALUES (?, ?, ?, ?, ?, 1)", [
        (1, "Windeln", "windeln", c.HOUSEHOLD, "pack"), (2, "Katzenstreu", "katzenstreu", c.HOUSEHOLD, "pack"),
        (3, "Bananen", "bananen", c.PRODUCE, "loose"), (4, "Plätzchen", "plätzchen", c.OTHER, "pack"),
        (5, "Seife", "seife", c.HOUSEHOLD, "pack")])
    db.execute("INSERT INTO bookings (id, ts, article_id, delta, reason) VALUES (1, 1, 3, 1, 'add')")
    db.commit()
    db.close()
    store = Store(path)
    server.App(store, {}).sorter.process()
    assert [store.article(i)["category"] for i in range(1, 6)] == [c.BABY, c.PETS, c.PRODUCE, c.SNACKS, c.HOUSEHOLD]
    assert store.article(3)["low"] is False
    assert store.undo(1)["article"]["quantity"] == 0
    store.close()


# ---------- Traffic light ----------
def test_running_out_and_back(store):
    bananas = store.ensure("Bananen")
    store.book(bananas, "add")
    low = store.book(bananas, "low")
    assert (low["article"]["low"], low["article"]["quantity"], low["article"]["missing"]) == (True, 1, False)
    gone = store.book(bananas, "use")
    assert (gone["article"]["low"], gone["article"]["missing"]) == (False, True)
    assert store.undo(gone["booking"])["article"]["low"] is True
    assert store.book(bananas, "add")["article"]["low"] is False  # bought again
    assert store.history()[0]["reason"] == "add"
    first = store.book(store.ensure("Kiwis"), "low")
    assert first["article"]["quantity"] == 1  # directly from "leer"
    undone = store.undo(first["booking"])["article"]
    assert (undone["quantity"], undone["low"]) == (0, False)


def test_running_out_only_without_a_number(store):
    penne = store.ensure("Penne")
    with pytest.raises(server.StoreError):
        store.book(penne, "low")
    bananas = store.ensure("Bananen")
    store.book(bananas, "low")
    assert store.update(bananas, {"counting": "pack"})["low"] is False


# ---------- Number of packages after a scan ----------
def test_change_amount_of_a_booking(store):
    penne = store.ensure("Penne")
    store.book(penne, "add", 2)
    app = server.App(store, {})
    scan = app.book(penne, {"reason": "add"}, "")["booking"]
    result = app.change_amount(scan, {"amount": 3})
    assert (result["delta"], result["article"]["quantity"]) == (3, 5)
    assert app.change_amount(scan, {"amount": 2})["article"]["quantity"] == 4
    assert [b["delta"] for b in store.history()] == [2, 2]
    assert app.undo(scan)["article"]["quantity"] == 2
    used = app.book(penne, {"reason": "use"}, "")["booking"]
    result = app.change_amount(used, {"amount": 9})
    assert (result["delta"], result["article"]["quantity"], result["article"]["missing"]) == (-2, 0, True)
    for bad in (0, -1, 1000):
        with pytest.raises(server.StoreError):
            app.change_amount(used, {"amount": bad})
    with pytest.raises(server.BadRequestError):
        app.change_amount(used, {"amount": "2"})
    with pytest.raises(server.NotFoundError):
        app.change_amount(scan, {"amount": 2})  # already undone
    loose = store.book(store.ensure("Bananen"), "add")["booking"]
    with pytest.raises(server.StoreError):
        app.change_amount(loose, {"amount": 2})
