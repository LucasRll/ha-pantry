"""Recipe ideas and full recipes from Claude: prompts and checking the answers."""

import json
import logging

from claude import ClaudeError, ask, extract_json

log = logging.getLogger("pantry.cook")

SYSTEM = """Du bist ein Kochassistent für einen veganen Haushalt in Deutschland.

Feste Regeln:
- Jedes Gericht ist streng vegan: kein Fleisch, kein Fisch, keine Milchprodukte, keine Eier, kein Honig, keine Gelatine.
  Wenn eine Vorlage tierische Zutaten enthält, ersetze sie durch passende vegane Alternativen.
- Schreibe auf Deutsch, mit deutschen Einheiten (g, ml, EL, TL, Stück).
- Folgender Grundvorrat ist immer vorhanden und muss nicht gekauft werden: {basics}.
- Antworte am Ende ausschließlich mit einem einzigen JSON-Objekt im verlangten Format, ohne Text davor oder danach."""

TIME_TEXT = {
    "20": "höchstens 20 Minuten",
    "30": "höchstens 30 Minuten",
    "45": "höchstens 45 Minuten",
    "60": "höchstens 60 Minuten",
    "any": "keine Begrenzung",
}

KIND_TEXT = {
    "any": "",
    "cook": ("Art: Kochen – warme Hauptgerichte vom Herd oder aus dem Ofen (z. B. Pfanne, Curry, Eintopf, Suppe, "
             "Pasta, Auflauf). Keine Backwaren wie Brot oder Kuchen."),
    "bake": ("Art: Backen – Gebackenes aus Teig oder Rührmasse (z. B. Brot, Brötchen, Pizza, Quiche, Teigtaschen, "
             "Kuchen, Muffins, Kekse)."),
    "cold": ("Art: Kalt – ohne Herd und ohne Backofen (z. B. Salat, Bowl, Wrap, belegte Brote, Overnight Oats, "
             "kalte Desserts). Wasserkocher ist erlaubt."),
}
TASTE_TEXT = {
    "any": "",
    "savory": "Geschmack: herzhaft.",
    "sweet": "Geschmack: süß (z. B. Dessert, Kuchen, süßes Frühstück, süßes Gebäck).",
}

SUGGEST_FORMAT = """{
  "suggestions": [
    {
      "title": "Name des Gerichts",
      "description": "1–2 Sätze, was das Gericht ausmacht",
      "time_minutes": 30,
      "difficulty": "leicht | mittel | anspruchsvoll",
      "used_ingredients": ["vorhandene Zutaten, die verwendet werden"],
      "missing_ingredients": ["Zutaten, die gekauft werden müssen (leer, wenn keine)"],
      "source_name": "Name der Website oder leer",
      "source_url": "URL des recherchierten Rezepts oder leer"
    }
  ]
}"""

RECIPE_FORMAT = """{
  "recipe": {
    "title": "Name des Gerichts",
    "servings": 2,
    "time_minutes": 30,
    "ingredients": [
      {"amount": "200 g", "name": "Kichererbsen (gekocht)", "article": "Kichererbsen", "basic": false}
    ],
    "steps": [
      {"text": "Ein klarer, vollständiger Arbeitsschritt.", "minutes": 10}
    ],
    "tips": ["optionale kurze Tipps"],
    "source_name": "Name der Website oder leer",
    "source_url": "URL oder leer"
  }
}"""


def _system(settings: dict) -> str:
    return SYSTEM.format(basics=settings.get("pantry_basics") or "Salz, Pfeffer, Öl, Wasser")


def _mode_text(mode: str) -> str:
    if mode == "buy":
        return ("Es dürfen bis zu 3 Zutaten zugekauft werden. Bevorzuge Gerichte, die möglichst viel "
                "aus dem Vorrat verwenden, und nenne Zukäufe in missing_ingredients.")
    return ("Verwende ausschließlich vorhandene Zutaten und den Grundvorrat. Es müssen nicht alle "
            "Zutaten verwendet werden. missing_ingredients ist immer leer.")


def _repair(settings: dict, raw: str, fmt: str, key: str) -> dict:
    """Turns an answer without valid JSON into the format with a short second request."""
    log.warning("The answer contained no valid JSON, trying to convert it")
    prompt = ("Wandle den folgenden Text in genau dieses JSON-Format um und gib nur das JSON aus:\n"
              f"{fmt}\n\nText:\n{raw[:20000]}")
    text, _ = ask(settings["claude_api_key"], settings["recipe_model"], _system(settings), prompt, max_tokens=6000)
    data = extract_json(text, key)
    if data is None:
        raise ClaudeError("Claude hat keine verwertbare Antwort geliefert. Bitte nochmal versuchen.")
    return data


def suggest(settings: dict, pantry: list[str], time: str, servings: int, mode: str,
            kind: str, taste: str, avoid: list[str]) -> list[dict]:
    if not pantry:
        raise ClaudeError("Der Vorrat ist leer. Räume zuerst etwas ein.")
    count = int(settings.get("suggestion_count", 4))
    filters = [t for t in (KIND_TEXT.get(kind, ""), TASTE_TEXT.get(taste, "")) if t]
    filter_text = "".join(f"- {t}\n" for t in filters)
    avoid_text = ""
    if avoid:
        avoid_text = ("\nDiese Gerichte stehen schon in der eigenen Rezeptsammlung und werden separat angezeigt. "
                      "Schlage etwas anderes vor:\n" + "\n".join(f"- {a}" for a in avoid[:10]) + "\n")
    prompt = f"""Vorhandene Zutaten:
{chr(10).join('- ' + p for p in pantry)}

Wünsche:
- Zeitaufwand: {TIME_TEXT[time]}
- Portionen: {servings}
- {_mode_text(mode)}
{filter_text}{avoid_text}
Aufgabe: Recherchiere im Web nach passenden, gut bewerteten veganen Rezepten (bevorzugt deutschsprachige Quellen)
und schlage genau {count} unterschiedliche Gerichte vor. Halte dich strikt an die gewünschte Art und den Geschmack
und achte innerhalb davon auf Abwechslung.
Halte die Zeitvorgabe ein. Gib für jedes Gericht die Quelle an, an der du dich orientiert hast.

Antwortformat:
{SUGGEST_FORMAT}"""
    text, usage = ask(settings["claude_api_key"], settings["recipe_model"], _system(settings), prompt,
                      max_tokens=12000, web_searches=int(settings.get("max_web_searches", 3)))
    data = extract_json(text, "suggestions") or _repair(settings, text, SUGGEST_FORMAT, "suggestions")

    suggestions = []
    for s in data.get("suggestions") or []:
        if not isinstance(s, dict) or not s.get("title"):
            continue
        suggestions.append({
            "title": str(s.get("title", "")).strip(),
            "description": str(s.get("description", "")).strip(),
            "time_minutes": int_or_none(s.get("time_minutes")),
            "difficulty": str(s.get("difficulty", "")).strip(),
            "used_ingredients": _str_list(s.get("used_ingredients")),
            "missing_ingredients": _str_list(s.get("missing_ingredients")) if mode == "buy" else [],
            "source_name": str(s.get("source_name", "") or "").strip(),
            "source_url": safe_url(s.get("source_url")),
        })
    if not suggestions:
        raise ClaudeError("Claude hat keine Vorschläge gefunden. Vielleicht mit anderen Wünschen?")
    log.info("Usage: %s", usage)
    return suggestions


def recipe(settings: dict, suggestion: dict, pantry: list[str], servings: int, mode: str) -> dict:
    searches = 2 if settings.get("recipe_web_search") and suggestion.get("source_url") else 0
    source = safe_url(suggestion.get("source_url")) or "keine"
    if searches:
        source_hint = f"Orientiere dich an der Quelle {source} und lies sie bei Bedarf per Websuche nach."
    else:
        source_hint = f"Orientiere dich, soweit bekannt, an der Quelle: {source}."
    prompt = f"""Erstelle das vollständige Rezept für dieses Gericht:
{json.dumps(suggestion, ensure_ascii=False, indent=2)}

Vorhandene Zutaten:
{chr(10).join('- ' + p for p in pantry) or '- (keine)'}

Vorgaben:
- Portionen: {servings} (Mengen entsprechend umrechnen)
- {_mode_text(mode)}
- {source_hint}
- "article" ist bei jeder Zutat der genaue Name aus der Liste der vorhandenen Zutaten. Steht sie dort nicht,
  ist es ein kurzer Artikelname für den Einkauf ohne Menge und Zubereitung, z. B. "Rote Linsen".
- "basic" ist true, wenn die Zutat zum Grundvorrat gehört, sonst false.
- Bei Backrezepten: genaue Mengen in Gramm, Ofentemperatur mit Angabe Ober-/Unterhitze oder Umluft,
  Backzeit, Größe der Form bzw. des Blechs und wie man prüft, ob es fertig ist.
- Schreibe klare, einzeln ausführbare Schritte in der richtigen Reihenfolge. "minutes" ist die Dauer eines
  Schritts mit Warte- oder Garzeit, sonst null.

Antwortformat:
{RECIPE_FORMAT}"""
    text, usage = ask(settings["claude_api_key"], settings["recipe_model"], _system(settings), prompt,
                      max_tokens=10000, web_searches=searches)
    data = extract_json(text, "recipe") or _repair(settings, text, RECIPE_FORMAT, "recipe")
    r = data.get("recipe") or {}

    ingredients = [
        {"amount": str(i.get("amount", "") or "").strip(),
         "name": str(i.get("name", "")).strip(),
         "article": str(i.get("article") or "").strip(),
         "basic": i.get("basic") is True}
        for i in (r.get("ingredients") or []) if isinstance(i, dict) and i.get("name")
    ]
    steps = [
        {"text": str(s.get("text", "")).strip(), "minutes": int_or_none(s.get("minutes"))}
        for s in (r.get("steps") or []) if isinstance(s, dict) and s.get("text")
    ]
    if not steps:
        raise ClaudeError("Claude hat keine Kochschritte geliefert. Bitte nochmal versuchen.")
    log.info("Usage: %s", usage)
    return {
        "title": str(r.get("title") or suggestion.get("title", "")).strip(),
        "servings": int_or_none(r.get("servings")) or servings,
        "time_minutes": int_or_none(r.get("time_minutes")),
        "ingredients": ingredients,
        "steps": steps,
        "tips": _str_list(r.get("tips")),
        "source_name": str(r.get("source_name") or suggestion.get("source_name") or "").strip(),
        "source_url": safe_url(r.get("source_url") or suggestion.get("source_url")),
    }


def int_or_none(v) -> int | None:
    """Turns 25, "25" or "25.0" into an integer, everything else into None."""
    if v is None or isinstance(v, bool) or str(v).strip() == "":
        return None
    try:
        return round(float(str(v).replace(",", ".")))
    except (TypeError, ValueError, OverflowError):
        return None


def _str_list(v) -> list[str]:
    return [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []


def safe_url(v) -> str:
    """Lets only real http(s) links pass, no javascript: URLs and no control characters."""
    v = str(v or "").strip()
    return v if v.startswith(("https://", "http://")) and not any(c in v for c in "\r\n\t \"<>") else ""
