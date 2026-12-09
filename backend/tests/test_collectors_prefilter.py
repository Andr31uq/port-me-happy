"""Pre-filter rules from docs/ARHITECTURE.md §4 (synthetic sentences, never shown on a screen)."""

import pytest

from collectors import prefilter


@pytest.mark.parametrize(
    "text",
    [
        "Am semnal prost la Orange de o saptamana",
        "Digi mobil are oferte mai bune decat altii",
        "RCS-RDS mi-a instalat internetul in doua zile",
        "Cei de la Vodafone nu raspund la telefon deloc",
        "Mi-am facut portarea pe YOXO luna trecuta",
        "ORANGE ROMÂNIA m-a taxat de doua ori pe factura",  # upper case + diacritics
        "Telekom a fost preluat si acum sunt la Vodafone",
    ],
)
def test_brand_in_text_makes_a_candidate(text):
    result = prefilter.evaluate(text)
    assert result.is_candidate and result.skip_reason is None and result.lang == "ro"


def test_brand_alias_needs_word_boundaries():
    # "digital" and "orangerie" must not count as Digi / Orange
    assert not prefilter.mentions_brand("Televiziunea digitala nu mai merge deloc de ieri")
    assert not prefilter.mentions_brand("Am mancat la orangerie dupa ce am plecat")
    assert prefilter.mentions_brand("Merge bine internetul de la digi.")


def test_brands_in_maps_aliases_to_brand_keys():
    assert prefilter.brands_in("Orange si Vodafone au crescut preturile") == {"orange", "vodafone"}
    assert prefilter.brands_in("portare de la RCS-RDS la yoxo") == {"digi", "yoxo"}
    assert prefilter.brands_in("nimic despre operatori aici") == set()


def test_brand_hint_replaces_the_alias():
    text = "Nu mai am semnal in casa de trei zile, ce pot face?"
    assert prefilter.evaluate(text).skip_reason == "no_brand"
    assert prefilter.evaluate(text, brand_hint="orange").is_candidate


def test_too_short():
    result = prefilter.evaluate("Orange prost", brand_hint="orange")  # 12 characters
    assert (result.is_candidate, result.skip_reason) == (False, "too_short")
    assert prefilter.evaluate("  Orange  e ok.  ").skip_reason == "too_short"  # spaces do not count


def test_not_romanian():
    result = prefilter.evaluate("My Orange subscription is too expensive and the support never answers")
    assert (result.is_candidate, result.skip_reason, result.lang) == (False, "not_romanian", "en")


def test_romanian_without_diacritics_is_still_romanian():
    # langdetect alone reads these short, diacritic-less sentences as Italian / Tagalog
    for text in ("La fel si la mine, doar in browser.", "Sa fii sanatos, bun venit la Digi!"):
        assert prefilter.detect_language(text) == "ro"


def test_reason_order_short_before_language_before_brand():
    assert prefilter.evaluate("ok").skip_reason == "too_short"
    assert prefilter.evaluate("This operator has a very bad coverage").skip_reason == "not_romanian"
    assert prefilter.evaluate("Nu am semnal deloc in zona asta de mult").skip_reason == "no_brand"


def test_language_detection_is_deterministic():
    text = "Serviciul de la Orange este ok dar uneori cam lent seara"
    assert {prefilter.detect_language(text) for _ in range(20)} == {"ro"}
