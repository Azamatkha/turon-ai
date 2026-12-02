"""Kurs hisobida yo'nalish: mijoz valyutani bankdan oladimi yoki bankka sotadimi."""

import pytest

from src.knowledge.answer_helpers import _rates_calculation, _rates_direction

DATA = {
    "channels": [
        {
            "key": "tab1",
            "label": "Ayirboshlash shoxobchasida",
            "rows": [{"code": "USD", "buy": 11970, "sell": 12050, "cb": 12021.82}],
        }
    ]
}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("22.4 dollar qancha so'm boladi", None),
        ("bankdan sotib olsamchi", "buy"),
        ("dollar olmoqchiman", "buy"),
        ("xochu kupit 100 dollarov", "buy"),
        ("100 dollar sotsam", "sell"),
        ("dollar sotmoqchiman", "sell"),
        ("prodam 100 dollarov", "sell"),
        # Kurs NOMI yo'nalish emas
        ("sotib olish kursi qancha", None),
        ("sotish kursi", None),
    ],
)
def test_direction(text: str, expected: str | None) -> None:
    assert _rates_direction(text) == expected


def test_unknown_direction_shows_both() -> None:
    text = _rates_calculation("22.4 dollar qancha so'm", DATA, {"USD"}, set())
    assert "bankka sotsangiz (bankning sotib olish kursi 11 970): 268 128 so'm" in text
    assert "bankdan sotib olsangiz (bankning sotish kursi 12 050): 269 920 so'm" in text


def test_client_buys_uses_sell_rate() -> None:
    text = _rates_calculation("22.4 dollar bankdan sotib olsam", DATA, {"USD"}, set())
    assert "269 920 so'm" in text
    assert "268 128" not in text


def test_explicit_direction_overrides_text() -> None:
    # Follow-up: summa routerning so'rovidan, yo'nalish hozirgi savoldan
    text = _rates_calculation("22.4 dollar so'mda", DATA, {"USD"}, set(), "buy")
    assert "269 920 so'm" in text
    assert "bankka sotsangiz" not in text


def test_client_sells_uzs_target() -> None:
    text = _rates_calculation("1 mln so'm olish uchun dollar sotsam", DATA, {"USD"}, set())
    assert "bankka (bankning sotib olish kursi 11 970) 83.54 USD sotasiz" in text
    assert "sotib olsangiz" not in text
