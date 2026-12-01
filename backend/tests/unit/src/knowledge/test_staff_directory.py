"""Tarkibiy tuzilma xodimlariga IP raqam bog'lash (ichki raqamlar oynasi)."""

from typing import Any

import pytest

from src.core.errors.exceptions import InstanceProcessingException
from src.knowledge.colleagues import OrgStructure, OrgUnit
from src.knowledge.staff_directory import Place, StaffDirectory, find_places, link_staff
from src.user.usecases import staff_directory as uc_mod
from src.user.usecases.staff_directory import StaffDirectoryUseCase

IT = "Axborot texnologiyalari departamenti"
UNITS = {
    u.unit_id: u
    for u in [
        OrgUnit("1", None, "Bosh bank", 0, "Bosh bank"),
        OrgUnit("2", "1", IT, 1, f"Bosh bank / {IT}"),
        OrgUnit("3", "2", "Dasturlash boshqarmasi", 2, f"Bosh bank / {IT} / Dasturlash boshqarmasi"),
        OrgUnit("4", "1", "Risk departamenti", 1, "Bosh bank / Risk departamenti"),
        OrgUnit("8", None, "Buxoro BXM", 0, "Buxoro BXM"),
        OrgUnit("9", "1", "Bo'sh departament", 1, "Bosh bank / Bo'sh departament"),
    ]
}


def _edo(edo_id: str, fish: str, unit: str) -> dict[str, Any]:
    return {
        "fish": fish, "department": UNITS[unit].name, "division": "",
        "position": "Menejer", "ip": "", "phone": "",
        "edo_id": edo_id, "edo_unit": unit, "edo_path": UNITS[unit].path,
    }


def _rec(fish: str, dept: str = "", ip: str = "", phone: str = "") -> dict[str, Any]:
    return {
        "fish": fish, "department": dept, "division": "", "position": "Mutaxassis",
        "ip": ip, "phone": phone,
    }


def _link(people: list[dict[str, Any]], *edo: dict[str, Any]) -> StaffDirectory:
    return link_staff(people, OrgStructure(units=UNITS, people=list(edo)))


def _ips(d: StaffDirectory) -> dict[str, str]:
    return {e.entry_id: e.ip for e in d.entries}


@pytest.mark.parametrize(
    "fish",
    [
        "BERDIQULOV JASUR",
        "Berdiqulov Jasur Xusan o‘g‘li",
        "Бердиқулов Жасур Хусан ўғли",
        "Jasur Berdiqulov",
    ],
)
def test_number_linked_by_name(fish: str) -> None:
    d = _link([_rec(fish, IT, "2210", "90 111 11 11")], _edo("5", "Berdiqulov Jasur Xusan o'g'li", "3"))
    assert _ips(d) == {"edo-5": "2210"}


@pytest.mark.parametrize("apos", ["'", "‘", "’", "ʻ", "ʼ", "`"])
def test_apostrophe_kinds(apos: str) -> None:
    d = _link([_rec(f"G{apos}aniyev Sobir", IT, "2211")], _edo("5", "G'aniyev Sobir Olimovich", "3"))
    assert _ips(d) == {"edo-5": "2211"}


def test_spelling_difference_needs_patronym_and_place() -> None:
    edo = _edo("5", "Ubaydullayeva Maftuna Karimovna", "3")
    ok = _rec("Ubaydulloyeva Maftuna Karimovna", IT, "2212")
    assert _ips(_link([ok], edo))["edo-5"] == "2212"
    for bad in (
        _rec("Ubaydulloyeva Maftuna", IT, "2212"),
        _rec("Ubaydulloyeva Maftuna Karimovna", "Risk departamenti", "2212"),
        _rec("Valiyev Maftuna Karimovna", IT, "2212"),
    ):
        assert _ips(_link([bad], edo))["edo-5"] == ""


def test_namesakes_never_share_number() -> None:
    a, b = _edo("5", "Aliyev Anvar Olimovich", "3"), _edo("6", "Aliyev Anvar Karimovich", "4")
    # Otasining ismi aniq
    d = _link([_rec("Aliyev Anvar Karimovich", "", "2300")], a, b)
    assert _ips(d) == {"edo-5": "", "edo-6": "2300"}
    # Bo'limi aniq
    d = _link([_rec("Aliyev Anvar", "Risk departamenti", "2300")], a, b)
    assert _ips(d) == {"edo-5": "", "edo-6": "2300"}
    # Noaniq — hech kimga bog'lanmaydi, yozuv qidiruvda qoladi
    d = _link([_rec("Aliyev Anvar", "", "2300")], a, b)
    assert _ips(d) == {"edo-5": "", "edo-6": "", "rec-0": "2300"}


def test_two_records_for_one_person_are_not_guessed() -> None:
    edo = _edo("5", "Aliyev Anvar Olimovich", "3")
    d = _link([_rec("Aliyev Anvar", "", "1"), _rec("Aliyev Anvar", "", "2")], edo)
    assert _ips(d)["edo-5"] == ""
    d = _link([_rec("Aliyev Anvar", IT, "1"), _rec("Aliyev Anvar", "", "2")], edo)
    assert _ips(d)["edo-5"] == "1"


def test_head_office_number_not_given_to_branch_namesake() -> None:
    d = _link([_rec("Aliyev Anvar", "Risk departamenti", "2300")], _edo("5", "Aliyev Anvar Olimovich", "8"))
    assert _ips(d) == {"edo-5": "", "rec-0": "2300"}


def test_person_in_two_units_has_number_in_both_but_found_once() -> None:
    d = _link(
        [_rec("Aliyev Anvar", IT, "2300")],
        _edo("5", "Aliyev Anvar Olimovich", "2"),
        _edo("5", "Aliyev Anvar Olimovich", "3"),
    )
    assert [e.ip for e in d.members("2")] == [e.ip for e in d.members("3")] == ["2300"]
    assert [e.unit_id for e in d.search("aliyev", None, 10)] == ["3"]


def test_unlinked_person_placed_by_unit_name_or_search_only() -> None:
    d = _link(
        [_rec("Yangi Odam", IT, "2400"), _rec("Boshqa Odam", "Nomalum bolim", "2401")],
        _edo("5", "Aliyev Anvar", "3"),
    )
    assert [e.full_name for e in d.members("2")] == ["Yangi Odam"]
    assert [e.ip for e in d.search("odam", None, 10)] == ["2401", "2400"]


def test_empty_units_hidden_parents_kept() -> None:
    d = _link([], _edo("5", "Aliyev Anvar", "3"))
    assert [u.unit_id for u in d.units()] == ["1", "2", "3"]


def test_search_scope_ip_position_and_script() -> None:
    d = _link(
        [_rec("Berdiqulov Jasur", IT, "2210"), _rec("Qodirov Sardor", "Risk departamenti", "2300")],
        _edo("5", "Berdiqulov Jasur", "3"),
        _edo("6", "Qodirov Sardor", "4"),
        _edo("7", "Salimov Olim", "3"),
    )
    names = lambda q, unit=None: [e.full_name for e in d.search(q, unit, 10)]  # noqa: E731
    assert names("221") == ["Berdiqulov Jasur"]
    assert names("Бердиқулов") == ["Berdiqulov Jasur"]
    assert names("jasur berd") == ["Berdiqulov Jasur"]
    # Quyi bo'limdagilar ham, raqami borlar oldinda
    assert names("menejer", "2") == ["Berdiqulov Jasur", "Salimov Olim"]
    assert names("sardor", "2") == []
    assert names("!!") == []


async def test_use_case(monkeypatch: pytest.MonkeyPatch) -> None:
    d = _link([_rec("Aliyev Anvar", IT, "2300", "90 111 11 11")], _edo("5", "Aliyev Anvar", "3"))

    async def load() -> StaffDirectory:
        return d

    monkeypatch.setattr(uc_mod, "load_staff", load)
    uc = StaffDirectoryUseCase()
    assert [u.id for u in await uc.units()] == ["1", "2", "3"]
    [e] = await uc.staff("3", "a")  # bir harf — qidiruv emas, bo'lim ro'yxati
    assert e.ip_number == "2300" and "90" not in e.model_dump_json()
    with pytest.raises(InstanceProcessingException):
        await uc.staff(None, "a")


def _places(people: list[dict[str, Any]], *edo: dict[str, Any]) -> list[Place | None]:
    return find_places(people, OrgStructure(units=UNITS, people=list(edo)))


def test_place_department_unit_and_position() -> None:
    edo = [
        _edo("5", "Aliyev Anvar Olimovich", "3"),
        _edo("6", "Qodirov Sardor", "4"),
        _edo("7", "Rahimov Botir", "8"),
        _edo("8", "Mirzayev Chori", "1"),
    ]
    people = [
        _rec("Aliyev Anvar", "Boshqa"), _rec("Qodirov Sardor"), _rec("Raximov Botir"),
        _rec("Mirzayev Chori"), _rec("Begona Odam"), _rec(""),
    ]
    assert _places(people, *edo) == [
        Place(IT, "Dasturlash boshqarmasi", "Menejer"),
        Place("Risk departamenti", "", "Menejer"),
        Place("Buxoro BXM", "", "Menejer"),
        Place("Bosh bank", "", "Menejer"),
        None,
        None,
    ]


def test_place_in_branch_unit_is_branch() -> None:
    units = {**UNITS, "10": OrgUnit("10", "8", "Kassa", 1, "Buxoro BXM / Kassa")}
    edo = {**_edo("5", "Tosheva Lola", "8"), "edo_unit": "10", "edo_path": "Buxoro BXM / Kassa"}
    [p] = find_places([_rec("Tosheva Lola")], OrgStructure(units=units, people=[edo]))
    assert p == Place("Buxoro BXM", "Kassa", "Menejer")


def test_place_ambiguous_accounts() -> None:
    edo = _edo("5", "Aliyev Anvar Olimovich", "3")
    # Ikki akkaunt: bo'limi mosi oladi, noma'lumi — yo'q
    a, b = _places([_rec("Aliyev Anvar", IT), _rec("Aliyev Anvar")], edo)
    assert a is not None and b is None
    # Otasining ismi boshqa odam
    assert _places([_rec("Aliyev Anvar Karimovich", IT)], edo) == [None]
