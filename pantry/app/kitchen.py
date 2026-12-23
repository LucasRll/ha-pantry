"""Cooking: recipe ideas from the inventory, full recipes and what was used up afterwards.

Claude needs up to a minute or more. All requests to it run in the background, so the phone may lock its
screen meanwhile and the result is still there afterwards.
"""

import contextlib
import hashlib
import json
import logging
import threading
import uuid

import catalog
import cook
import names
from claude import ClaudeError
from store import NotFoundError, Store, StoreError
from tandoor import Tandoor, TandoorError

log = logging.getLogger("pantry.kitchen")

# A recipe that asks for the general article can also be cooked with these varieties
_NOODLES = {"penne", "spaghetti", "fusilli", "farfalle", "rigatoni", "linguine", "tagliatelle"}
_VARIETIES = ("tofu", "tomaten", "kartoffeln", "bohnen", "linsen", "zwiebeln", "reis")
_NOT_A_VARIETY = {"milchreis", "passierte tomaten", "getrocknete tomaten", "röstzwiebeln", "frühlingszwiebeln"}


def _is_variety(article: str, general: str) -> bool:
    if general in ("nudeln", "pasta"):
        return article in _NOODLES
    return general in _VARIETIES and article.endswith(general) and article not in _NOT_A_VARIETY


def make_tandoor(options: dict) -> Tandoor | None:
    url, token = str(options.get("tandoor_url") or "").strip(), str(options.get("tandoor_token") or "").strip()
    if not url or not token:
        return None
    try:
        return Tandoor(url if "://" in url else f"http://{url}", token, str(options.get("tandoor_keyword") or ""))
    except ValueError as err:
        log.error("%s", err)
        return None


def clean_prefs(body: dict) -> dict:
    def choice(key: str, allowed: dict | tuple, default: str) -> str:
        value = str(body.get(key))
        return value if value in allowed else default
    servings = body.get("servings")
    return {"time": choice("time", cook.TIME_TEXT, "any"), "kind": choice("kind", cook.KIND_TEXT, "any"),
            "taste": choice("taste", cook.TASTE_TEXT, "any"), "mode": choice("mode", ("pantry", "buy"), "pantry"),
            "servings": max(1, min(servings, 12)) if type(servings) is int else 2}


class Kitchen:
    def __init__(self, store: Store, options: dict) -> None:
        self.store = store
        self.options = options
        self.tandoor = make_tandoor(options)
        self.lock = threading.Lock()
        saved = store.setting("ideas")
        self.ideas: dict = {"own": [], "suggestions": [], "prefs": {}, "error": "", "own_error": ""}
        if saved:
            self.ideas |= json.loads(saved)
        self.ideas |= {"running": False, "stage": ""}
        self.writing: dict[str, str] = {}  # recipe key -> "" while running, otherwise the error

    # ---------- Inventory ----------
    def _stock(self) -> list[dict]:
        return [a for a in self.store.articles() if a["quantity"] > 0 and a["category"] not in catalog.NOT_FOR_COOKING]

    def pantry(self) -> list[str]:
        # The household drinks plant-based milk only; Claude should not have to guess that
        return ["Milch (Pflanzendrink)" if a["name"] == names.PLANT_DRINK_ARTICLE else a["name"]
                for a in self._stock()]

    def _annotate(self, recipe: dict) -> dict:
        """Marks what is there. Done on every view, because the stock changes while a recipe is stored."""
        stock = {a["id"]: a for a in self._stock()}
        by_key = {names.key(a["name"]): a for a in stock.values()}
        basics = [names.key(b) for b in str(self.options.get("pantry_basics") or "").split(",") if names.key(b)]
        ingredients = []
        for item in recipe["ingredients"]:
            article = self._find([item.get("article") or "", item["name"]], stock, by_key)
            keys = {names.key(item.get("article") or ""), names.key(item["name"].partition("(")[0])}
            basic = any(k == b or f" {b} " in f" {k} " for k in keys if k for b in basics)
            ingredients.append({"amount": item["amount"], "name": item["name"],
                                "have": bool(article) or basic or item.get("basic", False),
                                "article_id": article["id"] if article else None,
                                "article": article["name"] if article else ""})
        return {**recipe, "ingredients": ingredients}

    def _find(self, texts: list[str], stock: dict[int, dict], by_key: dict[str, dict]) -> dict | None:
        cleaned = [t.partition("(")[0].strip() for t in texts if t.strip()]
        for text in cleaned:
            article_id = self.store.find(text)
            if article_id in stock:
                return stock[article_id]
        for text in cleaned:
            words = names.key(text)
            for k, article in by_key.items():
                if f" {k} " in f" {words} " or _is_variety(k, words):
                    return article
        return None

    # ---------- Ideas ----------
    def status(self) -> dict:
        with self.lock:
            ideas = dict(self.ideas)
        suggestions = [{**s, "ready": self.store.recipe(s["key"]) is not None} for s in ideas["suggestions"]]
        return {**ideas, "suggestions": suggestions, "pantry_count": len(self._stock()),
                "claude": bool(self.options.get("claude_api_key")), "tandoor": self.tandoor is not None,
                "basics": str(self.options.get("pantry_basics") or "")}

    def start(self, body: dict) -> dict:
        prefs = clean_prefs(body)
        if not self.options.get("claude_api_key") and not self.tandoor:
            raise StoreError("Trage zuerst im Reiter „Konfiguration“ den Claude API-Schlüssel oder Tandoor ein.")
        pantry = self.pantry()
        if not pantry:
            raise StoreError("Der Vorrat ist leer. Räume zuerst etwas ein.")
        with self.lock:
            if self.ideas["running"]:
                raise StoreError("Es werden schon Ideen gesucht.")
            self.ideas = {"running": True, "stage": "", "prefs": prefs, "own": [], "suggestions": [],
                          "error": "", "own_error": ""}
        threading.Thread(target=self._search, args=(prefs, pantry), daemon=True).start()
        return self.status()

    def _set(self, **values: object) -> None:
        with self.lock:
            self.ideas.update(values)

    def _search(self, prefs: dict, pantry: list[str]) -> None:
        try:
            own: list[dict] = []
            if self.tandoor:
                self._set(stage="tandoor")
                try:
                    minutes = None if prefs["time"] == "any" else int(prefs["time"])
                    own = self.tandoor.search([p.partition(" (")[0] for p in pantry], minutes, kind=prefs["kind"],
                                              taste=prefs["taste"])
                    self._set(own=own)
                except TandoorError as err:
                    self._set(own_error=str(err))
            if self.options.get("claude_api_key"):
                self._set(stage="claude")
                found = cook.suggest(self.options, pantry, **prefs, avoid=[r["title"] for r in own])
                self._set(suggestions=[{**s, "id": uuid.uuid4().hex[:12], "key": self._key(s, prefs)}
                                       for s in found])
        except ClaudeError as err:
            self._set(error=str(err))
        except Exception:  # the search must never stay in the state "running"
            log.exception("Searching for ideas failed")
            self._set(error="Interner Fehler. Details stehen im Protokoll der App.")
        finally:
            self._set(running=False, stage="")
            with self.lock:
                saved = {k: v for k, v in self.ideas.items() if k not in ("running", "stage")}
            with contextlib.suppress(Exception):
                self.store.set_setting("ideas", json.dumps(saved, ensure_ascii=False))

    def _key(self, suggestion: dict, prefs: dict) -> str:
        raw = [suggestion["title"].casefold(), suggestion["source_url"], prefs["servings"], prefs["mode"],
               self.options.get("recipe_model")]
        return hashlib.sha256(json.dumps(raw).encode()).hexdigest()[:24]

    def _suggestion(self, ident: str) -> tuple[dict, dict]:
        with self.lock:
            for s in self.ideas["suggestions"]:
                if s["id"] == ident:
                    return s, self.ideas["prefs"]
        raise NotFoundError("Diesen Vorschlag gibt es nicht mehr.")

    # ---------- Recipes ----------
    def recipe(self, ident: str, refresh: bool) -> dict:
        """Returns the recipe, or {"running": True} while Claude is writing it. The app asks again then."""
        suggestion, prefs = self._suggestion(ident)
        key = suggestion["key"]
        with self.lock:
            error = self.writing.get(key)
            if error == "":
                return {"running": True}
            if error:
                del self.writing[key]
                raise StoreError(error)
            stored = None if refresh else self.store.recipe(key)
            if stored is None:
                self.writing[key] = ""
        if stored:
            return {"running": False, "created": stored["created"], "recipe": self._annotate(stored["recipe"])}
        threading.Thread(target=self._write, args=(suggestion, prefs), daemon=True).start()
        return {"running": True}

    def _write(self, suggestion: dict, prefs: dict) -> None:
        error = "Interner Fehler. Details stehen im Protokoll der App."
        try:
            facts = {k: v for k, v in suggestion.items() if k not in ("id", "key")}
            self.store.save_recipe(suggestion["key"], cook.recipe(self.options, facts, self.pantry(),
                                                                  prefs["servings"], prefs["mode"]))
            error = ""
        except ClaudeError as err:
            error = str(err)
        except Exception:
            log.exception("Writing the recipe failed")
        with self.lock:
            if error:
                self.writing[suggestion["key"]] = error
            else:
                self.writing.pop(suggestion["key"], None)

    def own_recipe(self, recipe_id: int) -> dict:
        if not self.tandoor:
            raise StoreError("Tandoor ist nicht eingerichtet.")
        return {"recipe": self._annotate(self.tandoor.get_recipe(recipe_id))}

    def save(self, ident: str) -> dict:
        """Saves a recipe written by Claude in Tandoor."""
        if not self.tandoor:
            raise StoreError("Tandoor ist nicht eingerichtet.")
        suggestion, _ = self._suggestion(ident)
        stored = self.store.recipe(suggestion["key"])
        if stored is None:
            raise StoreError("Bitte das Rezept zuerst öffnen.")
        return self.tandoor.save(stored["recipe"], suggestion["description"])

    def shopping_name(self, item: dict) -> str:
        """Article name for an ingredient that has to be bought."""
        return names.clean((str(item.get("article") or "") or str(item.get("name") or "")).partition("(")[0])

    def missing(self, recipe: dict) -> list[str]:
        raw = recipe["ingredients"]
        marked = self._annotate(recipe)["ingredients"]
        found = [self.shopping_name(r) for r, m in zip(raw, marked, strict=True) if not m["have"]]
        return list({names.key(n): n for n in found if names.key(n)}.values())

    def raw_recipe(self, source: str, ident: str) -> dict:
        if source == "tandoor":
            if not self.tandoor or not ident.isdecimal():
                raise StoreError("Tandoor ist nicht eingerichtet.")
            return self.tandoor.get_recipe(int(ident))
        stored = self.store.recipe(self._suggestion(ident)[0]["key"])
        if stored is None:
            raise StoreError("Bitte das Rezept zuerst öffnen.")
        return stored["recipe"]

