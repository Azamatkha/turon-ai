"""Xodim savolini tushunish: qo'shib yozilgan ism, bo'lim raqamlari, model tanlovi."""

from types import SimpleNamespace
from typing import Any

import pytest

from src.knowledge import usecases as uc_mod
from src.knowledge.answer_helpers import (
    _format_employee_answer,
    _has_employee_intent,
    _name_query_tokens,
)
from src.knowledge.router import Intent, Route
from src.knowledge.schemas import ChatTurn
from src.knowledge.usecases import AnswerQuestionUseCase
from src.knowledge.verifier import REVIEW_ADDENDUM, verify_answer

IT = "Axborot texnologiyalari departamenti (IT departamenti)"
MON = "Monitoring va nazorat qilish departamenti (Middle Office)"


def _rec(fish: str, dept: str, position: str, ip: str) -> dict[str, Any]:
    return {
        "fish": fish, "department": dept, "division": "",
        "position": position, "ip": ip, "phone": "",
    }


DIRECTOR = _rec("Ibragimov Zakir Yakubovich", IT, "Departament direktori", "2200")
MUZAFFAR = _rec("Dadayev Muzaffar Amanmurodovich", IT, "Boshqarma boshlig'i", "2202")
AZAMAT = _rec("Xamdamov Azamat Shuxrat o'g'li", IT, "Dasturchi", "2207")
MON1 = _rec("Abdullayev Olim Karimovich", MON, "Mutaxassis", "3101")
MON2 = _rec("Nazarov Temur Salimovich", MON, "Mutaxassis", "3102")
ALL = [DIRECTOR, MUZAFFAR, AZAMAT, MON1, MON2]


class FakeAI:
    def __init__(self, data: Any = None) -> None:
        self.data = data
        self.prompts: list[str] = []
        self.systems: list[str] = []

    async def generate_json(self, prompt: str, **kw: Any) -> Any:
        self.prompts.append(prompt)
        self.systems.append(kw["system_prompt"])
        if isinstance(self.data, Exception):
            raise self.data
        return SimpleNamespace(data=self.data, usage={})


def _use_case(monkeypatch: pytest.MonkeyPatch, ai: FakeAI) -> AnswerQuestionUseCase:
    uc = AnswerQuestionUseCase(embedder=None, store=None, ai_client=ai)  # type: ignore[arg-type]

    async def users() -> list[dict[str, Any]]:
        return ALL

    async def empty(*_: Any) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(uc_mod, "directory_users", users)
    monkeypatch.setattr(uc, "_scroll_points", empty)
    monkeypatch.setattr(uc, "_lookup_by_ip_field", empty)
    return uc


async def _ask(
    uc: AnswerQuestionUseCase, q: str, decision: Route | None = None
) -> list[str]:
    route = await uc._employee_answer(q, decision)
    assert route is not None and route[0] == "answer", route
    return [e["fish"].split()[0] for e in route[1]]


def test_glued_honorific() -> None:
    assert _name_query_tokens("muzaffarakani ip raqami") == ["muzaffar"]
    assert _name_query_tokens("nodiraopaning raqami") == ["nodira"]


@pytest.mark.parametrize("q", ["IT dagi Muzaffarakani  ip raqami necha", "Muzaffar akaning raqami"])
async def test_glued_name_gives_one_person(monkeypatch: pytest.MonkeyPatch, q: str) -> None:
    ai = FakeAI()
    assert await _ask(_use_case(monkeypatch, ai), q) == ["Dadayev"]
    assert ai.prompts == []  # kod o'zi topdi, model kerak emas


@pytest.mark.parametrize(
    "q",
    [
        "monitoring departamenti raqamlari",
        "monitoring departamenti ip raqamlari",
        "monitoring departamenti telefonlari",
        "мониторинг департаменти рақамлари",
    ],
)
async def test_unit_numbers_same_with_or_without_ip_word(
    monkeypatch: pytest.MonkeyPatch, q: str
) -> None:
    ai = FakeAI()
    assert await _ask(_use_case(monkeypatch, ai), q) == ["Abdullayev", "Nazarov"]
    assert ai.prompts == []


@pytest.mark.parametrize(
    "q",
    ["monitoring departamenti buyruq raqami", "bo'lim hisob raqami", "karta raqami qanday"],
)
def test_other_numbers_are_not_contacts(q: str) -> None:
    assert not _has_employee_intent(q)


async def test_router_entities_rescue(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kod tanimadi — router (model) ajratgan bo'lim bilan qayta qidiriladi."""
    uc = _use_case(monkeypatch, FakeAI())
    q = "kreditni kuzatadiganlarga qanday telefon qilaman"
    assert await uc._employee_answer(q, None) is None
    route = Route(Intent.EMPLOYEE, q, department="Monitoring departamenti")
    assert await _ask(uc, q, route) == ["Abdullayev", "Nazarov"]
    # Boshqa niyat bo'lsa — xodim ro'yxati ochilmaydi
    assert await uc._employee_answer(q, Route(Intent.PRODUCT, q, department="Monitoring")) is None


async def test_model_picks_role_from_list(monkeypatch: pytest.MonkeyPatch) -> None:
    ai = FakeAI({"scope": "people", "ids": [1]})
    uc = _use_case(monkeypatch, ai)
    q = "IT departamenti direktori ip raqami"
    assert await _ask(uc, q) == ["Ibragimov"] and uc._emp_note is None
    # Modelga raqamlar berilmaydi
    assert "2200" not in ai.prompts[0] and "Ibragimov" in ai.prompts[0]


async def test_whole_unit_does_not_call_model(monkeypatch: pytest.MonkeyPatch) -> None:
    ai = FakeAI({"scope": "people", "ids": [1]})
    uc = _use_case(monkeypatch, ai)
    assert len(await _ask(uc, "IT departamenti ip raqamlari")) == 3
    assert ai.prompts == []


@pytest.mark.parametrize(
    "data", [{"scope": "people", "ids": [99]}, {"x": 1}, None, TimeoutError("t")]
)
async def test_bad_pick_keeps_list(monkeypatch: pytest.MonkeyPatch, data: Any) -> None:
    uc = _use_case(monkeypatch, FakeAI(data))
    assert len(await _ask(uc, "IT departamenti falonchi ip raqami")) == 3


async def test_absent_person_is_said_openly(monkeypatch: pytest.MonkeyPatch) -> None:
    uc = _use_case(monkeypatch, FakeAI({"scope": "absent", "ids": []}))
    assert len(await _ask(uc, "IT departamenti falonchi ip raqami")) == 3
    assert "So'ralgan odam topilmadi" in (uc._emp_note or "")
    # Butun bo'lim emas, ko'pi bilan 3 ta raqam
    ALL.append(_rec("Olimov Qodir", IT, "Mutaxassis", "2211"))
    try:
        assert len(await _ask(uc, "IT departamenti falonchi ip raqami")) == 3
    finally:
        ALL.pop()


async def test_number_refers_to_shown_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """Toraytirilgan ro'yxatdan "2" — ko'rsatilgan 2-odam, to'liq ro'yxatniki emas."""
    uc = _use_case(monkeypatch, FakeAI({"scope": "people", "ids": [1, 3]}))
    q = "IT departamenti mas'ullari ip raqami"
    route = await uc._employee_answer(q, None)
    assert route is not None
    text = _format_employee_answer(route[1], q, uc._emp_note)
    history = [ChatTurn(role="user", content=q), ChatTurn(role="assistant", content=text)]
    picked = await uc._employee_followup("2", history)
    assert picked is not None and [e["fish"] for e in picked] == [AZAMAT["fish"]]


async def test_review_uses_stricter_rules() -> None:
    ai = FakeAI({"verdict": "wrong", "problem": "p", "source": "none", "analysis": "a"})
    await verify_answer(ai, "q", "a", review=True)  # type: ignore[arg-type]
    await verify_answer(ai, "q", "a")  # type: ignore[arg-type]
    assert [REVIEW_ADDENDUM in s for s in ai.systems] == [True, False]
