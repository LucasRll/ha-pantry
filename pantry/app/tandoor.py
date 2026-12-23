"""Client for Tandoor Recipes 2.x (REST API with a bearer token)."""

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

from cook import int_or_none, safe_url

log = logging.getLogger("pantry.tandoor")

TIMEOUT_S = 20

KNOWN_UNITS = {
    "g", "kg", "mg", "ml", "l", "cl", "dl", "el", "tl", "msp", "prise", "prisen", "stück", "stk", "dose", "dosen",
    "bund", "zehe", "zehen", "pck", "pck.", "päckchen", "packung", "tasse", "tassen", "becher", "glas", "scheibe",
    "scheiben", "handvoll", "zweig", "zweige", "blatt", "blätter", "cm", "schuss", "spritzer", "knolle", "kopf",
}
FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": 0.125}

# Words in keywords or titles that tell what kind of dish a recipe is
KIND_TERMS = {
    "bake": ["back", "gebäck", "kuchen", "torte", "brot", "brötchen", "pizza", "quiche", "muffin", "keks",
             "plätzchen", "cookie", "waffel", "zopf", "focaccia", "strudel", "tarte", "teigtasche", "scones",
             "brownie"],
    "cold": ["salat", "bowl", "wrap", "kalt", "overnight", "smoothie", "rohkost", "dip", "aufstrich", "sandwich"],
}
SWEET_TERMS = ["süß", "dessert", "nachtisch", "kuchen", "torte", "muffin", "keks", "plätzchen", "cookie",
               "brownie", "pudding", "mousse", "eis", "pancake", "pfannkuchen", "waffel", "crumble", "porridge"]


def _terms_of(recipe: dict) -> str:
    kws = " ".join(str(k.get("name") or k.get("label") or "") for k in recipe.get("keywords") or []
                   if isinstance(k, dict))
    return f"{recipe.get('name', '')} {kws}".casefold()


def matches_filter(recipe: dict, kind: str, taste: str) -> bool:
    text = _terms_of(recipe)
    is_bake = any(t in text for t in KIND_TERMS["bake"])
    is_cold = any(t in text for t in KIND_TERMS["cold"])
    is_sweet = any(t in text for t in SWEET_TERMS)
    if kind == "bake" and not is_bake:
        return False
    if kind == "cold" and not is_cold:
        return False
    if kind == "cook" and (is_bake or is_cold):
        return False
    if taste == "sweet" and not is_sweet:
        return False
    return not (taste == "savory" and is_sweet)


class TandoorError(Exception):
    """Error with a message that can be shown in the app."""


class Tandoor:
    def __init__(self, base_url: str, token: str, keyword: str = "KI-Vorschlag"):
        base = base_url.strip().rstrip("/")
        if urllib.parse.urlsplit(base).scheme not in ("http", "https"):
            # Keeps urllib from opening file: URLs and the like
            raise ValueError("Die Tandoor-Adresse muss mit http:// oder https:// beginnen.")
        self.base = base
        self.token = token.strip()
        self.keyword = (keyword or "").strip()

    # ---------- HTTP ----------
    def _request(self, method: str, path: str, params=None, body=None, raw_body=None, content_type=None,
                 timeout: float = TIMEOUT_S):
        url = f"{self.base}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif raw_body is not None:
            data = raw_body
            headers["Content-Type"] = content_type
        req = urllib.request.Request(url, data=data, method=method, headers=headers)  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - scheme checked in __init__
                text = resp.read().decode("utf-8")
                return json.loads(text) if text else None
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", errors="replace")[:500]
            log.error("Tandoor %s %s -> %s: %s", method, path, err.code, detail)
            if err.code in (401, 403):
                raise TandoorError("Tandoor lehnt den Token ab. Hat er die Berechtigung „read write“?") from None
            raise TandoorError(f"Tandoor-Fehler {err.code} bei {path}") from None
        except TimeoutError:
            raise TandoorError("Tandoor antwortet nicht rechtzeitig.") from None
        except ValueError:
            raise TandoorError("Tandoor hat eine unerwartete Antwort geschickt.") from None
        except urllib.error.URLError as err:
            log.error("Tandoor is not reachable: %s", err.reason)
            raise TandoorError(f"Tandoor ist unter {self.base} nicht erreichbar.") from None

    @staticmethod
    def _results(data):
        if isinstance(data, dict):
            return data.get("results") or []
        return data if isinstance(data, list) else []

    def recipe_url(self, recipe_id) -> str:
        return f"{self.base}/recipe/{recipe_id}"

    # ---------- Search in the own collection ----------
    def _food_ids(self, name: str) -> list[int]:
        data = self._request("GET", "/api/food/", {"query": name, "page_size": 10})
        term = name.casefold()
        ids = []
        for f in self._results(data):
            fname = str(f.get("name", "")).casefold()
            plural = str(f.get("plural_name") or "").casefold()
            if term in (fname, plural) or term in fname or (fname and fname in term):
                ids.append(f["id"])
        return ids[:3]

    def search(self, pantry: list[str], max_minutes: int | None, limit: int = 5,
               kind: str = "any", taste: str = "any") -> list[dict]:
        """Finds the recipes that use as many pantry articles as possible."""
        if not pantry:
            return []
        with ThreadPoolExecutor(max_workers=6) as pool:
            food_ids = list(pool.map(self._food_ids, pantry))

        def recipes_for(ids):
            found = {}
            for fid in ids:
                data = self._request("GET", "/api/recipe/", {"foods": fid, "page_size": 100})
                for r in self._results(data):
                    found[r["id"]] = r
            return found

        with ThreadPoolExecutor(max_workers=6) as pool:
            per_item = list(pool.map(recipes_for, food_ids))

        scores: dict[int, dict] = {}
        for item_name, found in zip(pantry, per_item, strict=True):
            for rid, r in found.items():
                entry = scores.setdefault(rid, {"recipe": r, "matched": []})
                entry["matched"].append(item_name)

        results = []
        for entry in scores.values():
            r = entry["recipe"]
            total = (r.get("working_time") or 0) + (r.get("waiting_time") or 0)
            if max_minutes and total and total > max_minutes:
                continue
            if not matches_filter(r, kind, taste):
                continue
            results.append({
                "id": r["id"],
                "title": r.get("name", ""),
                "description": (r.get("description") or "")[:200],
                "time_minutes": total or None,
                "matched": entry["matched"],
                "url": self.recipe_url(r["id"]),
                "rating": r.get("rating"),
            })
        results.sort(key=lambda x: (-len(x["matched"]), -(x["rating"] or 0), x["title"].casefold()))
        return results[:limit]

    def get_recipe(self, recipe_id: int) -> dict:
        r = self._request("GET", f"/api/recipe/{int(recipe_id)}/")
        ingredients, steps = [], []
        for step in r.get("steps") or []:
            for ing in step.get("ingredients") or []:
                if ing.get("is_header"):
                    continue
                food = (ing.get("food") or {}).get("name", "")
                note = ing.get("note") or ""
                name = f"{food} ({note})" if food and note else (food or note)
                if not name:
                    continue
                ingredients.append({"amount": _format_amount(ing), "name": name, "article": food})
            text = (step.get("instruction") or "").strip()
            if step.get("name") and text:
                text = f"{step['name']}: {text}"
            if text:
                steps.append({"text": text, "minutes": step.get("time") or None})
        total = (r.get("working_time") or 0) + (r.get("waiting_time") or 0)
        return {
            "title": r.get("name", ""),
            "servings": r.get("servings") or None,
            "time_minutes": total or None,
            "ingredients": ingredients,
            "steps": steps,
            "tips": [],
            "source_name": "Tandoor",
            "source_url": safe_url(r.get("source_url")),
            "tandoor_id": r["id"],
            "tandoor_url": self.recipe_url(r["id"]),
        }

    # ---------- Saving ----------
    def find_duplicate(self, title: str):
        data = self._request("GET", "/api/recipe/", {"query": title, "page_size": 20})
        for r in self._results(data):
            if str(r.get("name", "")).strip().casefold() == title.strip().casefold():
                return r["id"]
        return None

    def _source_image(self, url: str) -> str | None:
        """Lets Tandoor read the source without saving it and takes the first picture."""
        try:
            data = self._request("POST", "/api/recipe-from-source/", body={"url": url})
        except TandoorError as err:
            log.info("No picture from the source: %s", err)
            return None
        if not isinstance(data, dict) or data.get("error"):
            return None
        images = data.get("images") or []
        recipe = data.get("recipe") or {}
        image = recipe.get("image_url") or (images[0] if images else None)
        return safe_url(image) or None

    def _set_image(self, recipe_id: int, image_url: str):
        boundary = uuid.uuid4().hex
        image_url = safe_url(image_url)  # no line breaks that would break the multipart format
        if not image_url:
            return
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image_url\"\r\n\r\n"
                f"{image_url}\r\n--{boundary}--\r\n").encode()
        try:
            self._request("PUT", f"/api/recipe/{recipe_id}/image/", raw_body=body,
                          content_type=f"multipart/form-data; boundary={boundary}")
        except TandoorError as err:
            log.warning("Could not set the picture: %s", err)

    def save(self, recipe: dict, description: str = "") -> dict:
        title = str(recipe.get("title") or "").strip()
        if not title:
            raise TandoorError("Das Rezept hat keinen Namen.")
        existing = self.find_duplicate(title)
        if existing:
            return {"id": existing, "url": self.recipe_url(existing), "duplicate": True}

        ingredients = [_ingredient(i, n) for n, i in enumerate(recipe.get("ingredients") or [])]
        steps = [{"name": "", "instruction": "", "ingredients": ingredients, "time": 0, "order": 0,
                  "show_ingredients_table": True}]
        for n, s in enumerate(recipe.get("steps") or [], start=1):
            steps.append({"name": "", "instruction": str(s.get("text", "")), "ingredients": [],
                          "time": max(0, int_or_none(s.get("minutes")) or 0), "order": n})

        source_url = safe_url(recipe.get("source_url"))
        payload = {
            "name": title[:128],
            "description": (description or "")[:512],
            "servings": min(max(int_or_none(recipe.get("servings")) or 2, 1), 100),
            "servings_text": "Portionen",
            "working_time": max(0, int_or_none(recipe.get("time_minutes")) or 0),
            "waiting_time": 0,
            "internal": True,
            "steps": steps,
            "keywords": [{"name": self.keyword}] if self.keyword else [],
        }
        if source_url:
            payload["source_url"] = source_url[:1024]

        created = self._request("POST", "/api/recipe/", body=payload)
        if not isinstance(created, dict) or "id" not in created:
            raise TandoorError("Tandoor hat das Rezept nicht angelegt.")
        recipe_id = created["id"]
        if source_url:
            image = self._source_image(source_url)
            if image:
                self._set_image(recipe_id, image)
        return {"id": recipe_id, "url": self.recipe_url(recipe_id), "duplicate": False}


# ---------- Helpers ----------
# Amount at the start: "1 ½", "½", "1/2", "2-3", "1,5" or "200"
AMOUNT_RE = re.compile(
    r"^\s*(\d+\s*[½¼¾⅓⅔⅛]|[½¼¾⅓⅔⅛]|\d+/\d+|\d+(?:[.,]\d+)?\s*[-–]\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s*(.*)$")


def _parse_number(token: str):
    token = token.strip()
    if token in FRACTIONS:
        return FRACTIONS[token]
    m = re.fullmatch(r"(\d+)\s*([½¼¾⅓⅔⅛])", token)
    if m:
        return int(m.group(1)) + FRACTIONS[m.group(2)]
    m = re.fullmatch(r"(\d+)/(\d+)", token)
    if m and int(m.group(2)):
        return int(m.group(1)) / int(m.group(2))
    m = re.fullmatch(r"\d+(?:[.,]\d+)?", token)
    if m:
        return float(token.replace(",", "."))
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*[-–]\s*(\d+(?:[.,]\d+)?)", token)
    if m:  # range "2-3" -> upper value
        return float(m.group(2).replace(",", "."))
    return None


def _ingredient(item: dict, order: int) -> dict:
    amount_text = str(item.get("amount") or "").strip()
    name = str(item.get("name") or "").strip()
    note = ""
    m = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", name)
    if m and m.group(1):
        name, note = m.group(1).strip(), m.group(2).strip()

    amount, unit = 0, None
    m = AMOUNT_RE.match(amount_text)
    if m:
        amount = _parse_number(m.group(1)) or 0
        rest = m.group(2).strip()
        if rest:
            first = rest.split()[0]
            if first.casefold().rstrip(".") in KNOWN_UNITS or first.casefold() in KNOWN_UNITS:
                unit = {"name": first}
                rest = rest[len(first):].strip()
            if rest:
                note = f"{rest}, {note}" if note else rest
    elif amount_text:
        note = f"{amount_text}, {note}" if note else amount_text

    return {
        "food": {"name": name[:128]} if name else None,
        "unit": unit,
        "amount": round(amount, 3),
        "note": note[:256],
        "order": order,
        "no_amount": amount == 0,
        "original_text": f"{amount_text} {item.get('name', '')}".strip()[:512],
    }


def _format_amount(ing: dict) -> str:
    if ing.get("no_amount"):
        return ""
    try:
        amount = float(ing.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    unit = (ing.get("unit") or {}).get("name", "") if ing.get("unit") else ""
    if not amount:
        return unit
    text = f"{amount:g}".replace(".", ",")
    return f"{text} {unit}".strip()

