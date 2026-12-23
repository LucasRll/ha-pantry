import time

import pytest

import catalog
import claude
import cook
import fake_services
import kitchen
import server
from store import NotFoundError, Store, StoreError
from tandoor import TandoorError


@pytest.fixture
def fake():
    return fake_services.FakeServices()


@pytest.fixture
def make(tmp_path, fake, monkeypatch):
    httpd = fake_services.serve(fake)
    base = f"http://127.0.0.1:{httpd.server_port}"
    monkeypatch.setattr(claude, "API_URL", f"{base}/v1/messages")
    stores = []

    def build(**changes):
        options = server.load_options(tmp_path / "none.json") | {
            "claude_api_key": "k", "tandoor_url": base, "tandoor_token": "t"} | changes
        stores.append(Store(tmp_path / "p.db"))
        return server.App(stores[-1], options)
    yield build
    for store in stores:
        store.close()
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def app(make):
    app = make()
    app.add({"text": "Penne, Räuchertofu, Hafermilch, Shampoo"}, "")
    return app


def until(check):
    end = time.monotonic() + 5
    while not (result := check()):
        assert time.monotonic() < end
        time.sleep(0.01)
    return result


def ideas(app, **wishes):
    app.kitchen.start(wishes)
    return until(lambda: (s := app.kitchen.status()) and not s["running"] and s)


def recipe(app, ident, refresh=False):
    first = app.kitchen.recipe(ident, refresh)
    return first if not first["running"] else until(
        lambda: (r := app.kitchen.recipe(ident, False)) and not r["running"] and r)


def test_only_food_that_is_there_goes_to_claude(app, fake):
    app.book(app.store.find("Penne"), {"reason": "use"}, "")
    assert app.kitchen.pantry() == ["Milch (Pflanzendrink)", "Räuchertofu"]
    ideas(app, mode="buy", servings=3, time="30")
    prompt = fake.prompts[0]["messages"][0]["content"]
    assert "- Räuchertofu" in prompt
    assert "Shampoo" not in prompt
    assert "Portionen: 3" in prompt
    assert "vegan" in fake.prompts[0]["system"]


def test_ideas_from_both_sources(app, fake):
    status = ideas(app, mode="buy")
    assert [(r["title"], r["matched"]) for r in status["own"]] == [("Nudelauflauf", ["Penne"])]
    assert [s["title"] for s in status["suggestions"]] == ["Penne mit Räuchertofu", "Linsencurry"]
    assert status["suggestions"][1]["source_url"] == ""  # no javascript: links
    assert "Nudelauflauf" in fake.prompts[0]["messages"][0]["content"]  # not suggested twice


def test_ideas_survive_a_restart(app, make):
    before = ideas(app)["suggestions"]
    assert make().kitchen.status()["suggestions"] == before


def test_errors_are_shown_and_do_not_block(app, fake):
    fake.status = 401
    assert "API-Key ist ungültig" in ideas(app)["error"]
    fake.status = 200
    status = ideas(app)
    assert (status["error"], len(status["suggestions"])) == ("", 2)


def test_tandoor_failure_does_not_stop_claude(app, monkeypatch):
    def fail(*args, **kwargs):
        raise TandoorError("weg")
    monkeypatch.setattr(app.kitchen.tandoor, "search", fail)
    status = ideas(app)
    assert (status["own_error"], len(status["suggestions"])) == ("weg", 2)


def test_only_one_search_at_a_time(app, fake):
    fake.delay = 0.3
    app.kitchen.start({})
    with pytest.raises(StoreError):
        app.kitchen.start({})
    until(lambda: not app.kitchen.status()["running"])


def test_missing_configuration_and_empty_pantry(make):
    with pytest.raises(StoreError, match="Konfiguration"):
        make(claude_api_key="", tandoor_token="").kitchen.start({})
    with pytest.raises(StoreError, match="leer"):
        make().kitchen.start({})


def test_recipe_is_written_once_and_marked_with_the_current_stock(app, fake):
    ident = ideas(app)["suggestions"][0]["id"]
    first = recipe(app, ident)["recipe"]
    have = {i["name"]: (i["have"], i["article"]) for i in first["ingredients"]}
    assert have == {"Penne": (True, "Penne"), "Räuchertofu (gewürfelt)": (True, "Räuchertofu"),
                    "Oregano": (True, ""), "Salz": (True, ""), "Basilikum (frisch)": (False, "")}
    app.book(app.store.find("Penne"), {"reason": "use"}, "")
    count = len(fake.prompts)
    assert app.kitchen.status()["suggestions"][0]["ready"] is True
    assert recipe(app, ident)["recipe"]["ingredients"][0]["have"] is False
    assert len(fake.prompts) == count
    recipe(app, ident, refresh=True)
    assert len(fake.prompts) == count + 1


def test_failed_recipe_can_be_tried_again(app, fake):
    ident = ideas(app)["suggestions"][0]["id"]
    fake.status = 529
    with pytest.raises(StoreError, match="überlastet"):
        recipe(app, ident)
    fake.status = 200
    assert recipe(app, ident)["recipe"]["steps"]
    with pytest.raises(NotFoundError):
        app.kitchen.recipe("weg", False)


def test_save_in_tandoor_only_once(app, fake):
    ident = ideas(app)["suggestions"][0]["id"]
    with pytest.raises(StoreError):
        app.kitchen.save(ident)
    recipe(app, ident)
    assert app.kitchen.save(ident)["duplicate"] is False
    assert app.kitchen.save(ident)["duplicate"] is True
    assert len(fake.saved) == 1
    assert fake.saved[0]["keywords"] == [{"name": "KI-Vorschlag"}]
    assert fake.saved[0]["steps"][0]["ingredients"][0]["food"] == {"name": "Penne"}


def test_missing_ingredients_go_to_bring(app, monkeypatch):
    ident = ideas(app)["suggestions"][0]["id"]
    recipe(app, ident)
    with pytest.raises(StoreError, match="Bring-Liste"):
        app.buy_missing({"source": "claude", "id": ident})
    app.store.set_setting("bring", "todo.x")
    monkeypatch.setattr(app.shopping, "process", lambda: None)
    assert app.buy_missing({"source": "claude", "id": ident}) == {"names": ["Basilikum"]}
    assert app.store.shopping()[app.store.find("Basilikum")]["pending"] == "add"
    assert app.buy_missing({"source": "tandoor", "id": "7"}) == {"names": ["Tomaten"]}


def test_own_recipe(app):
    found = app.kitchen.own_recipe(7)["recipe"]
    assert [(i["amount"], i["name"], i["have"]) for i in found["ingredients"]] == [
        ("400 g", "Penne", True), ("3", "Tomaten (reif)", False)]


def test_used_up_after_cooking(app):
    result = app.used({"articles": [app.store.find("Penne")]}, "Lucas")["results"][0]
    assert result["article"]["missing"] is True
    app.undo(result["booking"])
    assert app.store.article(app.store.find("Penne"))["quantity"] == 1


@pytest.mark.parametrize(("article", "general", "expected"), [
    ("räuchertofu", "tofu", True), ("rispentomaten", "tomaten", True), ("penne", "nudeln", True),
    ("basmatireis", "reis", True), ("milchreis", "reis", False), ("erdnussbutter", "butter", False),
    ("kokosmilch", "milch", False), ("röstzwiebeln", "zwiebeln", False)])
def test_varieties(article, general, expected):
    assert kitchen._is_variety(article, general) is expected


def test_wishes_are_checked():
    assert kitchen.clean_prefs({"time": "x", "kind": "bake", "servings": 99, "mode": 1}) == {
        "time": "any", "kind": "bake", "taste": "any", "mode": "pantry", "servings": 12}
    assert set(cook.TIME_TEXT) == {"20", "30", "45", "60", "any"}
    assert catalog.HOUSEHOLD in catalog.CATEGORIES
