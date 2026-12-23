"""Finds a category for articles that are not in the built-in list.

In this order: the words in the name, the product category from Open Food Facts, Claude (if set up).
The first two answer right away, the rest is done by a background thread.
"""

import logging
import re
import time
from typing import TYPE_CHECKING

import catalog as c
import claude
import names
import openfoodfacts as off

if TYPE_CHECKING:
    from store import Store

log = logging.getLogger("pantry.sorting")

LOOKUP_PAUSE_S = 1.0  # Open Food Facts asks for patience
IMPORT_PAUSE_S = 2.0  # several new articles are sorted together
BATCH = 60

# Categories of Open Food Facts. A product has many of them, so the first hit in this order counts.
_TAGS = [
    (c.FROZEN, "frozen-foods frozen-desserts ice-creams-and-sorbets ice-creams"),
    (c.PETS, "open-pet-food-facts pet-food"),
    (c.BABY, "baby-foods baby-milks infant-formulas"),
    (c.HOUSEHOLD, "open-beauty-facts open-products-facts non-food-products"),
    (c.PRODUCE, "fresh-fruits fresh-vegetables"),
    (c.STAPLES, "coconut-milks canned-foods"),
    (c.CHILLED, "hummus tofu tempeh seitan meat-alternatives meat-analogues margarines yogurts non-dairy-yogurts "
                "dairy-desserts non-dairy-desserts cheeses cheese-substitutes creams plant-based-creams "
                "plant-based-creams-for-cooking fresh-pasta gnocchi pie-dough refrigerated-foods eggs meats sausages "
                "fishes prepared-salads"),
    (c.DRINKS, "plant-based-milk-alternatives beverages teas coffees instant-beverages beverage-preparations"),
    (c.BAKING, "flours sugars syrups sweeteners spices culinary-plants herbs salts baking-powders starches "
               "cocoa-powders cocoa-and-chocolate-powders food-additives baking-mixes dessert-mixes vanilla-sugars"),
    (c.BREAD, "breads viennoiseries breakfast-cereals sweet-spreads jams chocolate-spreads hazelnut-spreads "
              "nut-butters peanut-butters oilseed-purees honeys salted-spreads spreads crispbreads"),
    (c.SNACKS, "snacks sweet-snacks salty-snacks biscuits-and-cakes chocolates candies confectioneries crisps "
               "nuts dried-fruits bars popcorn puffed-cereal-cakes"),
    (c.STAPLES, "pastas pastas-and-dumplings noodles rices pulses legumes cereal-grains cereal-semolinas sauces "
                "vegetable-oils vegetable-fats vinegars mustards ketchup soups broths bouillon-cubes pickles olives "
                "condiments dips meals cereals-and-their-products"),
    (c.SNACKS, "seeds"),
    (c.CHILLED, "dairies dairy-substitutes"),
]

# Words in article names: "-tee" is the end of a word, "eis" a whole word. The longest hit wins.
_WORDS = {
    c.FROZEN: """
        tk tiefkühl tiefgekühlt tiefgefroren gefroren eis -speiseeis -eiscreme sorbet -pommes -kroketten
        -rösti wedges -tiefkühlpizza""",
    c.PETS: """
        -katzenfutter -hundefutter -tierfutter -katzenstreu katzensnacks katzensnack katzenmilch katzenminze
        -leckerlis -vogelfutter""",
    c.BABY: """
        -babybrei -milchbrei -obstbrei -getreidebrei -abendbrei -gemüsebrei -folgemilch -anfangsmilch
        pre-nahrung prenahrung -säuglingsnahrung -babynahrung quetschie quetschies -windeln windelhosen
        -schnuller -wundschutzcreme -feuchttücher babygläschen gläschen beikostöl""",
    c.HOUSEHOLD: """
        -reiniger -spülmittel -waschmittel -weichspüler -tabs -seife -shampoo -duschgel -zahnpasta
        -zahncreme -zahnbürste -zahnbürsten -deo -papier -papiertücher -tücher -schwamm -schwämme -lappen
        -beutel -tüten -säcke -folie -batterien -batterie knopfzellen -kerzen -teelichter streichhölzer
        -binden -tampons slipeinlagen kondome handcreme gesichtscreme tagescreme nachtcreme körpercreme
        rasiercreme -lotion bodylotion sonnenmilch -rasierer -klingen -pflaster -handschuhe -servietten
        -staubsaugerbeutel haargel haarspray haarwachs mundspülung mundwasser lippenpflege -bürste -bürsten
        -entferner fleckensalz scheuermilch -duftspray grillkohle grillanzünder küchenrolle küchenrollen
        -stäbchen -pads desinfektionsmittel -kleber glühbirne glühbirnen""",
    c.CHILLED: """
        -tofu -joghurt -jogurt -skyr -quark -käse -frischkäse -schnitzel -würstchen -wurst -aufschnitt
        -salami -burger -patty -patties -nuggets -bratlinge -bällchen -falafel -hack -gyros -geschnetzeltes
        -filet -filets -feta -mozzarella -butter -sahne -cuisine -pudding -dessert -teig -spätzle
        -tortellini -ravioli -maultaschen -schupfnudeln -salat -zaziki -tzatziki -aioli -kimchi -hummus eier
        cremefine -schmand -creme-fraiche -parmesan -gouda""",
    c.STAPLES: """
        -nudeln -pasta -spaghetti -reis -linsen -bohnen -erbsen -öl -essig -sauce -soße -sosse -saucen
        -ketchup -senf -mayonnaise -mayo -dressing -brühe -bouillon -fond -suppe -eintopf -curry -pesto
        -mark -paste -konserve -oliven -gurken -antipasti -couscous -bulgur -granulat -schmalz -chutney
        -relish -salsa -dip -mus -kompott -püree -knödel -klöße fertiggericht -bolognese -ramen -chili
        -flocken -kapern -peperoni -schnetzel tortilla tortillas wraps reispapier wasabi nori noriblätter""",
    c.BAKING: """
        -mehl -zucker -stärke -sirup -dicksaft -hefe -backmischung -gewürz -gewürzmischung -pulver -salz
        -pfeffer -extrakt -aroma -streusel -kuvertüre -glasur -raspeln -zimt vanilleschote vanilleschoten
        -süßstoff -stevia -erythrit xylit -grieß -kardamom nelken sternanis -marzipan marzipanrohmasse
        -natron -agar agartine -puddingpulver -milchpulver -ersatz lebensmittelfarbe oblaten -kräuter anis
        kümmel -samen bockshornklee""",
    c.BREAD: """
        -brot -brötchen -toast -baguette -bagel -bagels -croissant -croissants -müsli -granola -porridge
        -haferflocken -cornflakes -flakes -crunchy -aufstrich -marmelade -konfitüre -gelee -honig -nussmus
        -erdnussmus -mandelmus -zwieback -knäcke -knäckebrot -schokocreme -brezeln -brezel -fladenbrot -pita
        -stollen -hefezopf -kuchen""",
    c.SNACKS: """
        -schokolade -keks -kekse -plätzchen -lebkuchen -riegel -chips -flips -cracker -bonbons -bonbon
        -lutscher -gummi -gummis -lakritz -waffeln -waffel -nüsse -nuss -mandeln -kerne -rosinen -datteln
        -cranberries -brownies -brownie -cookies -muffins -pralinen -kaugummi -kaugummis -popcorn
        salzstangen salzsticks nussecken zimtsterne -snack -snacks spekulatius dominosteine -trockenfrüchte
        -nachos adventskalender marshmallows""",
    c.DRINKS: """
        -tee -saft -schorle -wasser -limonade -limo cola -bier -wein -sekt -kaffee -espresso -cappuccino
        -drink -milch -getränk -getränke -smoothie -nektar -likör -schnaps gin rum -wodka -whisky -aperol
        tonic mate shot shots -teebeutel -kakao -glühwein -punsch -prosecco -radler -brause trinkschokolade
        -kapseln -kaffeepads -energy""",
}
_WHOLE: dict[str, str] = {}
_ENDS: dict[str, str] = {}
for _category, _words in _WORDS.items():
    for _word in _words.split():
        (_ENDS if _word.startswith("-") else _WHOLE)[_word.lstrip("-")] = _category
# Longest ending first, so the search can stop at the first hit
_ENDS = dict(sorted(_ENDS.items(), key=lambda e: -len(e[0])))


def by_name(name: str) -> str:
    """Category from the words in a name, OTHER if they say nothing."""
    known = names.category_for(name, exact=True)
    if known != c.OTHER:
        return known
    # What comes after "mit" or "in" is an ingredient, but "gefroren" can be anywhere
    head = names.head(name)
    best, found = 0, ""
    for word in names.key(name).split():
        if _WHOLE.get(word) == c.FROZEN:
            return c.FROZEN
    for word in names.key(head).split():
        if word in _WHOLE and len(word) >= best:
            best, found = len(word), _WHOLE[word]
        for end, category in _ENDS.items():
            if word.endswith(end):
                if len(end) >= best:
                    best, found = len(end), category
                break
    return found or names.category_for(name)


def by_tags(tags: list[str]) -> str:
    """Category from the tags of Open Food Facts, "" if none fits."""
    known = {re.sub(r"^en:", "", t) for t in tags}
    return next((category for category, wanted in _TAGS if known & set(wanted.split())), "")


class Sorter:
    def __init__(self, store: "Store", options: dict) -> None:
        self.store = store
        self.api_key = options.get("claude_api_key") or ""
        self.model = options.get("claude_model") or ""
        self.running = False

    @property
    def busy(self) -> bool:
        return self.running or self.store.unsorted_added.is_set()

    def process(self) -> None:
        for article in self.store.unsorted():
            category = by_name(article["name"])
            if category == c.OTHER:
                category = self._by_products(article["id"])
            if category:
                self.store.sort_article(article["id"], category)
        rest = self.store.unsorted()
        if not self.api_key:
            return  # stays unsorted, so a key that is added later still helps
        for start in range(0, len(rest), BATCH):
            part = rest[start:start + BATCH]
            answer = claude.categorize(self.api_key, self.model, [a["name"] for a in part], c.CATEGORIES)
            for article in part:
                if article["name"] in answer:
                    self.store.sort_article(article["id"], answer[article["name"]])

    def _by_products(self, article_id: int) -> str:
        found = ""
        for product in self.store.details(article_id)["products"]:
            category = product["category"]
            if category is None:  # scanned before the app remembered this
                try:
                    info = off.lookup(product["barcode"])
                except off.LookupFailedError:
                    continue
                category = by_tags(info["categories"]) if info else ""
                self.store.set_product_category(product["barcode"], category)
                time.sleep(LOOKUP_PAUSE_S)
            found = found or category
        return found

    def run(self) -> None:
        """Background thread: once at the start and then for every new article without a category."""
        while True:
            self.running = True
            self.store.unsorted_added.clear()
            try:
                self.process()
            except claude.ClaudeError as err:
                log.warning("Sorting with Claude failed, trying again with the next new article: %s", err)
            except Exception:  # the thread has to survive everything
                log.exception("Sorting articles into categories failed")
            self.running = False
            self.store.unsorted_added.wait()
            time.sleep(IMPORT_PAUSE_S)
