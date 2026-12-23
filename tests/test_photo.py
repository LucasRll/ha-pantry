import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import claude
import server
import vision
from fake_services import FakeServices, serve
from store import PHOTOS_PER_ARTICLE, Store, StoreError

PHOTOS = Path(__file__).parent / "photos"


@pytest.fixture(scope="module")
def model():
    return vision.Model()


@pytest.fixture
def app(tmp_path, model, monkeypatch):
    fake = FakeServices()
    http = serve(fake)
    monkeypatch.setattr(claude, "API_URL", f"http://127.0.0.1:{http.server_port}/v1/messages")
    store = Store(tmp_path / "pantry.db")
    app = server.App(store, {"claude_api_key": "k", "claude_model": "m", "photo_claude": True})
    app.vision.model = model
    app.fake = fake
    yield app
    store.close()
    http.shutdown()


def shoot(app, name="bananas"):
    return app.photo({"image": base64.b64encode((PHOTOS / f"{name}.jpg").read_bytes()).decode()})


def test_fruit_and_packages(app):
    result = shoot(app)
    assert (result["names"][0], result["sure"], result["package"], result["note"]) == ("Bananen", True, False, "")
    assert shoot(app, "package")["package"] is True
    assert app.store.articles() == []  # nothing is booked without a confirmation


def test_onnxruntime_does_not_send_usage_data():
    """The variable only works if it is set before the library is loaded."""
    code = ("import os, sys, vision; assert 'onnxruntime' not in sys.modules;"
            " vision.Model(); print(os.environ['ORT_DISABLE_TELEMETRY'])")
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    result = subprocess.run([sys.executable, "-c", code], env=env, cwd=Path(vision.__file__).parent,  # noqa: S603
                            capture_output=True, text=True, check=True)
    assert (result.stdout.strip(), "telemetry" in result.stderr) == ("1", False)


def test_every_label_is_a_known_article(model):
    labels = [name for name in model.labels["known"] + model.labels["extra"] if name]
    assert {name: server.names.exact(name, {}).name for name in labels} == {name: name for name in labels}
    assert {server.names.category_for(name) for name in labels} == {server.catalog.PRODUCE}


def test_booking_and_learning(app):
    """A confirmed name wins the next time, undo and "forget" take that back."""
    first = shoot(app)
    result = app.photo_book({"photo": first["photo"], "names": ["Kochbananen"], "mode": "add"}, "Lucas")["results"][0]
    assert (result["article"]["name"], result["delta"]) == ("Kochbananen", 1)
    article = result["article"]["id"]
    assert app.store.details(article)["photos"] == 1
    again = shoot(app)
    assert (again["names"][:2], again["sure"]) == (["Kochbananen", "Bananen"], True)
    app.undo(result["booking"])
    assert shoot(app)["names"][0] == "Bananen"

    app.photo_book({"photo": again["photo"], "names": ["Kochbananen"], "mode": "use"}, "")
    assert app.store.article(article)["missing"] is True
    app.store.forget_photos(article)
    assert app.store.details(article)["photos"] == 0


def test_photo_can_only_be_booked_once_and_needs_names(app):
    token = shoot(app)["photo"]
    for bad in ([], "Bananen", [1], ["  "], ["a"] * 31):
        with pytest.raises(server.BadRequestError):
            app.photo_book({"photo": token, "names": bad, "mode": "add"}, "")
    app.photo_book({"photo": token, "names": ["Bananen"], "mode": "add"}, "")
    with pytest.raises(StoreError, match="nicht mehr da"):
        app.photo_book({"photo": token, "names": ["Bananen"], "mode": "add"}, "")
    assert len(app.store.history()) == 1


def test_renamed_article_is_suggested_with_its_own_name(app):
    ident = app.store.ensure("Bananen")
    app.store.update(ident, {"name": "Babybananen"})
    assert shoot(app)["names"][0] == "Babybananen"


def test_learned_photos_follow_a_merge_and_are_limited(app):
    a, b = app.store.ensure("Kochbananen"), app.store.ensure("Bananen")
    for number in range(PHOTOS_PER_ARTICLE + 3):
        app.store.learn_photo(a, number, b"")
    assert app.store.details(a)["photos"] == PHOTOS_PER_ARTICLE
    app.store.merge(a, b)
    assert app.store.details(b)["photos"] == PHOTOS_PER_ARTICLE
    app.store.delete(b)
    assert app.store.photos() == []


def test_claude_names_everything_on_the_photo(app):
    token = shoot(app)["photo"]
    assert app.fake.prompts == []  # the local recognition never sends anything
    assert app.vision.ask_claude(token) == {"names": ["Karotten", "Kohlrabi"]}
    image = app.fake.prompts[0]["messages"][0]["content"][0]["source"]
    assert base64.b64decode(image["data"]) == (PHOTOS / "bananas.jpg").read_bytes()
    app.photo_book({"photo": token, "names": ["Karotten", "Kohlrabi"], "mode": "add"}, "")
    assert app.store.photos() == []  # unclear which part of the photo belongs to which article
    app.fake.on_photo = []
    assert app.vision.ask_claude(shoot(app)["photo"]) == {"names": []}


def test_claude_can_be_switched_off(tmp_path):
    store = Store(tmp_path / "p.db")
    options = {"claude_api_key": "k", "claude_model": "m", "photo_claude": False}
    app = server.App(store, options)
    result = shoot(app)
    assert result["claude"] is False
    with pytest.raises(StoreError):
        app.vision.ask_claude(result["photo"])
    store.close()


def test_without_local_recognition_typing_and_claude_still_work(app, monkeypatch):
    def broken(self):
        raise ImportError("no onnxruntime")
    monkeypatch.setattr(vision.Model, "__init__", broken)
    app.vision.model = None
    result = shoot(app)
    assert (result["names"], result["sure"], result["claude"]) == ([], False, True)
    assert result["note"]
    app.photo_book({"photo": result["photo"], "names": ["Kiwis"], "mode": "add"}, "")
    assert app.store.articles()[0]["name"] == "Kiwis"


def test_unreadable_photos(app):
    for image in (None, "%%%", "", base64.b64encode(b"no picture").decode(),
                  base64.b64encode((PHOTOS / "bananas.jpg").read_bytes()[:2000]).decode()):
        with pytest.raises((server.BadRequestError, StoreError)):
            app.photo({"image": image})


def test_only_the_oldest_photos_are_dropped(app):
    tokens = [shoot(app)["photo"] for _ in range(vision.OPEN_PHOTOS + 1)]
    with pytest.raises(StoreError):
        app.vision.vector(tokens[0])
    assert app.vision.vector(tokens[1])


def test_over_http(app):
    from http.server import ThreadingHTTPServer
    from threading import Thread

    http = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app))
    Thread(target=http.serve_forever, daemon=True).start()

    def post(path, body):
        request = urllib.request.Request(f"http://127.0.0.1:{http.server_port}/api/{path}", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as err:
            return err.code, json.load(err)

    image = base64.b64encode((PHOTOS / "bananas.jpg").read_bytes() + bytes(200_000)).decode()
    status, result = post("photo", {"image": image})
    assert (status, result["names"][0]) == (200, "Bananen")
    assert post("add", {"text": "x" * 200_000})[0] == 400  # only photos may be large
    app.fake.status = 401
    status, answer = post("photo/claude", {"photo": result["photo"]})
    assert (status, "API-Key" in answer["error"]) == (502, True)
    assert post("photo/book", {"photo": result["photo"], "names": ["Bananen"], "mode": "add"})[0] == 200
    http.shutdown()
