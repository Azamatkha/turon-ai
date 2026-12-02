"""Raqam qoidasi (IP bo'lsa faqat IP) va raqamsiz xodim o'rniga bo'limdoshlari."""

from typing import Any

import pytest

from src.knowledge import usecases as uc_mod
from src.knowledge.answer_helpers import (
    _format_employee_answer,
    _format_employee_line,
    _hide_phones,
)
from src.knowledge.colleagues import OrgStructure, OrgUnit
from src.knowledge.schemas import ChatTurn
from src.knowledge.usecases import AnswerQuestionUseCase

IT = "Axborot texnologiyalari departamenti (IT departamenti)"
SI = "Sun'iy intellekt bilan ishlash boshqarmasi"


def _rec(fish: str, dept: str, ip: str = "", phone: str = "") -> dict[str, Any]:
    return {
        "fish": fish, "department": dept, "division": "",
        "position": "Mutaxassis", "ip": ip, "phone": phone,
    }


def _unit(uid: str, parent: str | None, name: str, level: int, path: str) -> OrgUnit:
    return OrgUnit(uid, parent, name, level, path)


UNITS = {
    u.unit_id: u
    for u in [
        _unit("1", None, "Bosh bank", 0, "Bosh bank"),
        _unit("2", "1", IT, 1, f"Bosh bank / {IT}"),
        _unit("3", "2", SI, 2, f"Bosh bank / {IT} / {SI}"),
        _unit("4", "2", "IT infrastrukturasi boshqarmasi", 2,
              f"Bosh bank / {IT} / IT infrastrukturasi boshqarmasi"),
        _unit("5", "1", "Risk departamenti", 1, "Bosh bank / Risk departamenti"),
        _unit("8", None, "Buxoro BXM", 0, "Buxoro BXM"),
        _unit("9", "8", "Operatsion blok", 1, "Buxoro BXM / Operatsion blok"),
        _unit("10", "8", "Rahbariyat", 1, "Buxoro BXM / Rahbariyat"),
    ]
}


def _edo(edo_id: str, fish: str, unit: str, position: str = "Menejer") -> dict[str, Any]:
    return {
        "fish": fish, "department": UNITS[unit].name, "division": "",
        "position": position, "ip": "", "phone": "",
        "edo_id": edo_id, "edo_unit": unit, "edo_path": UNITS[unit].path,
    }


STRUCTURE = OrgStructure(
    units=UNITS,
    people=[
        _edo("1", "Xamdamov Azamat Sobirovich", "3", "Bosh menejer"),
        _edo("2", "Berdiqulov Jasur Xusan o'g'li", "3"),
        _edo("3", "Yuldashev Navruz Izzat o'g'li", "4"),
        _edo("4", "Qodirov Sardor Olimovich", "5"),
        _edo("5", "Mirzayev Chori Sadikovich", "1", "Rais"),
        _edo("6", "Tosheva Lola Karimovna", "9"),
        _edo("7", "Rahimov Botir Aliyevich", "10"),
    ],
)
JASUR = _rec("BERDIQULOV JASUR", "IT DEPARTAMENT", "2210", "90 111 11 11")
NAVRUZ = _rec("Yuldashev Navruz", IT, "", "90 222 22 22")
SARDOR = _rec("Qodirov Sardor", "Risk departamenti", "2300")
OTHER_AZAMAT = _rec("Aliyev Azamat", "Risk departamenti", "2301")
BOTIR = _rec("Rahimov Botir", "BUXORO BXM", "4101")


def _use_case(
    monkeypatch: pytest.MonkeyPatch,
    users: list[dict[str, Any]],
    structure: OrgStructure = STRUCTURE,
) -> AnswerQuestionUseCase:
    uc = AnswerQuestionUseCase(embedder=None, store=None, ai_client=None)  # type: ignore[arg-type]

    async def get_users() -> list[dict[str, Any]]:
        return users

    async def empty(*_: Any) -> list[dict[str, Any]]:
        return []

    async def get_structure() -> OrgStructure:
        return structure

    monkeypatch.setattr(uc_mod, "directory_users", get_users)
    monkeypatch.setattr(uc_mod, "org_structure", get_structure)
    monkeypatch.setattr(uc, "_scroll_points", empty)
    monkeypatch.setattr(uc, "_lookup_by_ip_field", empty)
    return uc


async def _ask(uc: AnswerQuestionUseCase, q: str) -> tuple[list[str], str]:
    route = await uc._employee_route(q)
    assert route is not None and route[0] == "answer"
    return [e["fish"] for e in route[1]], _format_employee_answer(route[1], q, uc._emp_note)


# --- IP bo'lsa telefon ko'rsatilmaydi ---
def test_phone_hidden_when_ip_exists() -> None:
    line = _format_employee_line(JASUR)
    assert "2210" in line and "90 111" not in line and "telefon" not in line
    line = _format_employee_line(NAVRUZ)
    assert "ichki raqam (IP): yo'q" in line and "telefon: 90 222 22 22" in line
    # Fayldagi "-" — raqam emas
    assert "telefon: 1" in _format_employee_line({**JASUR, "ip": "-", "phone": "1"})


def test_phone_hidden_in_model_context() -> None:
    with_ip = "Bo'lim: IT. F.I.SH: A B. Ichki raqam (IP): 2204. Telefon: 90 1."
    no_ip = "Bo'lim: IT. F.I.SH: C D. Telefon: 90 2."
    product = "Telefon: 1220"
    out = [p["chunk_text"] for p, _ in _hide_phones(
        [({"chunk_text": t}, 1.0) for t in (with_ip, no_ip, product)]
    )]
    assert out == ["Bo'lim: IT. F.I.SH: A B. Ichki raqam (IP): 2204.", no_ip, product]


# --- Raqami yo'q xodim: bo'limdoshlari ---
@pytest.mark.parametrize("registered", [True, False])
async def test_colleagues_from_own_unit(
    monkeypatch: pytest.MonkeyPatch, registered: bool
) -> None:
    """Xodim users'da bor (raqamsiz) yoki faqat EDO tuzilmasida — javob bir xil;
    raqami bor BOSHQA Azamat chiqmaydi."""
    users = [JASUR, NAVRUZ, SARDOR, OTHER_AZAMAT]
    if registered:
        users = [_rec("Xamdamov Azamat", IT), *users]
    uc = _use_case(monkeypatch, users)
    fish, text = await _ask(uc, "xamdamov azamat raqami")
    assert fish == ["BERDIQULOV JASUR"]  # o'z boshqarmasi; qo'shni boshqarma emas
    assert text.startswith("Xamdamov Azamat") and SI in text
    assert "kiritilmagan" in text and "2210" in text and "90 111" not in text
    assert "Qaysi biri" not in text


async def test_climbs_to_department_but_not_whole_bank(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uc = _use_case(monkeypatch, [NAVRUZ, SARDOR])
    fish, text = await _ask(uc, "xamdamov azamat raqami")
    assert fish == ["Yuldashev Navruz"] and IT in text

    uc = _use_case(monkeypatch, [SARDOR])
    fish, text = await _ask(uc, "xamdamov azamat raqami")
    assert fish == ["Xamdamov Azamat Sobirovich"]
    assert "boshqa xodimlarning raqami ham topilmadi" in text

    # Ildizdagi rahbar uchun butun bank ro'yxati berilmaydi
    fish, _ = await _ask(uc, "mirzayev chori raqami")
    assert fish == ["Mirzayev Chori Sadikovich"]


async def test_branch_employee_gets_whole_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch, [BOTIR, SARDOR])
    fish, text = await _ask(uc, "tosheva lola ip raqami")
    assert fish == ["Rahimov Botir"] and "Buxoro BXM" in text


async def test_person_with_contact_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch, [JASUR, NAVRUZ])
    fish, text = await _ask(uc, "yuldashev navruz raqami")
    assert fish == ["Yuldashev Navruz"] and "90 222" in text and uc._emp_note is None


async def test_namesake_is_not_mixed_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """Otasining ismi yoki filiali boshqa adashning raqami bo'limdosh sifatida
    berilmaydi."""
    for namesake in (
        _rec("Berdiqulov Jasur Anvarovich", IT, "9999"),
        _rec("Berdiqulov Jasur", "BUXORO BXM", "9999"),
    ):
        uc = _use_case(monkeypatch, [namesake])
        _, text = await _ask(uc, "xamdamov azamat raqami")
        assert "9999" not in text


async def test_same_department_without_structure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sinx qilinmagan bo'lsa — bo'lim nomi bo'yicha."""
    uc = _use_case(
        monkeypatch, [_rec("Xamdamov Azamat", IT), NAVRUZ, SARDOR], OrgStructure()
    )
    fish, _ = await _ask(uc, "xamdamov azamat raqami")
    assert fish == ["Yuldashev Navruz"]


async def test_structure_names_do_not_hijack_other_questions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uc = _use_case(monkeypatch, [JASUR, SARDOR])
    assert await uc._employee_route("lola haqida she'r") is None
    route = await uc._employee_route("tosheva raqami")
    assert route is not None and route[0] == "answer"


async def test_picking_from_colleague_list(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch, [JASUR, NAVRUZ])
    q = "xamdamov azamat raqami"
    _, text = await _ask(uc, q)
    history = [ChatTurn(role="user", content=q), ChatTurn(role="assistant", content=text)]
    picked = await uc._employee_followup("1", history)
    assert picked is not None and picked[0]["fish"] == "BERDIQULOV JASUR"
    assert uc._emp_note is None


async def test_at_most_three_colleagues_ip_first(monkeypatch: pytest.MonkeyPatch) -> None:
    names = ["Aliyev Anvar", "Boboyev Bekzod", "Choriyev Dilshod", "Ergashev Elyor"]
    people = [*STRUCTURE.people, *(_edo(f"x{i}", n, "3") for i, n in enumerate(names))]
    users = [
        _rec(names[0], IT, "", "90 000 00 00"),
        *(_rec(n, IT, str(2300 + i)) for i, n in enumerate(names[1:])),
    ]
    uc = _use_case(monkeypatch, users, OrgStructure(units=UNITS, people=people))
    fish, text = await _ask(uc, "xamdamov azamat raqami")
    assert fish == names[1:]  # uchtasi, hammasi IP bilan
    assert "ta)" not in text and "90 000" not in text


@pytest.mark.parametrize("q", ["IT dagi Azamat ip raqami", "IT departamenti Azamatning raqami"])
@pytest.mark.parametrize("registered", [True, False])
async def test_unit_and_first_name_of_silent_person(
    monkeypatch: pytest.MonkeyPatch, q: str, registered: bool
) -> None:
    """Boshqa bo'limdagi raqami bor Azamat emas — IT dagi raqamsiz Azamat."""
    users = [JASUR, NAVRUZ, SARDOR, OTHER_AZAMAT]
    if registered:
        users.append(_rec("Xamdamov Azamat", IT))
    uc = _use_case(monkeypatch, users)
    fish, text = await _ask(uc, q)
    assert fish == ["BERDIQULOV JASUR"] and text.startswith("Xamdamov Azamat")


async def test_name_variant_and_nearest_unit_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """users: "Behruzbek Baxromjon", EDO: "Behruz Bahromjon" — bir odam. Raqam
    avval O'Z bo'limidan, butun departamentdan emas (2026-12-02)."""
    units = {
        **UNITS,
        "6": _unit("6", "3", "Dasturlash bo'limi", 3, f"Bosh bank / {IT} / {SI} / Dasturlash bo'limi"),
    }
    def dev(edo_id: str, fish: str, position: str) -> dict[str, Any]:
        return {**_edo(edo_id, fish, "3", position), "department": units["6"].name,
                "edo_unit": "6", "edo_path": units["6"].path}

    people = [
        *STRUCTURE.people,
        dev("b", "Abdullayev Behruz Bahromjon o'g'li", "Junior dasturchi"),
        dev("s", "Xamdamboyev Shaxzodbek", "Yetakchi mutaxassis"),
    ]
    users = [
        JASUR, NAVRUZ, SARDOR,
        _rec("Abdullayev Behruzbek Baxromjon o'g'li", IT),
        _rec("Xamdamboyev Shaxzodbek", IT, "2205"),
    ]
    uc = _use_case(monkeypatch, users, OrgStructure(units=units, people=people))
    fish, text = await _ask(uc, "Abdullayev Behruz")
    assert fish == ["Xamdamboyev Shaxzodbek"]
    assert text.startswith(
        "Abdullayev Behruzbek Baxromjon o'g'li — Junior dasturchi, «Dasturlash bo'limi», "
        f"«{IT}»."
    )
    assert "1. Xamdamboyev Shaxzodbek, Yetakchi mutaxassis, ichki raqam (IP): 2205" in text
    # O'z bo'limida raqamli hech kim yo'q — yuqori bo'lim, bu ochiq aytiladi
    users[-1] = _rec("Xamdamboyev Shaxzodbek", IT)
    uc = _use_case(monkeypatch, users, OrgStructure(units=units, people=people))
    fish, text = await _ask(uc, "Abdullayev Behruz")
    assert fish == ["BERDIQULOV JASUR"]
    assert f"Uning bo'limida raqami bor xodim yo'q. Yuqori bo'lim («{SI}»)" in text
    # EDO'dagi "Behruz" alohida (raqamsiz ikkinchi odam) bo'lib chiqmaydi
    assert len(await uc._edo_only(uc._emp_people)) == len(people) - 5


def test_name_variants() -> None:
    from src.knowledge.colleagues import name_variant

    assert name_variant("behruz", "behruzbek") and name_variant("bahromjon", "baxromjon".replace("x", "h"))
    assert not name_variant("ali", "alisher") and not name_variant("sardor", "sarvar")
