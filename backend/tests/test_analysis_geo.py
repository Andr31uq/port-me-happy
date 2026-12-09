"""County resolution (ARHITECTURE §3, RISKS §4 geography cases)."""

import pytest

from analysis.geo import county_from_location, location_in_text, resolve_county


@pytest.mark.parametrize(
    ("location", "text", "expected"),
    [
        ("Bacău", "La mine în Bacău nu e semnal", "BC"),
        ("Bacau", "la mine in bacau nu e semnal", "BC"),  # no diacritics
        ("Cluj-Napoca", "Stau in Cluj-Napoca si fibra Digi e ok", "CJ"),
        ("Arad", "Orange in Arad e varza", "AR"),  # city named like its county -> one code, no double count
        ("Ilfov", "in judetul Ilfov nu am 5G", "IF"),
        ("jud. Prahova", "comuna mea, jud. Prahova, n-are 4G", "PH"),
        ("sector 3", "in sector 3 Digi pica seara", "B"),
        ("București", "în București merge bine", "B"),
        # Ștefănești exists in Argeș and Botoșani: unknown unless the county is named too
        ("Ștefănești", "la Ștefănești nu am semnal", None),
        ("Ștefănești, Argeș", "la Ștefănești, Argeș nu am semnal", "AG"),
        # city names that are common words / first names need a place cue
        ("Roman", "Roman a zis ca Orange e scump", None),
        ("Roman", "din Roman, semnalul Vodafone e slab", "NT"),
        ("Victoria", "Victoria a trecut la Digi", None),
        ("Brad", "in Brad nu e acoperire", "HD"),
        # not in the text -> not trusted
        ("Iași", "semnal slab la mine acasa", None),
        # unknown place
        ("Springfield", "in Springfield nu am semnal", None),
        (None, "orice text", None),
        ("", "orice text", None),
    ],
)
def test_county_from_location(location, text, expected):
    assert county_from_location(location, text) == expected


def test_place_county_wins_and_is_validated():
    assert resolve_county("cj", "Bacău", "la mine în Bacău") == "CJ"  # store address first
    assert resolve_county("XX", "Bacău", "la mine în Bacău") == "BC"  # invalid code -> fall back to text
    assert resolve_county(None, None, "nimic") is None


def test_location_in_text_whole_words():
    assert location_in_text("Deva", "in Deva e bine")
    assert not location_in_text("Deva", "Devastator serviciu")
    assert not location_in_text("Arad", "Aradului")  # partial word
