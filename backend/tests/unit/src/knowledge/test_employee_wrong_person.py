"""Ism aytilgan savolga BOSHQA odamning raqami izohsiz berilmasin (2026-12-01)."""

from types import SimpleNamespace
from typing import Any

import pytest

from src.core.utils.uzbek_script import to_latin
from src.knowledge import usecases as uc_mod
from src.knowledge.answer_helpers import (
    _employee_list_question,
    _format_employee_answer,
    _localize_employee,
)
from src.knowledge.colleagues import OrgStructure, OrgUnit
from src.knowledge.lang import detect_reply_lang
from src.knowledge.prompts import EMPLOYEE_NOT_FOUND_REPLY
from src.knowledge.router import Intent, Route
from src.knowledge.schemas import ChatTurn
from src.knowledge.usecases import AnswerQuestionUseCase

BUX = "Buxgalteriya hisobi departamenti"
UNITS = {
    u.unit_id: u
    for u in [
        OrgUnit("1", None, "Bosh bank", 0, "Bosh bank"),
        OrgUnit("2", "1", BUX, 1, f"Bosh bank / {BUX}"),
        OrgUnit("3", "1", "Risk departamenti", 1, "Bosh bank / Risk departamenti"),
    ]
}


def _edo(edo_id: str, fish: str, unit: str) -> dict[str, Any]:
    return {
        "fish": fish, "department": UNITS[unit].name, "division": "",
        "position": "Mutaxassis", "ip": "", "phone": "",
        "edo_id": edo_id, "edo_unit": unit, "edo_path": UNITS[unit].path,
    }


UMRBEK = {
    "fish": "Eshchanov Umrbek Mansurovich", "department": BUX, "division": "",
    "position": "Arxivarius", "ip": "4916", "phone": "",
}
SARDOR = {**UMRBEK, "fish": "Qodirov Sardor", "department": "Risk departamenti", "ip": "2300"}
EDO_UMRBEK = _edo("1", "Eshchanov Umrbek Mansurovich", "2")
EDO_SARDOR = _edo("2", "Qodirov Sardor", "3")

Q1 = "Gulbaxor из бухгалтерии"
Q2 = "нужен ip сотрудника по имени gulbaxor из бухгалтерии"
ROUTE = Route(Intent.EMPLOYEE, Q1, person_name="Gulbaxor", department="бухгалтерия")


class FakeAI:
    def __init__(self, *data: Any) -> None:
        self.data = list(data)

    async def generate_json(self, prompt: str, **kw: Any) -> Any:
        return SimpleNamespace(data=self.data.pop(0), usage={})


def _use_case(
    monkeypatch: pytest.MonkeyPatch, *extra: dict[str, Any], ai: Any = None
) -> AnswerQuestionUseCase:
    uc = AnswerQuestionUseCase(embedder=None, store=None, ai_client=ai)  # type: ignore[arg-type]

    async def users() -> list[dict[str, Any]]:
        return [UMRBEK, SARDOR]

    async def empty(*_: Any) -> list[dict[str, Any]]:
        return []

    async def structure() -> OrgStructure:
        return OrgStructure(units=UNITS, people=[EDO_UMRBEK, EDO_SARDOR, *extra])

    monkeypatch.setattr(uc_mod, "directory_users", users)
    monkeypatch.setattr(uc_mod, "org_structure", structure)
    monkeypatch.setattr(uc, "_scroll_points", empty)
    monkeypatch.setattr(uc, "_lookup_by_ip_field", empty)
    return uc


async def _text(uc: AnswerQuestionUseCase, q: str, route: Route | None) -> str:
    r = await uc._employee_answer(q, route)
    assert r is not None
    if r[0] != "answer":
        return r[0]
    return _format_employee_answer(r[1], q, uc._emp_note)


@pytest.mark.parametrize("q", [Q1, Q2])
async def test_named_person_without_number(monkeypatch: pytest.MonkeyPatch, q: str) -> None:
    uc = _use_case(monkeypatch, _edo("3", "Karimova Gulbahor Olimovna", "2"))
    text = await _text(uc, q, ROUTE)
    assert text.startswith(f"Karimova Gulbahor Olimovna — Mutaxassis, «{BUX}».")
    assert "bazaga kiritilmagan" in text and "bir bo'limda ishlaydigan" in text
    assert "1. Eshchanov Umrbek Mansurovich, Mutaxassis, ichki raqam (IP): 4916" in text


@pytest.mark.parametrize("q", [Q1, Q2])
async def test_name_not_in_unit_and_nowhere(monkeypatch: pytest.MonkeyPatch, q: str) -> None:
    text = await _text(_use_case(monkeypatch), q, ROUTE)
    assert text.startswith(f"«{BUX}» bo'limida «Gulbaxor» ismli xodim topilmadi.")
    assert "BOSHQA xodimlar" in text


async def test_name_found_in_other_unit(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch, _edo("3", "Karimova Gulbahor Olimovna", "3"))
    text = await _text(uc, Q1, ROUTE)
    assert "topilmadi" in text and "Karimova Gulbahor" in text and "Eshchanov" not in text


async def test_several_namesakes_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(
        monkeypatch,
        _edo("3", "Karimova Gulbahor Olimovna", "2"),
        _edo("4", "Salimova Gulbahor Akbarovna", "2"),
    )
    text = await _text(uc, Q1, ROUTE)
    assert "ismli 2 ta xodim bor" in text and "Eshchanov" not in text


async def test_right_person_and_role_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch)
    r = Route(Intent.EMPLOYEE, "", person_name="Umrbek", department="buxgalteriya")
    assert "4916" in await _text(uc, "buxgalteriyadagi Umrbek raqami", r)
    assert uc._emp_note is None and not uc._emp_uncertain
    # Raqam egasi so'ralgan — ism mos kelmasa ham javob shu
    r = Route(Intent.EMPLOYEE, "", person_name="Sardor")
    assert "Eshchanov" in await _text(uc, "4916 Sardorniki emasmi", r)


async def test_single_unexplained_goes_to_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Router ismni ajratmagan — yagona natijani ham model tekshiradi."""
    uc = _use_case(monkeypatch, ai=FakeAI({"scope": "absent", "ids": []}))
    text = await _text(uc, "buxgalteriya gulbaxor ichki raqami", None)
    assert text.startswith("So'ralgan odam topilmadi.") and "BOSHQA" in text


@pytest.mark.parametrize("ok", [True, False])
async def test_checked_before_shown(monkeypatch: pytest.MonkeyPatch, ok: bool) -> None:
    verdict = {"verdict": "ok" if ok else "wrong", "problem": "x", "source": "none", "analysis": "tahlil"}
    uc = _use_case(monkeypatch, ai=FakeAI(verdict))
    uc._emp_uncertain = True
    text = await uc._checked_employee_text("savol", "javob 4916", None, "uz")
    assert text == ("javob 4916" if ok else EMPLOYEE_NOT_FOUND_REPLY)
    assert (uc.last_verdict, uc.last_verdict_note) == ("ok" if ok else "failed", "tahlil")
    # Aniq javob tekshirilmaydi (modelga murojaat yo'q)
    uc._emp_uncertain = False
    assert await uc._checked_employee_text("savol", "javob", None, "uz") == "javob"


async def test_russian_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    assert detect_reply_lang(Q1, None) == detect_reply_lang(Q2, None) == "ru"
    uc = _use_case(monkeypatch, _edo("3", "Karimova Gulbahor Olimovna", "2"))
    text = _localize_employee(await _text(uc, Q1, ROUTE), "ru")
    assert "нет в базе" in text and "того же подразделения" in text
    assert "внутренний номер (IP): 4916" in text
    assert "raqam" not in text and "ishlaydi" not in text
    # Davom savoli ruscha javobni ham xodim ro'yxati deb taniydi
    hist = [ChatTurn(role="user", content=Q1), ChatTurn(role="assistant", content=text)]
    assert "nomer (ip)" in to_latin(text).lower()
    assert _employee_list_question(hist) == Q1
    missing = _localize_employee(await _text(_use_case(monkeypatch), Q1, ROUTE), "ru")
    assert "не найден" in missing and "topilmadi" not in missing
