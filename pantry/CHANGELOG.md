# Changelog

## 0.6.1

- Neues App-Icon passend zur Oberfläche, dazu ein passendes Symbol in der Seitenleiste

## 0.6.0

- **Kategorien:** Neue Artikel bekommen ihre Kategorie jetzt aus Wörtern im Namen, aus den Produktdaten von Open Food Facts und, mit API-Schlüssel, von Claude. Was heute unter „Sonstiges“ steht, wird nach dem Update einmal automatisch einsortiert. Von dir gewählte Kategorien bleiben unverändert
- Neue Kategorien „Baby“ und „Tierbedarf“
- **Mehrere Packungen:** Nach dem Scannen stellst du mit Plus und Minus ein, wie viele es sind. Das gilt auch für „Aufgebraucht“
- **Ampel:** Artikel ohne Anzahl sind „da“, „bald leer“ oder „leer“. Was bald leer ist, steht im Reiter „Fehlt“ in einem eigenen Abschnitt und kommt nur auf Bring, wenn du es dort antippst

## 0.5.1

- Datenschutz: Die Bibliothek für die Fotoerkennung (`onnxruntime`) hat in 0.5.0 ab dem ersten Foto von sich aus versucht, Nutzungsdaten an Microsoft zu senden. Das ist jetzt abgeschaltet

## 0.5.0

Neu: Fotoerkennung für Obst und Gemüse.

- „Foto“ schlägt vor, was zu sehen ist; gebucht wird erst nach deiner Bestätigung, als eingeräumt oder aufgebraucht
- Die Erkennung läuft vollständig auf deinem Home Assistant und kennt 46 Sorten
- Sie lernt mit: Bestätigst du ein Foto oder tippst den richtigen Namen ein, erkennt sie den Artikel beim nächsten Mal wieder
- Optional sieht Claude sich unklare Fotos an und nennt auch mehrere Artikel auf einem Bild. Abschalten kannst du das mit „Unklare Fotos an Claude senden“
- Das Update ist einmalig deutlich größer als bisher, weil die Bilderkennung mitgeliefert wird

## 0.4.0

Neues Modul Kochen mit den Funktionen des Kochassistenten:

- Vegane Rezeptideen aus dem Vorrat, mit Wünschen für Art, Geschmack, Zeit, Portionen und Zukaufen
- Eigene Rezepte aus Tandoor finden und Ideen dort speichern
- Kochansicht mit Zutaten, Schritten zum Abhaken und eingeschaltetem Bildschirm (nur über https)
- Fehlende Zutaten mit einem Tipp auf Bring setzen
- „Fertig gekocht“ fragt, was aufgebraucht ist, und trägt es aus
- Neu: Claude arbeitet im Hintergrund weiter, auch wenn das Handy gesperrt oder die App geschlossen ist

Claude API-Schlüssel und Tandoor-Zugang trägst du im Reiter „Konfiguration“ ein.

## 0.3.0

- Neue, durchgehend helle Oberfläche: große Titel, schwebende Tab-Leiste, farbige Kategorien, Schalter für „da / leer“ und Einblendungen von unten
- Neue Einstellungen in der App (Symbol oben rechts): Bring-Liste und Picnic-Warenkorb auswählen, wechseln oder trennen
- Fehlerbehebung: Ist die Bring-Liste in Home Assistant gerade nicht verfügbar, gehen Einträge nicht mehr verloren, sondern werden später nachgetragen

## 0.2.0

Neues Modul Einkauf. Unter „Einkauf“ verbindest du zuerst deine Bring-Liste und den Picnic-Warenkorb.

- Was unter den Mindestbestand fällt, kommt automatisch auf die Bring-Liste; Einräumen hakt es ab, Rückgängig nimmt es zurück
- Unter „Fehlt“ steht, was schon auf Bring ist, was von Picnic unterwegs ist und was du noch auswählen kannst
- Bring-Liste an Picnic senden, mit Auswahl, Mengen, Suchbegriffen, Fortschritt, Verlauf und Benachrichtigung
- Picnic bekommt zuerst den Barcode des zuletzt eingeräumten Produkts, danach den Suchbegriff
- „Milch“ wird erst gesendet, wenn ein Suchbegriff oder Barcode bekannt ist
- Nach dem Senden zeigt die App den Inhalt des Picnic-Warenkorbs
- Unterbrochene Picnic-Verbindungen werden vor dem Senden automatisch erneuert

## 0.1.0

Erste Version mit dem Modul Vorrat:

- Einräumen und Aufbrauchen per Barcode, mehrere Produkte nacheinander
- Live-Kamera über https; ohne https wird der Barcode aus einem Foto gelesen
- Artikelnamen ohne Marke, Größe und Werbewörter, Sorten bleiben getrennt; jede Zuordnung wird gemerkt
- Hinweis, wenn ein neues Produkt laut Open Food Facts nicht vegan ist
- Manuelle Eingabe mit Vorschlägen, auch mehrere Artikel als Liste
- Packungen zählen oder nur „da / leer“ für loses Obst und Gemüse
- Mindestbestand mit Standardwert und Anpassung je Artikel, Ansicht „Fehlt“
- Verlauf mit Rückgängig, Artikel umbenennen und zusammenführen
