""""Anderrayting departamenti hodimlari" -> 1 kishi -> "Hammasini" (2026-11-26).

Ilgari ikkinchi savol xodim ro'yxatining davomi deb tanilmagan: vektor
qidiruvga ketib, model "Anderrayting xodimlari mavjud emas" degan — o'zidan
oldingi javobni inkor etib."""

from typing import Any

import pytest

from src.knowledge import usecases as uc_mod
from src.knowledge.answer_helpers import (
    _asks_all,
    _employee_list_question,
    _format_employee_answer,
    _match_employees_ex,
)
from src.knowledge.schemas import ChatTurn
from src.knowledge.usecases import AnswerQuestionUseCase


def _emp(fish: str, dept: str, ip: str = "", pos: str = "Mutaxassis") -> dict[str, Any]:
    return {"fish": fish, "department": dept, "division": "", "position": pos, "ip": ip, "phone": ""}


MIRKOMIL = _emp("Jo'rayev Mirkomil", "Anderrayting departamenti", "2702")
TYPO = _emp("Aliyev Bobur", "ANDERAYTING DEPARTAMENTI", "2703")
KREDIT = _emp("Toshev Olim", "Kredit anderraytingi departamenti", "2710")
NO_PHONE = _emp("Qodirov Sardor", "Anderrayting departamenti")
AUDIT = _emp("Karimov Anvar", "Ichki audit departamenti", "2101")
Q = "anderrayting departamenti hodimlarini keltirib ber"


@pytest.mark.parametrize(
    "q",
    ["Hammasini", "hammasini ber", "barcha xodimlarini keltirib ber", "to'liq ro'yxatini ber",
     "qolganlarini ham", "ҳаммасини", "все"],
)
def test_asks_all(q: str) -> None:
    assert _asks_all(q)


@pytest.mark.parametrize(
    "q", ["hamma kreditlar", "barcha filiallar manzili", "rahbari kerak", "7", "kredit turlari", ""]
)
def test_not_asks_all(q: str) -> None:
    assert not _asks_all(q)


def test_department_spelled_differently_is_one_list() -> None:
    found, note = _match_employees_ex([MIRKOMIL, TYPO, AUDIT], Q)
    assert found == [MIRKOMIL, TYPO]
    assert note == "Anderrayting departamenti xodimlari (2 ta):"
    assert "Qaysi biri kerak" not in _format_employee_answer(found, Q, note)


def test_similar_department_is_mentioned_not_mixed() -> None:
    found, note = _match_employees_ex([MIRKOMIL, KREDIT, AUDIT], Q)
    assert found == [MIRKOMIL]
    assert note is not None
    assert "Kredit anderraytingi departamenti" in note and "hammasini" in note
    assert "audit" not in note.lower()


def _history(*turns: str) -> list[ChatTurn]:
    return [
        ChatTurn(role="user" if i % 2 == 0 else "assistant", content=t)
        for i, t in enumerate(turns)
    ]


def test_list_question_skips_all_request() -> None:
    ans = _format_employee_answer([MIRKOMIL])
    assert _employee_list_question(_history(Q, ans, "Hammasini", ans)) == Q


def _use_case(monkeypatch: pytest.MonkeyPatch, people: list[dict[str, Any]]) -> AnswerQuestionUseCase:
    uc = AnswerQuestionUseCase(embedder=None, store=None, ai_client=None)  # type: ignore[arg-type]

    async def users() -> list[dict[str, Any]]:
        return people

    async def points() -> list[dict[str, Any]]:
        return []

    async def by_ip(q_lower: str) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(uc_mod, "directory_users", users)
    monkeypatch.setattr(uc, "_scroll_points", points)
    monkeypatch.setattr(uc, "_lookup_by_ip_field", by_ip)
    return uc


async def _all(uc: AnswerQuestionUseCase, *extra: str) -> str:
    history = _history(Q, _format_employee_answer([MIRKOMIL]), *extra)
    picked = await uc._employee_followup("Hammasini", history)
    assert picked
    return _format_employee_answer(picked, "Hammasini", uc._emp_note)


@pytest.mark.asyncio
async def test_all_includes_similar_departments(monkeypatch: pytest.MonkeyPatch) -> None:
    text = await _all(_use_case(monkeypatch, [MIRKOMIL, KREDIT, AUDIT]))
    assert "2702" in text and "2710" in text and "2101" not in text
    assert "Qaysi biri kerak" not in text


@pytest.mark.asyncio
async def test_all_when_nobody_else(monkeypatch: pytest.MonkeyPatch) -> None:
    """Boshqa xodim yo'q — oldingi javob inkor etilmaydi, ochiq aytiladi."""
    text = await _all(_use_case(monkeypatch, [MIRKOMIL, NO_PHONE, AUDIT]))
    assert "2702" in text and "Qodirov" not in text
    assert "1 ta" in text and "raqami kiritilmagan yana 1 ta" in text.lower()


@pytest.mark.asyncio
async def test_refine_still_has_no_note(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch, [MIRKOMIL, TYPO, KREDIT])
    history = _history(Q, _format_employee_answer([MIRKOMIL, TYPO]))
    assert await uc._employee_followup("Bobur", history) == [TYPO]
    assert uc._emp_note is None


@pytest.mark.asyncio
async def test_all_without_employee_list_is_not_followup(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch, [MIRKOMIL])
    assert await uc._employee_followup("Hammasini", _history("kredit turlari", "1. Avtokredit")) is None
