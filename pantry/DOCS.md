# Vorrat

## Einräumen und Aufbrauchen

**Einräumen** und **Aufgebraucht** öffnen den Scanner. Er bleibt offen, bis du auf „Fertig“ tippst. Bekannte Barcodes werden sofort als eine Packung gebucht. Hast du mehrere davon, stellst du die Anzahl direkt danach mit Plus und Minus ein.

Beim ersten Scan eines Produkts schlägt die App einen Namen vor. Prüfe ihn und tippe auf „Merken“. Danach wird dieser Barcode immer diesem Artikel zugeordnet.

Das Live-Bild gibt es nur über https, zum Beispiel über die Nabu-Casa-Adresse. Über eine http-Adresse im WLAN fotografierst du den Barcode stattdessen.

## Artikel ohne Barcode

**Foto:** Fotografiere eine Sorte möglichst formatfüllend. Die App schlägt bis zu drei Artikel vor. Wähle den richtigen oder tippe den Namen ein und dann auf „Einräumen“ oder „Aufgebraucht“. Vorher wird nichts gebucht.

Die Erkennung kennt die gängigsten Obst- und Gemüsesorten. Andere kann sie anfangs mit ähnlichen verwechseln. Mit jedem bestätigten Foto lernt sie dazu; meist reichen zwei oder drei Fotos je Artikel. Hat sie etwas Falsches gelernt, tippe beim Artikel unter „Gelernte Fotos“ auf „Vergessen“. „Rückgängig“ nimmt auch das Gelernte zurück.

Mit Claude-Schlüssel fragt die App bei unsicheren Fotos automatisch Claude. Liegen mehrere Sorten auf einem Bild, tippe auf „Mit Claude erkennen“ und hake ab, was stimmt.

**Eintippen:** Tippe den Namen in das Eingabefeld. Mehrere Artikel trennst du mit Komma, Mengen gehen als „2x Penne“.

## Ampel für Artikel ohne Anzahl

Loses Obst und Gemüse zählt die App nicht. Stattdessen tippst du an, wie es darum steht:

| Zeichen | Bedeutung |
|---|---|
| grün, Haken | da |
| gelb, Ausrufezeichen | bald leer |
| rot, Kreuz | leer |

„Bald leer“ steht im Reiter „Fehlt“ in einem eigenen Abschnitt. Auf Bring kommt der Artikel erst, wenn du ihn dort antippst oder wenn er leer ist. Jeder Artikel lässt sich unter „Zählweise“ auf die Ampel umstellen.

## Artikel anpassen

Tippe in der Liste auf den Namen. Dort änderst du Name, Kategorie, Zählweise, Anzahl und Mindestbestand oder löst einen falsch zugeordneten Barcode. Gibst du einen Namen ein, den es schon gibt, kannst du beide Artikel zusammenführen.

Die Kategorie sucht die App selbst: zuerst nach dem Namen, dann nach den Produktdaten von Open Food Facts, zuletzt mit Claude, falls ein API-Schlüssel eingetragen ist. Wählst du selbst eine Kategorie, bleibt sie.

| Nachkaufen | Bedeutung |
|---|---|
| immer | fehlt, sobald der Mindestbestand unterschritten ist |
| nachfragen | erscheint unter „Fehlt“ mit dem Hinweis „nachfragen“ |
| nie | erscheint nicht unter „Fehlt“ |

## Einkauf

Wähle über das Symbol oben rechts unter „Einstellungen“ deine Bring-Liste und den Picnic-Warenkorb aus. Dort kannst du sie auch wechseln oder mit „keine“ trennen. Beide müssen als Integration in Home Assistant eingerichtet sein.

**Bring:** Fällt ein Artikel unter seinen Mindestbestand, setzt die App ihn auf die Liste. Räumst du ihn ein, wird er abgehakt. Was schon vor dem Verbinden gefehlt hat und Artikel mit der Regel „nachfragen“ wählst du unter „Fehlt“ selbst aus. Löscht jemand einen Eintrag in Bring, trägt die App ihn nicht von allein wieder ein.

**Picnic:** Wähle Artikel und Mengen aus und tippe auf „an Picnic senden“. Die App legt sie nur in den Warenkorb, bestellt wird in der Picnic-App.

| Produktwahl | Was im Warenkorb landet |
|---|---|
| Zuletzt | genau das Produkt, das zuletzt per Barcode eingeräumt wurde; kennt Picnic es nicht, der Suchbegriff |
| Über Suchbegriff | der erste Treffer der Picnic-Suche |

Übertragene Artikel werden in Bring abgehakt und gelten als unterwegs, bis du sie einräumst. Kommt etwas nicht an, tippe unter „Fehlt“ auf „Doch auf Bring“.

## Kochen

Wähle deine Wünsche und tippe auf „Ideen holen“. Die App durchsucht zuerst Tandoor, danach recherchiert Claude neue vegane Gerichte. Berücksichtigt wird nur, was gerade im Vorrat ist, ohne Haushalt, Baby und Tierbedarf. Du kannst die App währenddessen verlassen.

Im Rezept hakst du Schritte durch Antippen ab. Fehlende Zutaten setzt du mit einem Tipp auf Bring. „Fertig gekocht“ fragt, was aufgebraucht ist; ohne deine Auswahl wird nichts ausgetragen. Ausführliche Rezepte bleiben 7 Tage gespeichert und kosten beim erneuten Öffnen nichts.

Für neue Ideen brauchst du einen Claude API-Schlüssel, für die eigene Sammlung den Zugang zu Tandoor 2.x. Beides geht auch einzeln.

## Konfiguration

| Option | Beschreibung |
|---|---|
| Mindestbestand (Standard) | Sind weniger Packungen da, fehlt der Artikel. 1 heißt: erst wenn nichts mehr da ist. |
| Claude API-Schlüssel | Optional. Für Rezeptideen sowie für Artikelnamen und Fotos, bei denen die lokale Erkennung unsicher ist. |
| Claude-Modell für Artikelnamen und Fotos | Modell für Namensvorschläge und unklare Fotos |
| Unklare Fotos an Claude senden | Nur mit API-Schlüssel. Ausgeschaltet verlassen Fotos nie dein Zuhause. |
| Claude-Modell für Rezepte | Modell für Ideen und ausführliche Rezepte |
| Anzahl Rezeptideen | 3 bis 5 Gerichte je Anfrage |
| Höchstzahl Websuchen | Begrenzt Kosten und Wartezeit |
| Websuche auch beim Rezept | Liest beim ausführlichen Rezept die Quelle nach |
| Grundvorrat | Gilt beim Kochen immer als vorhanden |
| Tandoor-Adresse, API-Token, Schlagwort | Zugang zu Tandoor 2.x, Token mit „read write“ |
| Höchstmenge | Obergrenze je Artikel beim Senden an Picnic |
| Benachrichtigung | Meldung in Home Assistant nach jeder Übertragung |
| Benachrichtigungsdienst | Optional, zusätzlich z. B. `notify.mobile_app_mein_handy` |

## Daten

Alles liegt in `/data/pantry.db` und ist im Home-Assistant-Backup enthalten. Die App hält während eines Backups kurz an. Barcode-Bilder verlassen das Handy nicht. Fotos von Artikeln gehen an deinen Home Assistant und werden dort nicht gespeichert, nur ein Zahlenmuster zum Wiedererkennen. An Claude gehen sie nur, wenn du einen Schlüssel eingetragen und die Option nicht ausgeschaltet hast. Bei einem unbekannten Barcode geht nur dessen Nummer an Open Food Facts. Zum Einsortieren fragt die App bekannte Barcodes ohne Kategorie dort einmal nach. Mit Claude-Schlüssel gehen die Namen von Artikeln, die sich nicht einsortieren lassen, an die Claude API. Bei unsicheren Namen sind es zusätzlich die Produktdaten und deine Artikelnamen, bei Rezeptideen die Namen der vorhandenen Lebensmittel und deine Wünsche.
