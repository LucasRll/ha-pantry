import sqlite3
import time

import pytest

import fake_ha
import server
import shopping
import store as store_module
from fake_ha import BRING, PICNIC, FakeHA
from ha import HAError, HomeAssistant
from quantity import parse_quantity
from store import Store, StoreError

TOFU = "4012359114303"


@pytest.fixture
def fake():
    return FakeHA()


@pytest.fixture
def app(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(shopping, "REFRESH_WAIT_S", 0)
    monkeypatch.setattr(shopping, "RELOAD_WAIT_S", 0)
    httpd = fake_ha.serve(fake)
    store = Store(tmp_path / "p.db")
    app = server.App(store, {"claude_api_key": ""}, HomeAssistant(f"http://127.0.0.1:{httpd.server_port}/api", "t"))
    app.shopping.connect(BRING, PICNIC)
    yield app
    store.close()
    httpd.shutdown()
    httpd.server_close()


def add(app, text):
    return [r["article"]["id"] for r in app.add({"text": text}, "")["results"]]


def use(app, article_id):
    result = app.book(article_id, {"reason": "use"}, "")
    app.shopping.process()
    return result


def sync(app, *names, quantity=1):
    items = app.shopping.overview()["items"]
    app.shopping.start_sync({i["uid"]: quantity for i in items if i["name"] in names})
    end = time.monotonic() + 5
    while app.shopping.sync_status()["running"]:
        assert time.monotonic() < end
        time.sleep(0.01)
    return app.shopping.sync_status()


# ---------- Setup ----------
def test_setup_offers_only_matching_lists(app):
    setup = app.shopping.setup()
    assert [c["id"] for c in setup["bring"]] == [BRING]
    assert [c["id"] for c in setup["picnic"]] == [PICNIC]
    with pytest.raises(StoreError):
        app.shopping.connect("todo.putzplan", "")


def test_nothing_is_written_before_connecting(app, fake):
    app.store.set_setting("bring", "")
    use(app, add(app, "Penne")[0])
    assert fake.items == []
    app.shopping.connect(BRING, PICNIC)
    app.shopping.process()
    assert fake.items == []  # what was missing before is offered, not added
    article = app.state()["articles"][0]
    assert (article["missing"], article["list"]) == (True, "none")
    app.request({"articles": [article["id"]]})
    assert fake.open() == {"Penne": ""}


# ---------- Inventory -> Bring! ----------
def test_used_up_goes_on_the_list_and_undo_removes_it(app, fake):
    penne, = add(app, "Penne")
    result = use(app, penne)
    assert result["listed"] is True
    assert fake.open() == {"Penne": ""}
    app.undo(result["booking"])
    app.shopping.process()
    assert fake.items == []


def test_undo_before_the_list_was_written(app, fake):
    penne, = add(app, "Penne")
    app.undo(app.book(penne, {"reason": "use"}, "")["booking"])
    app.shopping.process()
    assert fake.items == []


def test_no_duplicate_and_foreign_entries_stay(app, fake):
    fake.put("Möhren", "für Suppe")
    carrots, = add(app, "Karotten")
    # The purchase is checked off when the article is put away
    app.shopping.process()
    assert fake.open() == {}
    fake.put("Möhren", "für Suppe")
    result = use(app, carrots)
    assert fake.open() == {"Möhren": "für Suppe"}
    app.undo(result["booking"])
    app.shopping.process()
    assert fake.open() == {"Möhren": "für Suppe"}


def test_put_away_checks_off(app, fake):
    penne, = add(app, "Penne")
    use(app, penne)
    add(app, "Penne")
    app.shopping.process()
    assert [i["status"] for i in fake.items] == ["completed"]


def test_running_out_is_only_put_on_the_list_by_request(app, fake):
    bananas = add(app, "Bananen")[0]
    app.book(bananas, {"reason": "low"}, "")
    app.shopping.process()
    assert fake.items == []
    app.request({"articles": [bananas]})
    assert [i["summary"] for i in fake.items] == ["Bananen"]
    app.book(bananas, {"reason": "add"}, "")  # bought
    app.shopping.process()
    assert fake.items[0]["status"] == "completed"


def test_more_packages_after_a_scan_reach_the_list(app, fake):
    penne = add(app, "3x Penne")[0]
    booking = use(app, penne)["booking"]
    assert fake.items == []
    assert app.change_amount(booking, {"amount": 3})["listed"] is True
    app.shopping.process()
    assert [i["summary"] for i in fake.items] == ["Penne"]
    app.change_amount(booking, {"amount": 2})  # corrected, one is left
    app.shopping.process()
    assert [i for i in fake.items if i["status"] == "needs_action"] == []


def test_missing_amount_is_written_and_updated(app, fake):
    penne, = add(app, "3x Penne")
    app.update(penne, {"min_stock": 3})
    use(app, penne)
    assert fake.open() == {"Penne": ""}
    use(app, penne)
    assert fake.open() == {"Penne": "2x"}


@pytest.mark.parametrize("rule", ["ask", "never"])
def test_restock_rule(app, fake, rule):
    penne, = add(app, "Penne")
    app.update(penne, {"restock": rule})
    use(app, penne)
    assert fake.items == []


def test_entry_removed_by_a_person_does_not_come_back(app, fake):
    penne, = add(app, "Penne")
    use(app, penne)
    fake.items.clear()
    app.shopping.process()
    app.shopping.process()
    assert fake.items == []


def test_change_is_kept_while_home_assistant_is_away(app, fake):
    penne, = add(app, "Penne")
    fake.fail["todo.add_item"] = 500
    use(app, penne)
    assert app.shopping.error
    assert app.state()["articles"][0]["list"] == "pending"
    fake.fail.clear()
    app.shopping.process()
    assert (fake.open(), app.shopping.error) == ({"Penne": ""}, "")
    assert app.state()["articles"][0]["list"] == "bring"


def test_change_is_kept_while_the_list_is_unavailable(app, fake):
    penne, = add(app, "Penne")
    fake.gone = BRING
    use(app, penne)
    assert (fake.items, app.state()["articles"][0]["list"]) == ([], "pending")
    fake.gone = ""
    app.shopping.process()
    assert fake.open() == {"Penne": ""}


def test_disconnect(app, fake):
    app.shopping.connect("", "")
    assert app.shopping.overview() == {"connected": False}
    use(app, add(app, "Penne")[0])
    assert fake.items == []
    with pytest.raises(StoreError):
        app.shopping.connect("", PICNIC)


# ---------- Bring! -> Picnic ----------
def buy_tofu(app):
    tofu = app.store.ensure("Räuchertofu")
    app.store.link_product(TOFU, tofu, {"name": "Räuchertofu Taifun"})
    app._book(tofu, "add", barcode=TOFU)
    use(app, tofu)
    return tofu


def test_last_product_is_ordered_by_barcode(app, fake):
    fake.known_barcodes = {TOFU}
    tofu = buy_tofu(app)
    job = sync(app, "Räuchertofu", quantity=2)
    assert (job["results"][0]["status"], job["results"][0]["via"]) == ("done", "Räuchertofu Taifun")
    assert fake.cart == job["cart"] == [f"Barcode {TOFU}"] * 2
    assert fake.open() == {}
    assert app.state()["articles"][0]["list"] == "ordered"
    use(app, tofu)
    assert fake.open() == {}  # already on its way
    app._book(tofu, "add")
    assert app.state()["articles"][0]["list"] == "none"


def test_unknown_barcode_falls_back_to_the_search_term(app, fake):
    tofu = buy_tofu(app)
    app.set_term({"name": "Räuchertofu", "search": "Tofu geräuchert Bio"})
    assert app.store.article(tofu)["picnic_by"] == "barcode"
    assert sync(app, "Räuchertofu")["results"][0]["status"] == "done"
    assert fake.cart == ["Treffer für Tofu geräuchert Bio"]


def test_search_can_be_preferred(app, fake):
    fake.known_barcodes = {TOFU}
    buy_tofu(app)
    app.set_term({"name": "Räuchertofu", "search": "Tofu", "by": "search"})
    sync(app, "Räuchertofu")
    assert fake.cart == ["Treffer für Tofu"]


def test_unclear_failure_does_not_add_twice(app, fake):
    buy_tofu(app)
    fake.fail["picnic.add_product"] = 500
    assert sync(app, "Räuchertofu")["results"][0]["status"] == "error"
    assert (fake.cart, fake.open()) == ([], {"Räuchertofu": ""})


def test_milk_needs_a_search_term(app, fake):
    fake.put("Milch")
    assert app.shopping.overview()["items"][0]["needs_term"] is True
    assert sync(app, "Milch")["results"][0]["status"] == "not_found"
    app.set_term({"name": "Milch", "search": "Haferdrink"})
    assert app.shopping.overview()["items"][0]["needs_term"] is False
    sync(app, "Milch")
    assert fake.cart == ["Treffer für Haferdrink"]


def test_terms_for_other_entries(app):
    app.set_term({"name": "Getränke", "search": "Cola"})
    assert app.store.terms() == [{"name": "Getränke", "search": "Cola"}]
    app.set_term({"name": "getränke", "search": ""})
    assert app.store.terms() == []


def test_not_found_stays_on_the_list(app, fake):
    fake.put("Gutschein")
    fake.put("Penne", "2 Packungen")
    fake.put("Senf")
    assert [i["quantity"] for i in app.shopping.overview()["items"]] == [1, 2, 1]
    job = sync(app, "Gutschein", "Penne")
    assert [r["status"] for r in job["results"]] == ["not_found", "done"]
    assert set(fake.open()) == {"Gutschein", "Senf"}
    assert app.store.syncs()[0]["results"] == job["results"]


def test_dropped_connection_is_repaired_before_the_transfer(app, fake):
    fake.put("Penne")
    fake.stale = True
    assert sync(app, "Penne")["results"][0]["status"] == "done"
    names = [c[0] for c in fake.calls]
    assert names.count("homeassistant.update_entity") >= 2
    assert "homeassistant.reload_config_entry" not in names


def test_picnic_down_transfers_nothing(app, fake, monkeypatch):
    fake.put("Penne")
    monkeypatch.setattr(app.shopping.ha, "available", lambda entity: False)
    job = sync(app, "Penne")
    assert (job["results"], fake.open()) == ([], {"Penne": ""})
    assert "nicht erreichbar" in job["error"]


def test_notification(app, fake):
    app.shopping.notification = True
    app.shopping.notify_service = "notify.handy"
    fake.put("Penne")
    sync(app, "Penne")
    end = time.monotonic() + 2
    while not any(c[0] == "notify.handy" for c in fake.calls) and time.monotonic() < end:
        time.sleep(0.01)
    assert {"persistent_notification.create", "notify.handy"} <= {c[0] for c in fake.calls}


def test_offline_error_is_readable():
    with pytest.raises(HAError, match="nicht erreichbar"):
        HomeAssistant("http://127.0.0.1:9/api", "t").items(BRING)


@pytest.mark.parametrize(("text", "expected"), [
    ("", 1), (None, 1), ("2", 2), ("2x", 2), ("x3", 3), ("× 4", 4), ("3 Stück", 3), ("2 Dosen", 2), ("4 Pck.", 4),
    ("500 g", 1), ("1,5 l", 1), ("bio", 1), ("0", 1), ("99", 10)])
def test_parse_quantity(text, expected):
    assert parse_quantity(text, 10) == expected


# ---------- Update from 0.1.0 ----------
def test_database_of_the_first_version_is_updated(tmp_path):
    db = sqlite3.connect(tmp_path / "p.db")
    db.executescript(store_module.MIGRATIONS[0] + "PRAGMA user_version = 1;")
    db.execute("INSERT INTO articles (name, key, category, counting, quantity)"
               " VALUES ('Penne', 'penne', 'Vorrat', 'pack', 2)")
    db.commit()
    db.close()
    for _ in range(2):  # the second start must not migrate again
        store = Store(tmp_path / "p.db")
        article = store.articles()[0]
        assert (article["name"], article["quantity"], article["picnic_by"]) == ("Penne", 2, "barcode")
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == len(store_module.MIGRATIONS)
        store.close()
