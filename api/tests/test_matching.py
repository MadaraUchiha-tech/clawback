import pytest

from clawback.matching import closest, is_charge, key_of


def test_codes_survive_a_blurry_photo() -> None:
    assert key_of("TOM025", "x") == key_of("T0MO25", "y")
    assert key_of("OILEV5", "x") == key_of("OILEVS", "y")
    assert key_of("TOM025", "x") != key_of("TOM026", "x")


def test_names_ignore_case_and_spacing() -> None:
    assert key_of(None, "Red onions net 10 kg") == key_of(None, "RED ONIONS  NET 10KG")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("OLIVE OIL EXTRA VIRGN 5LTR", "oil5"),
        ("OLIVE OIL EXTRA VIRGIN 1LTR", "oil1"),
        ("OLIVE OIL EXTRA VIRGIN 3LTR", None),
        ("Lemons 113ct", None),
    ],
)
def test_similar_names_need_the_same_size(text: str, expected: str | None) -> None:
    assert (
        closest(text, {"OLIVE OIL EXTRA VIRGIN 5LTR": "oil5", "OLIVE OIL EXTRA VIRGIN 1LTR": "oil1"})
        == expected
    )


def test_charges() -> None:
    assert is_charge("FUEL SURCHARGE")
    assert not is_charge("Feta cheese 900g")
