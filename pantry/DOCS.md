# Vorrat

## Einräumen und Aufbrauchen

**Einräumen** und **Aufgebraucht** öffnen den Scanner. Er bleibt offen, bis du auf „Fertig“ tippst. Bekannte Barcodes werden sofort gebucht. Um dasselbe Produkt zweimal zu zählen, nimm es kurz aus dem Bild und halte es wieder hinein.

Beim ersten Scan eines Produkts schlägt die App einen Namen vor. Prüfe ihn und tippe auf „Merken“. Danach wird dieser Barcode immer diesem Artikel zugeordnet.

Das Live-Bild gibt es nur über https, zum Beispiel über die Nabu-Casa-Adresse. Über eine http-Adresse im WLAN fotografierst du den Barcode stattdessen.

## Artikel ohne Barcode

Tippe den Namen in das Eingabefeld. Mehrere Artikel trennst du mit Komma, Mengen gehen als „2x Penne“.

## Artikel anpassen

Tippe in der Liste auf den Namen. Dort änderst du Name, Kategorie, Zählweise, Anzahl und Mindestbestand oder löst einen falsch zugeordneten Barcode. Gibst du einen Namen ein, den es schon gibt, kannst du beide Artikel zusammenführen.

| Nachkaufen | Bedeutung |
|---|---|
| immer | fehlt, sobald der Mindestbestand unterschritten ist |
| nachfragen | erscheint unter „Fehlt“ mit dem Hinweis „nachfragen“ |
| nie | erscheint nicht unter „Fehlt“ |

## Konfiguration

| Option | Beschreibung |
|---|---|
| Mindestbestand (Standard) | Sind weniger Packungen da, fehlt der Artikel. 1 heißt: erst wenn nichts mehr da ist. |
| Claude API-Schlüssel | Optional. Wird nur gefragt, wenn die lokalen Regeln unsicher sind. |
| Claude-Modell | Modell für die Namensvorschläge |

## Daten

Alles liegt in `/data/pantry.db` und ist im Home-Assistant-Backup enthalten. Die App hält während eines Backups kurz an. Kamerabilder verlassen das Handy nicht. Bei einem unbekannten Barcode geht nur dessen Nummer an Open Food Facts. Mit Claude-Schlüssel gehen bei unsicheren Namen zusätzlich die Produktdaten und deine Artikelnamen an die Claude API.
