"""Filial (hudud) bo'yicha xodim so'rovlari — 2026-11-26 javoblar jurnalidan.

* "Sirdaryo IPsi nechchi" — "IPsi" tanilmay, savol mahsulot qidiruviga ketgan
  va javobni model (15 xodimdan 3 tasini) yozgan;
* "Sirsaryo Kichik biznesni IP si nima" — imlo xatosi bor joy nomi tashlab
  yuborilib, "biznes" so'zi bo'yicha Chakana biznes departamenti qaytgan."""

from typing import Any

import pytest

from src.knowledge import usecases as uc_mod
from src.knowledge.answer_helpers import (
    _format_employee_answer,
    _has_employee_intent,
    _ip_lookup_numbers,
    _match_employees_ex,
)
from src.knowledge.usecases import AnswerQuestionUseCase


def _emp(fish: str, dept: str, pos: str, ip: str = "", division: str = "") -> dict[str, Any]:
    return {
        "fish": fish, "department": dept, "division": division,
        "position": pos, "ip": ip, "phone": "",
    }


DEPUTY = _emp("Qo'ziboyev Ilhom Abduazizovich", "Sirdaryo BXM", "Rahbar o'rinbosari", "4601")
CONTROL = _emp("Rizoxodjayeva Maftuna", "SIRDARYO BXM", "So'ngi nazorat xodimi", "4602")
OPER = _emp(
    "Maxmudov Temur Muxtorovich", "Operatsion departament",
    "Katta nazoratchi (Sirdaryo BXM bo'yicha)", "4603",
)
SMALL = _emp("Aliyev Jasur", "Sirdaryo BXM", "Kichik biznes bo'yicha menejer", "4610")
CHAKANA_1 = _emp("Talipov Alisher", "CHAKANA BIZNES DEPARTAMENTI", "Departament direktori", "1500")
CHAKANA_2 = _emp("Rayimov Bexzod", "CHAKANA BIZNES DEPARTAMENTI", "Bosh mutaxassis", "1501")
SURXON = _emp("Toshev Olim", "Surxondaryo BXM", "Kassir", "4801")
BUXOROV = _emp("Buxorov Anvar", "Risk departamenti", "Mutaxassis", "2301")
BUXORO = _emp("Karimova Dilnoza", "Buxoro BXM", "Kassir", "4201")

SIRDARYO = [DEPUTY, CONTROL, OPER]
OTHERS = [CHAKANA_1, CHAKANA_2, SURXON, BUXOROV, BUXORO]


@pytest.mark.parametrize(
    "q",
    ["sirdaryo ipsi nechchi", "sirdaryo iplari", "sirdaryo ipisi", "sirdaryo aypisi", "sirdaryo ip"],
)
def test_ip_word_with_suffix_is_employee_intent(q: str) -> None:
    assert _has_employee_intent(q)


@pytest.mark.parametrize("q", ["ipoteka krediti foizi", "ipak yo'li filiali manzili"])
def test_similar_words_are_not_ip(q: str) -> None:
    assert not _has_employee_intent(q)


def test_ip_suffix_with_number() -> None:
    assert _ip_lookup_numbers("2206 ipsi kimniki") == ["2206"]


@pytest.mark.parametrize(
    "q",
    [
        "sirdaryo ipsi nechchi",
        "sirdaryo ip raqamlari",
        "sirdaryoning ichki raqamlari",
        "sirdaryo bxm ichki raqamlari",
        "sirdaryo viloyati filiali xodimlari",
        "sirsaryo ip si nima",  # imlo xatosi
    ],
)
def test_branch_list_is_complete(q: str) -> None:
    """Filialning o'z xodimlari va boshqa bo'limdagi "(Sirdaryo BXM bo'yicha)"
    xodimlar — hammasi, IP tartibida; boshqa filial aralashmaydi."""
    found, note = _match_employees_ex(SIRDARYO + OTHERS, q)
    assert found == SIRDARYO
    assert note is not None and "Sirdaryo BXM" in note
    text = _format_employee_answer(found, q, note)
    assert "4601" in text and "4603" in text and "4801" not in text


def test_branch_with_topic_is_narrowed() -> None:
    found, _ = _match_employees_ex(
        [*SIRDARYO, SMALL, *OTHERS], "sirsaryo kichik biznesni ip si nima"
    )
    assert found == [SMALL]


def test_branch_role_is_narrowed() -> None:
    found, _ = _match_employees_ex(SIRDARYO + OTHERS, "sirdaryo rahbari ipsi")
    assert found == [DEPUTY]


def test_branch_without_topic_says_so() -> None:
    """Filialda "kichik biznes" xodimi yo'q — begona departament emas, filial
    xodimlari, va topilmagani ochiq aytiladi."""
    found, note = _match_employees_ex(
        SIRDARYO + OTHERS, "sirsaryo kichik biznesni ip si nima"
    )
    assert found == SIRDARYO
    assert note is not None
    assert "kichik biznes" in note and "topilmadi" in note and "Sirdaryo BXM" in note


def test_branch_with_person_name() -> None:
    found, _ = _match_employees_ex(SIRDARYO + OTHERS, "sirdaryo bxm maftuna ip raqami")
    assert found == [CONTROL]


def test_surname_like_place_is_a_person() -> None:
    found, _ = _match_employees_ex(SIRDARYO + OTHERS, "buxorov ip raqami")
    assert found == [BUXOROV]


def test_partial_department_match_is_not_presented_as_exact() -> None:
    found, note = _match_employees_ex([CHAKANA_1, CHAKANA_2], "kichik biznes ip raqamlari")
    assert found == [CHAKANA_1, CHAKANA_2]
    assert note is not None and "aynan mos bo'lim topilmadi" in note


def test_exact_department_has_no_warning() -> None:
    found, note = _match_employees_ex([CHAKANA_1, CHAKANA_2], "chakana biznes ip raqamlari")
    assert found == [CHAKANA_1, CHAKANA_2] and note is None


@pytest.mark.asyncio
async def test_route_answers_by_code_even_if_branch_is_in_catalog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uc = AnswerQuestionUseCase(embedder=None, store=None, ai_client=None)  # type: ignore[arg-type]

    async def users() -> list[dict[str, Any]]:
        return []

    async def points() -> list[dict[str, Any]]:
        return [
            *({**e, "doc_type": "employee"} for e in SIRDARYO + OTHERS),
            {"title": "Sirdaryo bank xizmatlari markazi", "chunk_text": "Manzil: Guliston"},
        ]

    async def by_ip(q_lower: str) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(uc_mod, "directory_users", users)
    monkeypatch.setattr(uc, "_scroll_points", points)
    monkeypatch.setattr(uc, "_lookup_by_ip_field", by_ip)
    route = await uc._employee_route("Sirdaryo IPsi nechchi")
    assert route is not None and route[0] == "answer"
    assert [e["ip"] for e in route[1]] == ["4601", "4602", "4603"]
