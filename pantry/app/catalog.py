"""Built-in list of common articles: canonical name, category and known spellings.

One line per article: "Name | alias; alias". Varieties are separate articles on purpose,
only brand, size and marketing words are ignored. Plant-based drinks share one article.
"""

PRODUCE = "Obst & Gemüse"
CHILLED = "Kühlregal"
FROZEN = "Tiefkühl"
STAPLES = "Vorrat"
BAKING = "Backen & Gewürze"
BREAD = "Brot & Frühstück"
SNACKS = "Snacks & Süßes"
DRINKS = "Getränke"
HOUSEHOLD = "Haushalt & Drogerie"
BABY = "Baby"
PETS = "Tierbedarf"
OTHER = "Sonstiges"

CATEGORIES = [PRODUCE, CHILLED, FROZEN, STAPLES, BAKING, BREAD, SNACKS, DRINKS, HOUSEHOLD, BABY, PETS,
              OTHER]
NOT_FOR_COOKING = {HOUSEHOLD, BABY, PETS}

_LINES = {
    PRODUCE: """
Ananas
Äpfel | Apfel; Tafeläpfel
Aprikosen | Aprikose
Auberginen | Aubergine
Avocados | Avocado
Bananen | Banane
Bärlauch
Basilikum | Basilikum frisch
Birnen | Birne
Blaubeeren | Heidelbeeren; Kulturheidelbeeren
Blumenkohl
Brokkoli | Broccoli
Butternut-Kürbis | Butternut; Kürbis Butternut
Champignons | Champignon; Champignons weiß; Champignons braun
Cherrytomaten | Kirschtomaten; Cocktailtomaten; Snacktomaten; Tomaten Cherry
Chicorée
Chilischoten | Chili frisch; Peperoni frisch
Chinakohl
Datteltomaten
Drachenfrucht | Pitahaya
Dill
Eisbergsalat
Erdbeeren | Erdbeere
Feldsalat
Feigen | Feige; frische Feigen
Fenchel
Frühlingszwiebeln | Lauchzwiebeln; Frühlingszwiebel
Granatapfel | Granatäpfel
Grapefruits | Grapefruit; Pampelmuse
Grüne Bohnen | Bohnen grün; Buschbohnen
Grünkohl
Gurke | Salatgurke; Gurken; Schlangengurke
Himbeeren | Himbeere
Hokkaido-Kürbis | Hokkaido; Kürbis Hokkaido
Ingwer
Johannisbeeren | Johannisbeere
Karotten | Möhren; Karotte; Möhre; Speisemöhren; Mohrrüben
Kartoffeln festkochend | Speisekartoffeln festkochend; festkochende Kartoffeln
Kartoffeln mehligkochend | Speisekartoffeln mehligkochend; mehligkochende Kartoffeln
Kartoffeln | Kartoffel; Speisekartoffeln
Kirschen | Süßkirschen
Kiwis | Kiwi
Knoblauch
Knollensellerie | Sellerie
Kohlrabi
Koriander frisch
Kresse
Kürbis
Lauch | Porree
Limetten | Limette
Maiskolben | Zuckermais
Mandarinen | Mandarine; Clementinen; Clementine
Mangos | Mango
Mangold
Melone
Minze
Nektarinen | Nektarine
Orangen | Orange; Apfelsinen
Pak Choi
Papaya | Papayas
Paprika gelb | gelbe Paprika
Paprika grün | grüne Paprika
Paprika orange | orange Paprika
Paprika rot | rote Paprika; Spitzpaprika rot
Paprika | Paprikaschoten; Paprika Mix
Passionsfrüchte | Passionsfrucht; Maracuja; Maracujas
Pastinaken | Pastinake
Petersilie
Pfirsiche | Pfirsich
Physalis
Pflaumen | Zwetschgen; Pflaume
Pomelo
Quitten | Quitte
Radieschen
Rettich
Rhabarber
Rispentomaten | Strauchtomaten; Tomaten an der Rispe
Rosenkohl
Rosmarin
Rote Bete | Rote Beete
Rotkohl | Rotkraut
Rucola | Rauke
Salat | Kopfsalat; Salatherzen
Schalotten | Schalotte
Schnittlauch
Spargel grün | grüner Spargel
Spargel weiß | weißer Spargel
Spinat frisch | Babyspinat; Blattspinat frisch
Spitzkohl
Staudensellerie | Stangensellerie
Süßkartoffeln | Süßkartoffel
Tomaten | Tomate
Thymian frisch
Topinambur
Trauben | Weintrauben; Tafeltrauben
Wassermelone
Weißkohl
Wirsing
Zitronen | Zitrone
Zucchini
Zuckerschoten
Zwiebeln rot | rote Zwiebeln
Zwiebeln | Zwiebel; Speisezwiebeln
""",
    CHILLED: """
Naturtofu | Tofu natur; Tofu Nature
Räuchertofu | Tofu geräuchert; geräucherter Tofu; Tofu Räucher; Räucher Tofu
Seidentofu | Tofu Seiden; Silken Tofu; Seiden Tofu
Tempeh
Seitan
Veganer Aufschnitt | Aufschnitt; Aufschnitt vegan
Veganes Hack | Hack vegan; Veganes Hackfleisch
Veganer Käse | Käse vegan; Käsealternative; Vegane Käsescheiben
Veganer Reibekäse | Reibekäse vegan; Streukäse vegan; Reibegenuss
Veganer Frischkäse | Frischkäse vegan; Frischkäsealternative
Veganer Feta | Feta vegan; Hirtenkäse vegan
Sojajoghurt natur | Soja Joghurt natur; Joghurt natur; Sojajoghurt; Joghurtalternative natur; Joghurt
Skyr-Alternative | veganer Skyr; Skyr vegan
Haferjoghurt | Hafergurt
Margarine | Pflanzenmargarine; vegane Margarine
Vegane Butter | Butter vegan; Vegane Butteralternative; Vegan Block
Pflanzensahne | Hafersahne; Sojasahne; Hafer Cuisine; Soja Cuisine; Sahne pflanzlich; Kochsahne vegan; Sahne
Hummus | Humus
Gnocchi
Maultaschen vegan
Frische Hefe | Hefe frisch; Backhefe frisch
Blätterteig
Pizzateig
""",
    FROZEN: """
Spinat TK | Blattspinat TK; Rahmspinat; Spinat gefroren
Erbsen TK | Erbsen gefroren; Tiefkühlerbsen
Himbeeren TK | Himbeeren gefroren
Beerenmischung TK | Beerenmix TK; Beerenmischung
Gemüsemischung TK | Gemüsepfanne; Buttergemüse; Kaisergemüse
Brokkoli TK
Edamame
Pommes frites | Pommes; Backofen Pommes
Kroketten
Kräuter TK | 8 Kräuter; Kräutermischung TK
Tiefkühlpizza | Pizza; Steinofenpizza
Veganes Eis | Eis vegan; Eis
Veganes Hühnerfrikassee | Hühnerfrikassee
""",
    STAPLES: """
Basmatireis | Basmati Reis; Basmati
Jasminreis | Jasmin Reis
Risottoreis | Risotto Reis; Arborio
Vollkornreis | Naturreis
Milchreis
Reis | Langkornreis; Parboiled Reis
Spaghetti
Penne | Penne Rigate
Fusilli | Spirelli
Farfalle
Rigatoni
Linguine
Tagliatelle | Bandnudeln
Lasagneplatten | Lasagne Platten; Lasagneblätter
Suppennudeln
Reisnudeln | Glasnudeln
Mie-Nudeln | Mie Nudeln; Ramen Nudeln
Nudeln | Pasta
Couscous
Bulgur
Quinoa
Hirse
Polenta | Maisgrieß
Buchweizen
Rote Linsen | Linsen rot
Berglinsen | Berg Linsen
Belugalinsen | Beluga Linsen
Tellerlinsen | Linsen braun
Linsen
Kichererbsen
Kidneybohnen | Kidney Bohnen
Weiße Bohnen | Bohnen weiß; Cannellini Bohnen
Weiße Riesenbohnen | Butterbohnen; Riesenbohnen
Schwarze Bohnen | Bohnen schwarz
Baked Beans
Mais | Gemüsemais; Goldmais
Erbsen und Möhren | Erbsen & Möhren; Erbsen mit Möhren
Tomatenmark | Tomatenmark dreifach konzentriert; Tomatenmark 2-fach konzentriert; Tomatenmark 3-fach konzentriert
Passierte Tomaten | Passata; Tomaten passiert; Passata di Pomodoro
Gehackte Tomaten | Tomaten gehackt; Tomaten stückig; Stückige Tomaten; Tomatenstücke; Pizzatomaten; Polpa
Geschälte Tomaten | Tomaten geschält; Pelati
Getrocknete Tomaten | Tomaten getrocknet
Tomatensauce | Tomatensoße; Pastasauce; Pastasoße; Nudelsoße; Nudelsauce
Pesto rosso | Pesto rot; rotes Pesto
Pesto verde | Pesto; Pesto grün; grünes Pesto; Pesto Basilico
Kokosmilch | Kokosnussmilch; Kokos Milch
Oliven grün | grüne Oliven
Oliven schwarz | schwarze Oliven; Kalamata Oliven
Kapern
Gewürzgurken | Saure Gurken; Cornichons; Gurken Sticks
Sauerkraut
Jackfruit
Artischocken | Artischockenherzen
Sojagranulat | Sojageschnetzeltes; Soja Granulat; Sojaschnetzel
Olivenöl | Natives Olivenöl extra; Olivenöl extra vergine
Rapsöl
Sonnenblumenöl
Bratöl
Sesamöl
Kokosöl | Kokosfett
Apfelessig
Balsamico | Balsamicoessig; Aceto Balsamico; Aceto Balsamico di Modena
Weißweinessig
Reisessig
Essig | Tafelessig; Branntweinessig
Sojasauce | Sojasoße; Soja Sauce; Shoyu; Tamari
Sriracha
Ketchup | Tomatenketchup; Tomaten Ketchup
Senf | Senf mittelscharf; mittelscharfer Senf
Vegane Mayonnaise | Mayonnaise vegan; Mayo vegan; Mayonnaise; Vegane Mayo
Currypaste rot | rote Currypaste
Currypaste grün | grüne Currypaste
Miso | Misopaste; Miso Paste
Tahini | Tahin; Sesammus; Sesampaste
Gemüsebrühe | Gemüsebrühe Pulver; Gemüse Brühe
Röstzwiebeln
Zwiebelschmalz
Hefeflocken | Edelhefeflocken; Edelhefe Flocken
Tortilla-Wraps | Wraps; Tortillas; Weizen Tortillas; Tortilla Wraps
Taco-Schalen | Tacos; Taco Shells
""",
    BAKING: """
Weizenmehl Type 405 | Mehl; Weizenmehl; Mehl Typ 405; Mehl Type 405
Weizenmehl Type 550 | Mehl Typ 550; Mehl Type 550
Weizenmehl Type 1050 | Mehl Typ 1050; Mehl Type 1050
Dinkelmehl | Dinkelmehl Type 630
Dinkelvollkornmehl
Weizenvollkornmehl | Vollkornmehl
Kichererbsenmehl
Speisestärke | Maisstärke; Stärke
Zucker | Raffinadezucker; Feinzucker; Weißzucker
Brauner Zucker | Rohrzucker; Rohrohrzucker; Zucker braun
Puderzucker
Vanillezucker | Bourbon Vanillezucker; Vanillinzucker
Backpulver
Natron | Speisenatron
Trockenhefe | Hefe trocken; Trockenbackhefe
Agavendicksaft | Agavensirup
Ahornsirup
Dattelsirup
Kakaopulver | Kakao; Backkakao
Backschokolade | Kuvertüre
Kokosraspeln | Kokosraspel
Paniermehl | Semmelbrösel
Grieß | Weichweizengrieß
Salz | Speisesalz; Jodsalz; Meersalz
Pfeffer | Schwarzer Pfeffer; Pfeffer schwarz
Paprikapulver edelsüß | Paprika edelsüß
Paprikapulver rosenscharf | Paprika rosenscharf; Paprikapulver scharf
Paprikapulver geräuchert | Paprika geräuchert
Kreuzkümmel | Cumin
Currypulver | Curry
Kurkuma
Garam Masala
Koriander gemahlen
Chiliflocken | Chili Flocken
Zimt | Ceylon Zimt; Zimt gemahlen
Muskatnuss | Muskat
Oregano
Thymian
Kräuter der Provence
Italienische Kräuter
Lorbeerblätter | Lorbeer
Knoblauchpulver
Zwiebelpulver
""",
    BREAD: """
Brot | Bauernbrot; Mischbrot
Vollkornbrot
Toastbrot | Toast; Buttertoast; Sandwichtoast
Vollkorntoast | Toast Vollkorn
Brötchen
Aufbackbrötchen | Baguettebrötchen; Brötchen zum Aufbacken
Baguette
Ciabatta
Knäckebrot
Haferflocken zart | zarte Haferflocken; Haferflocken Feinblatt
Haferflocken kernig | kernige Haferflocken; Haferflocken Großblatt
Haferflocken | Hafer
Müsli | Früchtemüsli
Knuspermüsli | Crunchy Müsli; Granola
Cornflakes
Konfitüre | Marmelade; Fruchtaufstrich
Erdnussbutter | Erdnussmus; Erdnusscreme
Mandelmus
Cashewmus
Schokocreme | Nussnougatcreme; Nuss Nougat Creme; Nutella; Schokoaufstrich
Brotaufstrich | Streichcreme; Aufstrich
""",
    SNACKS: """
Zartbitterschokolade | Dunkle Schokolade; Schokolade zartbitter; Edelbitterschokolade
Schokolade | Tafelschokolade
Kekse | Butterkekse; Cookies
Reiswaffeln
Maiswaffeln
Salzstangen | Salzsticks
Kartoffelchips | Chips
Tortilla-Chips | Tortilla Chips; Nachos
Popcorn
Gummibärchen | Fruchtgummi
Müsliriegel | Riegel
Erdnüsse
Mandeln
Cashewkerne | Cashews; Cashewnüsse
Walnüsse | Walnusskerne
Haselnüsse | Haselnusskerne
Pistazien
Pinienkerne
Sonnenblumenkerne
Kürbiskerne
Leinsamen | Leinsaat
Chiasamen | Chia Samen; Chia
Sesam | Sesamsamen
Studentenfutter
Rosinen | Sultaninen
Datteln | Medjool Datteln
Getrocknete Aprikosen | Aprikosen getrocknet; Soft Aprikosen
""",
    DRINKS: """
Milch | Pflanzenmilch; Pflanzendrink; Barista Drink; Vollmilch; H-Milch
Mineralwasser | Wasser; Sprudel; Mineralwasser medium; Mineralwasser still
Apfelsaft
Orangensaft
Multivitaminsaft
Traubensaft
Zitronensaft
Apfelschorle
Cola
Limonade
Eistee
Bier
Alkoholfreies Bier | Bier alkoholfrei
Weißwein
Rotwein
Sekt
Kaffeebohnen | Kaffee ganze Bohnen; Ganze Bohnen; Espressobohnen
Kaffee gemahlen | Filterkaffee; Kaffee; Röstkaffee gemahlen
Kaffeekapseln
Espresso
Grüner Tee
Schwarzer Tee
Früchtetee
Kräutertee
Pfefferminztee | Pfefferminz Tee
""",
    HOUSEHOLD: """
Toilettenpapier | Klopapier; WC Papier
Küchenrolle | Küchentücher; Haushaltsrolle; Küchenrollen
Taschentücher | Papiertaschentücher
Müllbeutel | Mülltüten; Müllsäcke
Gelbe Säcke
Geschirrspültabs | Spülmaschinentabs; Geschirrspüler Tabs; Spülmaschinen Tabs
Geschirrspülsalz | Regeneriersalz; Spezialsalz
Klarspüler
Spülmittel | Geschirrspülmittel; Handspülmittel
Spülschwämme | Schwämme; Topfreiniger
Waschmittel | Vollwaschmittel; Universalwaschmittel
Colorwaschmittel | Color Waschmittel
Weichspüler
Allzweckreiniger | Universalreiniger
Badreiniger
WC-Reiniger | WC Reiniger; Toilettenreiniger
Glasreiniger
Entkalker
Backpapier
Alufolie | Aluminiumfolie
Frischhaltefolie
Gefrierbeutel
Seife | Handseife; Flüssigseife
Duschgel
Shampoo
Spülung | Haarspülung
Zahnpasta | Zahncreme
Zahnbürsten | Zahnbürste
Zahnseide
Deo | Deodorant; Deospray; Deoroller
Rasierklingen
Wattestäbchen
Wattepads
Pflaster
Sonnencreme
Batterien AA
Batterien AAA
""",
    BABY: """
Windeln
Feuchttücher | Baby Feuchttücher
Babybrei | Brei; Babygläschen; Gläschen
Milchbrei | Abendbrei
Folgemilch | Anfangsmilch; Pre-Nahrung; Babymilch
Quetschies | Quetschie; Fruchtpüree im Beutel
Wundschutzcreme
""",
    PETS: """
Katzenfutter | Katzen Nassfutter; Katzen Trockenfutter
Katzensnacks | Katzen Snacks; Leckerlis Katze
Katzenstreu
""",
}


def _parse() -> list[tuple[str, str, list[str]]]:
    entries = []
    for category, block in _LINES.items():
        for line in block.strip().splitlines():
            name, _, aliases = line.partition("|")
            entries.append((name.strip(), category, [a.strip() for a in aliases.split(";") if a.strip()]))
    return entries


ENTRIES = _parse()
