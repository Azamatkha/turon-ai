"""Bo'lim users jadvalida bitta xodim bilan, qolganlari yuklangan faylda.

"Anderrayting departamenti hodimlarini keltirib ber" (2026-11-26): users'dagi
bitta xodim qaytgan — fayldagilari boshqacha yozilgani (kirill, bo'linma,
boshqa nom) uchun qo'shilmagan."""

from typing import Any

import pytest

from src.knowledge import usecases as uc_mod
from src.knowledge.answer_helpers import _format_employee_answer, _match_employees_ex
from src.knowledge.usecases import AnswerQuestionUseCase

Q = "anderrayting departamenti hodimlarini keltirib ber"


def _user(fish: str, dept: str, ip: str) -> dict[str, Any]:
    return {"fish": fish, "department": dept, "division": "", "position": "Mutaxassis", "ip": ip, "phone": ""}


def _file(fish: str, dept: str, ip: str, division: str = "") -> dict[str, Any]:
    return {**_user(fish, dept, ip), "division": division, "doc_type": "employee", "title": "Xodimlar"}


MIRKOMIL = _user("Jo'rayev Mirkomil", "Anderrayting departamenti", "2702")
AUDIT = _file("Karimov Anvar", "ICHKI AUDIT DEPARTAMENTI", "2101")


def _use_case(
    monkeypatch: pytest.MonkeyPatch, users: list[dict[str, Any]], file_emps: list[dict[str, Any]]
) -> AnswerQuestionUseCase:
    uc = AnswerQuestionUseCase(embedder=None, store=None, ai_client=None)  # type: ignore[arg-type]

    async def get_users() -> list[dict[str, Any]]:
        return users

    async def points() -> list[dict[str, Any]]:
        return file_emps

    async def by_ip(q_lower: str) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(uc_mod, "directory_users", get_users)
    monkeypatch.setattr(uc, "_scroll_points", points)
    monkeypatch.setattr(uc, "_lookup_by_ip_field", by_ip)
    return uc


@pytest.mark.parametrize(
    "dept,division",
    [
        ("ANDERRAYTING DEPARTAMENTI", ""),
        ("ANDERAYTING DEPARTAMENTI", ""),
        ("Anderrayterlar", ""),
        ("АНДЕРРАЙТИНГ ДЕПАРТАМЕНТИ", ""),
        ("KREDIT ANDERRAYTINGI DEPARTAMENTI", ""),
        ("KREDIT DEPARTAMENTI", "Anderrayting boshqarmasi"),
    ],
)
@pytest.mark.asyncio
async def test_file_employees_join_the_single_user(
    monkeypatch: pytest.MonkeyPatch, dept: str, division: str
) -> None:
    f1 = _file("Aliyev Bobur", dept, "2701", division)
    f2 = _file("Toshev Olim", dept, "2703", division)
    uc = _use_case(monkeypatch, [MIRKOMIL], [f1, f2, AUDIT])
    route = await uc._employee_route(Q)
    assert route is not None and route[0] == "answer"
    assert [e["ip"] for e in route[1]] == ["2701", "2702", "2703"]
    text = _format_employee_answer(route[1], Q, uc._emp_note)
    assert "2101" not in text and "Qaysi biri kerak" not in text


@pytest.mark.asyncio
async def test_not_mixed_when_file_has_the_department(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fayl bo'limni o'z nomi bilan biladi — nomi o'xshash boshqa bo'lim
    ("Kredit risk") aralashtirilmaydi, faqat eslatiladi."""
    own = _file("Aliyev Bobur", "RISK DEPARTAMENTI", "2301")
    other = _file("Toshev Olim", "Kredit risk departamenti", "2401")
    uc = _use_case(monkeypatch, [_user("Jo'rayev Aziz", "Risk departamenti", "2302")], [own, other])
    route = await uc._employee_route("risk departamenti xodimlari")
    assert route is not None
    assert [e["ip"] for e in route[1]] == ["2301", "2302"]
    assert uc._emp_note is not None and "Kredit risk" in uc._emp_note


def test_division_employees_are_found() -> None:
    emps = [
        _file("Arifov Anvar", "CHAKANA BIZNES DEPARTAMENTI", "1509", "Masofaviy kanallarni rivojlantirish bo'limi"),
        _file("Talipov Alisher", "CHAKANA BIZNES DEPARTAMENTI", "1500"),
        _file("Toshev Olim", "Mahsulotlarni rivojlantirish departamenti", "1700"),
    ]
    found, _ = _match_employees_ex(emps, "masofaviy kanallarni rivojlantirish bo'limi xodimlari")
    assert [e["ip"] for e in found] == ["1509"]


def test_department_beats_same_named_divisions() -> None:
    emps = [
        _file("Aliyev Bobur", "KREDIT DEPARTAMENTI", "3001"),
        _file("Toshev Olim", "Buxoro BXM", "4001", "Kredit bo'limi"),
    ]
    found, note = _match_employees_ex(emps, "kredit departamenti xodimlari")
    assert [e["ip"] for e in found] == ["3001"] and note is None
