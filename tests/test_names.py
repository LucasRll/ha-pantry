import pytest

import catalog
import names
import sorting


@pytest.mark.parametrize(("product", "generic", "brand", "expected"), [
    ("Tomatenmark 200 g", "", "Mutti", "Tomatenmark"),
    ("Bio Tomatenmark 2-fach konzentriert", "", "Oro di Parma", "Tomatenmark"),
    ("Räuchertofu 200g", "", "Taifun", "Räuchertofu"),
    ("Räucher-Tofu", "", "Taifun", "Räuchertofu"),
    ("Tofu Natur", "", "Taifun", "Naturtofu"),
    ("Seidentofu", "", "", "Seidentofu"),
    ("Penne Rigate n.73", "", "Barilla", "Penne"),
    ("Spaghetti n°5", "", "Barilla", "Spaghetti"),
    ("Gut&Günstig Tomaten stückig", "", "Gut&Günstig,Edeka", "Gehackte Tomaten"),
    ("Barista", "Haferdrink", "Oatly", "Milch"),
    ("Soja Drink ungesüßt 1L", "", "Alpro", "Milch"),
    ("Kokosmilch 400 ml", "", "", "Kokosmilch"),
    ("Toilettenpapier 3-lagig 10 Rollen", "", "", "Toilettenpapier"),
])
def test_sure_matches(product, generic, brand, expected):
    match = names.match_product(product, generic, brand, [], {})
    assert (match.name, match.sure) == (expected, True)


@pytest.mark.parametrize(("product", "expected"), [
    ("Tofu Basilikum", "Tofu Basilikum"),
    ("Räuchertofu Mandel Sesam", "Räuchertofu"),
    ("Tomatensauce mit Basilikum", "Tomatensauce"),
    ("Haferkekse mit Schokolade", "Haferkekse"),
    ("Kichererbsen in Wasser", "Kichererbsen"),
])
def test_unsure_matches_ask_for_a_look(product, expected):
    match = names.match_product(product, "", "", [], {})
    assert (match.name, match.sure) == (expected, False)


def test_own_names_win_over_the_catalog():
    assert names.match_product("Passata", "", "", [], {"passata": "Tomatenpassata"}).name == "Tomatenpassata"


def test_plant_drink_by_category():
    assert names.match_product("No Milk 3,5%", "", "", ["en:plant-based-milk-alternatives"], {}).name == "Milch"


def test_clean_never_returns_nothing():
    assert names.clean("Bio", "") == "Bio"
    assert names.clean("Oatly", "Oatly") == "Oatly"


def test_split_entries():
    text = "2x Penne, Spinat TK\n3 Tofu;Mehl Typ 405, 8 Kräuter, Räuchertofu x2,, "
    assert names.split_entries(text) == [
        ("Penne", 2), ("Spinat TK", 1), ("Tofu", 3), ("Mehl Typ 405", 1), ("8 Kräuter", 1), ("Räuchertofu", 2)]


def test_catalog_spellings_are_unique():
    seen = {}
    for name, category, aliases in catalog.ENTRIES:
        assert category in catalog.CATEGORIES
        for spelling in (name, *aliases):
            k = names.key(spelling)
            assert seen.setdefault(k, name) == name, f"{spelling!r}: {seen[k]} / {name}"


@pytest.mark.parametrize(("name", "category"), [
    ("Penne", catalog.STAPLES), ("Penne Vollkorn", catalog.STAPLES), ("Tofu Basilikum", catalog.CHILLED),
    ("Apfel Chips", catalog.SNACKS), ("Irgendwas", catalog.OTHER)])
def test_category(name, category):
    assert sorting.by_name(name) == category
