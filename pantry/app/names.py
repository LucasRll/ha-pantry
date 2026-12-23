"""Turns product names into uniform article names. Everything in here runs locally.

"Taifun Räuchertofu 200 g Bio" becomes "Räuchertofu": brand, size and marketing words are
dropped, the variety stays.
"""

import re
from dataclasses import dataclass, field

import catalog

_SIZE = re.compile(
    r"(?<![\w])(?:\d+\s*[x×]\s*)?\d+(?:[.,]\d+)?\s*"
    r"(?:kg|mg|g|gramm|ml|cl|dl|l|liter|stk|stück|st|er|rollen|blatt|wl|portionen|%|prozent)(?![\w])\.?",
    re.IGNORECASE,
)
# Type numbers and leftovers such as "n.73", "n°5", "Nr. 5", "3-lagig"
_NUMBERS = re.compile(r"(?<!\w)(?:nr?|no|n°)\s*[.°]?\s*\d+(?!\w)|(?<!\w)\d+-?lagig(?!\w)", re.IGNORECASE)
_NOISE = {
    "bio", "biologisch", "biologische", "biologischer", "organic", "öko", "demeter", "naturland", "bioland",
    "premium", "original", "classic", "klassisch", "klassik", "traditionell", "feinste", "feine", "feiner",
    "feines", "beste", "bester", "bestes", "neu", "neue", "vegan", "vegane", "veganer", "veganes",
    "vegetarisch", "italienische", "italienischer", "deutsche", "deutscher", "regional", "vorratspack",
    "ca", "xxl", "familienpackung", "großpackung", "packung", "dose", "glas", "beutel",
}
# Everything behind these words is an ingredient or a serving suggestion, not the product itself
_TAIL = re.compile(r"\s(?:mit|in|ohne|aus|auf|für|zum|zur|nach)\s", re.IGNORECASE)
_PLANT_DRINK = re.compile(
    r"\b(?:hafer|soja|mandel|reis|erbsen|dinkel|hanf|haselnuss|cashew)[\s-]*(?:drink|milch|getränk)\b"
    r"|\b(?:kokos(?:nuss)?|pflanzen)[\s-]*(?:drink|getränk)\b"
    r"|\b(?:oat|soya?|almond|rice)[\s-]*(?:drink|milk)\b",
    re.IGNORECASE,
)
_PLANT_DRINK_TAGS = {"en:plant-based-milk-alternatives", "en:milk-substitutes", "en:plant-milks"}
PLANT_DRINK_ARTICLE = "Milch"


def key(text: str) -> str:
    """Comparison key: case, punctuation and spacing do not matter."""
    text = text.casefold().replace("&", " und ")
    return " ".join(re.sub(r"[^\w]+", " ", text).replace("_", " ").split())


def _keys(text: str) -> list[str]:
    """'Räucher-Tofu' is compared as 'räucher tofu' and as 'räuchertofu'."""
    joined = key(re.sub(r"(?<=\w)-(?=\w)", "", text))
    spaced = key(text)
    return [spaced] if spaced == joined else [spaced, joined]


def clean(name: str, brand: str = "") -> str:
    """Drops brand, size and marketing words but keeps the original spelling of the rest."""
    text = " ".join(name.split())
    for part in sorted((b.strip() for b in brand.split(",")), key=len, reverse=True):
        if len(part) > 1:
            text = re.sub(rf"(?<!\w){re.escape(part)}(?!\w)", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\([^)]*\)|[®™*]", " ", text)
    text = _NUMBERS.sub(" ", _SIZE.sub(" ", text))
    words = [w for w in text.split() if key(w) not in _NOISE]
    result = " ".join(words).strip(" ,.;:-–|/")
    result = re.sub(r"\s+([,;])", r"\1", result)
    if not key(result):  # nothing but noise, e.g. a product that is called like its brand
        result = " ".join(name.split())
    return result[:1].upper() + result[1:80]


def is_plant_drink(text: str, category_tags: list[str] | None = None) -> bool:
    if "kokosmilch" in key(text).replace(" ", ""):
        return False  # coconut milk for cooking
    return bool(_PLANT_DRINK.search(text)) or bool(_PLANT_DRINK_TAGS & set(category_tags or []))


CATALOG: dict[str, tuple[str, str]] = {}
for _name, _category, _aliases in catalog.ENTRIES:
    for _spelling in (_name, *_aliases):
        for _k in _keys(_spelling):
            CATALOG.setdefault(_k, (_name, _category))


@dataclass
class Match:
    name: str
    sure: bool
    source: str  # own | catalog | rule | text
    alternatives: list[str] = field(default_factory=list)


def exact(text: str, own: dict[str, str]) -> Match | None:
    """Exact hit in the user's own names and spellings (own: key -> article name) or in the catalog."""
    variants = _keys(text)
    for k in variants:
        if k in own:
            return Match(own[k], True, "own")
    if is_plant_drink(text):
        return Match(PLANT_DRINK_ARTICLE, True, "rule")
    for k in variants:
        if k in CATALOG:
            return Match(CATALOG[k][0], True, "catalog")
    return None


def _contained(text: str, own: dict[str, str]) -> list[str]:
    """Known articles whose words all appear in the text; the longest and earliest one first."""
    hits: dict[str, tuple] = {}
    for variant in _keys(text):
        tokens = variant.split()
        for names in (own, {k: v[0] for k, v in CATALOG.items()}):
            for k, name in names.items():
                parts = k.split()
                if parts and all(p in tokens for p in parts):
                    rank = (-len(parts), min(tokens.index(p) for p in parts), -len(k))
                    if name not in hits or rank < hits[name]:
                        hits[name] = rank
    return sorted(hits, key=lambda n: hits[n])


def match_product(product_name: str, generic_name: str, brand: str, category_tags: list[str],
                  own: dict[str, str]) -> Match:
    """Finds the article for a scanned product. sure=False means: a person should have a look."""
    texts = [clean(t, brand) for t in (product_name, generic_name) if t.strip()]
    if not texts:
        return Match("", False, "text")
    for text in texts:
        hit = exact(text, own)
        if hit:
            return hit
    if any(is_plant_drink(t, category_tags) for t in (product_name, generic_name)):
        return Match(PLANT_DRINK_ARTICLE, True, "rule")
    heads = [head(t) for t in texts]
    for text in heads:
        hit = exact(text, own) if text else None
        if hit:
            return Match(hit.name, False, hit.source, _unique(texts, hit.name))
    found = [name for text in heads for name in _contained(text, own)]
    # Flavoured tofu is a variety of its own ("Tofu Basilikum"), not the flavour
    if found and not any("tofu" in key(text).split() for text in heads):
        return Match(found[0], False, "catalog", _unique(found[1:] + texts, found[0]))
    name = heads[0] or texts[0]
    return Match(name, False, "text", _unique(found + texts, name))


def _unique(names: list[str], chosen: str) -> list[str]:
    seen = {key(chosen)}
    out = []
    for name in names:
        if key(name) not in seen:
            seen.add(key(name))
            out.append(name)
    return out[:4]


def head(name: str) -> str:
    """The product itself, without "mit ..." or "in ..."."""
    return _TAIL.split(f"{name} ", maxsplit=1)[0].strip(" ,")


def category_for(name: str, exact: bool = False) -> str:
    """Category from the built-in list. exact: only for articles that are in it."""
    for k in _keys(name):
        if k in CATALOG:
            return CATALOG[k][1]
    if exact:
        return catalog.OTHER
    if "tofu" in key(name).split():
        return catalog.CHILLED
    # "Penne Vollkorn" belongs next to "Penne"; "Apfel Chips" is not fresh fruit, though
    category = next((CATALOG[key(n)][1] for n in _contained(name, {})), catalog.OTHER)
    return catalog.OTHER if category == catalog.PRODUCE else category


_COUNT = re.compile(r"^\s*(\d{1,2})\s*[x×]?\s+(?=\D)(.+)$|^(.+?)\s+[x×]\s*(\d{1,2})\s*$|^(.+?)\s+(\d{1,2})\s*[x×]\s*$",
                    re.IGNORECASE)


def split_entries(text: str) -> list[tuple[str, int]]:
    """'2x Penne, Spinat' -> [('Penne', 2), ('Spinat', 1)]. Separators are commas and line breaks."""
    out = []
    for raw in re.split(r"[,;\n]+", text):
        entry = " ".join(raw.strip(" -•*\t").split())
        if not key(entry):
            continue
        m = None if key(entry) in CATALOG else _COUNT.match(entry)  # "8 Kräuter" is a name
        if m:
            name = m.group(2) or m.group(3) or m.group(5)
            count = int(m.group(1) or m.group(4) or m.group(6))
            out.append((name.strip()[:80], max(1, count)))
        else:
            out.append((entry[:80], 1))
    return out
