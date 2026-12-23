"""Product lookup by barcode in the free database Open Food Facts."""

import json
import logging
import os
import re
import urllib.error
import urllib.request

log = logging.getLogger("pantry.openfoodfacts")

API_URL = os.environ.get("OFF_API_URL", "https://world.openfoodfacts.org") + "/api/v2/product/{code}.json"
FIELDS = ("code,product_name,product_name_de,generic_name,generic_name_de,brands,quantity,categories_tags,"
          "ingredients_analysis_tags,labels_tags")
# Open Food Facts asks for a meaningful User-Agent
USER_AGENT = "HA-Pantry/0.1 (+https://github.com/LucasRll/ha-pantry)"
TIMEOUT_S = 8


class LookupFailedError(Exception):
    """The database could not be asked. The message can be shown in the app."""


def normalize_barcode(code: str) -> str | None:
    """Checks length and check digit. UPC-A (12 digits) becomes the identical EAN-13."""
    code = code.strip()
    if not re.fullmatch(r"\d{8}|\d{12,13}", code, re.ASCII):
        return None
    if len(code) == 12:
        code = "0" + code
    digits = [int(c) for c in code]
    weighted = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits[:-1])))
    return code if (10 - weighted % 10) % 10 == digits[-1] else None


def _vegan_status(product: dict) -> str:
    analysis = set(product.get("ingredients_analysis_tags") or [])
    if "en:non-vegan" in analysis:
        return "non-vegan"
    if "en:vegan" in analysis or "en:vegan" in (product.get("labels_tags") or []):
        return "vegan"
    return "maybe" if "en:maybe-vegan" in analysis else "unknown"


def _text(value: object) -> str:
    return " ".join(str(value or "").split())[:120]


def lookup(code: str) -> dict | None:
    """Returns the product or None if the database does not know it."""
    req = urllib.request.Request(  # noqa: S310 - fixed https URL, code consists of digits only
        f"{API_URL.format(code=code)}?fields={FIELDS}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code == 404:  # unknown products
            return None
        log.warning("Open Food Facts %s: HTTP %s", code, err.code)
        raise LookupFailedError("Open Food Facts ist gerade nicht verfügbar.") from None
    except (OSError, ValueError) as err:
        log.warning("Open Food Facts %s: %s", code, err)
        raise LookupFailedError("Open Food Facts ist nicht erreichbar.") from None

    product = data.get("product") if isinstance(data, dict) else None
    if not isinstance(product, dict):
        return None
    name = _text(product.get("product_name_de") or product.get("product_name"))
    generic = _text(product.get("generic_name_de") or product.get("generic_name"))
    if not name and not generic:
        return None
    return {
        "name": name or generic, "generic": generic, "brand": _text(product.get("brands")),
        "size": _text(product.get("quantity")), "vegan": _vegan_status(product),
        "categories": [str(t) for t in product.get("categories_tags") or []],
    }
