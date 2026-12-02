"""Tarkibiy tuzilma xodimlariga IP raqamlarini BOG'LASH.

EDO tuzilmasida raqamlar yo'q, users jadvali va yuklangan faylda esa to'liq tuzilma
yo'q. Bu yerda ikkalasi ism-familiya bo'yicha bog'lanadi. Raqam hech qayerga
ko'chirib yozilmaydi: bog'lanish har safar hisoblanadi, shuning uchun xodim raqamini
o'zgartirsa eskisi tuzilmada qolib ketmaydi.

Noaniq holatda (adashlar) raqam BERILMAYDI — begona odamning raqami bo'sh raqamdan
yomonroq. Sof kod: bazaga murojaat qilmaydi (yuklash — load_staff).
"""

import asyncio
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import time
from typing import Any

from loggers import get_logger
from src.core.utils.uzbek_script import to_latin
from src.core.vectorstore.dependencies import get_vector_store
from src.knowledge.answer_helpers import (
    _BRANCH_DEPT_RE,
    _branch_words,
    _dept_key,
    _display_name,
    _drop_apos,
    _has_contact,
    _has_value,
    _ip_numbers,
    _kb_employees,
    _merge_employee_sources,
    _name_norm,
    _own_name_tokens,
    _place_words,
    _same_place,
    _words,
)
from src.knowledge.colleagues import (
    OrgStructure,
    OrgUnit,
    Record,
    _edo_index,
    _edo_records,
    _patronym,
    name_variant,
)
from src.knowledge.directory import directory_users, org_structure

logger = get_logger(__name__)

# Imlo farqi ("Ubaydulloyeva" / "Ubaydullayeva") uchun eng past o'xshashlik
SPELLING_RATIO = 0.85


@dataclass(slots=True)
class StaffEntry:
    entry_id: str
    full_name: str
    position: str
    department: str
    # Tuzilmadagi bo'lim; tuzilmada yo'q xodimda None (faqat qidiruvda chiqadi)
    unit_id: str | None
    ip: str


@dataclass(slots=True)
class StaffDirectory:
    structure: OrgStructure = field(default_factory=OrgStructure)
    entries: list[StaffEntry] = field(default_factory=list)

    def units(self) -> list[OrgUnit]:
        """Ichida (yoki quyi bo'limlarida) xodimi bor bo'limlar, EDO tartibida."""
        keep: set[str] = set()
        for e in self.entries:
            unit = self.structure.units.get(e.unit_id or "")
            while unit is not None and unit.unit_id not in keep:
                keep.add(unit.unit_id)
                unit = self.structure.units.get(unit.parent_id or "")
        return [u for u in self.structure.units.values() if u.unit_id in keep]

    def members(self, unit_id: str) -> list[StaffEntry]:
        """Aynan shu bo'limda ishlaydiganlar (quyi bo'limlarsiz)."""
        return [e for e in self.entries if e.unit_id == unit_id]

    def search(self, q: str, unit_id: str | None, limit: int) -> list[StaffEntry]:
        """Ism, lavozim yoki IP bo'yicha; bo'lim berilsa — quyi bo'limlari bilan."""
        words = _search_words(q)
        if not words:
            return []
        scope = self.structure.subtree(unit_id) if unit_id else None
        found: dict[str, StaffEntry] = {}
        for e in self.entries:
            if scope is not None and e.unit_id not in scope:
                continue
            own = [*_search_words(f"{e.full_name} {e.position}"), *_ip_numbers({"ip": e.ip})]
            if not all(any(w.startswith(x) for w in own) for x in words):
                continue
            # Odam bir necha bo'limda bo'lsa — bir marta, eng quyi bo'limi bilan
            cur = found.get(e.entry_id)
            if cur is None or self._level(e) > self._level(cur):
                found[e.entry_id] = e
        # Raqami borlar oldinda
        return sorted(found.values(), key=lambda e: (not e.ip, e.full_name))[:limit]

    def _level(self, e: StaffEntry) -> int:
        unit = self.structure.units.get(e.unit_id or "")
        return unit.level if unit else -1


def _search_words(text: str) -> list[str]:
    return [_name_norm(w) for w in _words(_drop_apos(to_latin(text)))]


def _confirmed(rec: Record, edo: Record) -> bool:
    """Ism-familiyadan tashqari belgi ham zid emasmi: bosh bankdagi odamning raqami
    filialdagi adashiga (otasining ismi noma'lum bo'lsa) berilmaydi."""
    if _patronym(to_latin(str(rec.get("fish", "")))) and _patronym(str(edo["fish"])):
        return True
    place = str(rec.get("department") or "")
    return not (
        _place_words(to_latin(place))
        and _BRANCH_DEPT_RE.search(str(edo["edo_path"]))
        and not _BRANCH_DEPT_RE.search(place)
    )


def _spelling_index(structure: OrgStructure) -> dict[str, list[Record]]:
    out: dict[str, list[Record]] = {}
    for p in structure.people:
        for t in {_name_norm(t) for t in _own_name_tokens(str(p["fish"]))[:2]}:
            out.setdefault(t, []).append(p)
    return out


def _spelling_records(rec: Record, by_token: dict[str, list[Record]]) -> list[Record]:
    """Ism yoki familiyasi boshqacha yozilgan odam. Qoida qat'iy: ikkinchi so'z
    AYNAN bir xil, otasining ismi ham, joyi ham mos bo'lishi shart."""
    fish = to_latin(str(rec.get("fish", "")))
    own = {_name_norm(t) for t in _own_name_tokens(fish)[:2]}
    father = _patronym(fish)
    if len(own) != 2 or not father:
        return []
    out: dict[str, list[Record]] = {}
    for shared in own:
        mine = next(iter(own - {shared}))
        for e in by_token.get(shared, []):
            rest = {_name_norm(t) for t in _own_name_tokens(str(e["fish"]))[:2]} - {shared}
            other = next(iter(rest), "")
            if (
                (
                    name_variant(mine, other)
                    or other[:1] == mine[:1]
                    and SequenceMatcher(None, mine, other).ratio() >= SPELLING_RATIO
                )
                and SequenceMatcher(None, father, _patronym(str(e["fish"]))).ratio()
                >= SPELLING_RATIO
                and _in_place(rec, e)
            ):
                out.setdefault(str(e["edo_id"]), []).append(e)
    return next(iter(out.values())) if len(out) == 1 else []


def _in_place(rec: Record, edo: Record) -> bool:
    """Bo'limi AYTILGAN va tuzilmadagi yo'liga mos."""
    place, path = str(rec.get("department") or ""), str(edo["edo_path"])
    if not place.strip():
        return False
    if _BRANCH_DEPT_RE.search(place):
        return bool(_branch_words(place) & _branch_words(path))
    return _same_place(
        {"department": to_latin(place)}, {"department": to_latin(path)}
    )


def _match(
    rec: Record, index: dict[str, list[Record]], by_token: dict[str, list[Record]]
) -> list[Record]:
    """Xodimning tuzilmadagi o'rinlari (bitta odam); aniq bo'lmasa — bo'sh."""
    found = [e for e in _edo_records(rec, index) if _confirmed(rec, e)]
    found = found or _spelling_records(rec, by_token)
    return found if len({e["edo_id"] for e in found}) == 1 else []


@dataclass(slots=True)
class Place:
    """Xodimning tuzilmadagi o'rni."""

    # Departament yoki filial
    department: str
    # Aniq bo'limi; departamentning o'zida ishlasa — bo'sh
    unit: str
    position: str


def _place(found: list[Record], structure: OrgStructure) -> Place | None:
    places = [p for p in found if p["edo_unit"] in structure.units]
    if not places:
        return None
    # Bir necha bo'limda bo'lsa — eng quyisi (aniqrog'i)
    p = max(places, key=lambda p: structure.units[p["edo_unit"]].level)
    chain: list[OrgUnit] = []
    unit = structure.units.get(p["edo_unit"])
    while unit is not None and unit not in chain:
        chain.insert(0, unit)
        unit = structure.units.get(unit.parent_id or "")
    # Filial xodimi — filial nomi, bosh bankda — ildizdan keyingi departament
    branch = next((u for u in chain if _BRANCH_DEPT_RE.search(u.name)), None)
    top = branch or (chain[1] if len(chain) > 1 else chain[0])
    return Place(
        department=top.name,
        unit=chain[-1].name if chain[-1] is not top else "",
        position=str(p["position"] or ""),
    )


def find_places(recs: list[Record], structure: OrgStructure) -> list[Place | None]:
    """Har yozuv uchun tuzilmadagi o'rni (yozuvlar tartibida); noaniq — None."""
    index, by_token = _edo_index(structure), _spelling_index(structure)
    matched = [_match(r, index, by_token) for r in recs]
    claimed: dict[str, int] = {}
    for found in matched:
        if found:
            edo_id = str(found[0]["edo_id"])
            claimed[edo_id] = claimed.get(edo_id, 0) + 1
    out: list[Place | None] = []
    for rec, found in zip(recs, matched, strict=True):
        # Bir odamga ikki akkaunt da'vogar — otasining ismi yoki bo'limi bilan
        # tasdiqlanganigina (adash begona bo'limni olmasin)
        ok = bool(found) and (
            claimed[str(found[0]["edo_id"])] == 1
            or bool(
                _patronym(to_latin(str(rec.get("fish", ""))))
                and _patronym(str(found[0]["fish"]))
            )
            or any(_in_place(rec, e) for e in found)
        )
        out.append(_place(found, structure) if ok else None)
    return out


def _claims(
    people: list[Record], structure: OrgStructure
) -> tuple[dict[str, Record], list[Record]]:
    """(tuzilmadagi xodim id'si -> raqamli yozuvi, bog'lanmagan yozuvlar)."""
    index, by_token = _edo_index(structure), _spelling_index(structure)
    claims: dict[str, list[Record]] = {}
    places: dict[str, list[Record]] = {}
    rest: list[Record] = []
    for rec in people:
        found = _match(rec, index, by_token)
        if not found:
            rest.append(rec)
            continue
        edo_id = str(found[0]["edo_id"])
        claims.setdefault(edo_id, []).append(rec)
        places[edo_id] = found
    linked: dict[str, Record] = {}
    for edo_id, recs in claims.items():
        best = recs
        if len(recs) > 1:
            # Bir odamga ikki yozuv da'vogar — bo'limi mosi; u ham bitta bo'lmasa
            # raqam bog'lanmaydi (yozuvlar alohida, o'z bo'limi bilan qoladi)
            best = [r for r in recs if any(_in_place(r, e) for e in places[edo_id])]
        if len(best) == 1:
            linked[edo_id] = best[0]
            rest.extend(r for r in recs if r is not best[0])
        else:
            rest.extend(recs)
    return linked, rest


def _ip(rec: Record | None) -> str:
    return ", ".join(_ip_numbers(rec)) if rec and _has_value(rec.get("ip")) else ""


def link_staff(people: list[Record], structure: OrgStructure) -> StaffDirectory:
    linked, rest = _claims(people, structure)
    entries = [
        StaffEntry(
            entry_id=f"edo-{p['edo_id']}",
            full_name=_display_name(str(p["fish"])),
            position=str(p["position"] or (linked.get(p["edo_id"]) or {}).get("position") or ""),
            department=str(p["department"]),
            unit_id=p["edo_unit"],
            ip=_ip(linked.get(p["edo_id"])),
        )
        for p in structure.people
    ]
    by_name: dict[frozenset[str], list[str]] = {}
    for u in structure.units.values():
        by_name.setdefault(_dept_key(u.name), []).append(u.unit_id)
    for i, rec in enumerate(rest):
        # Tuzilmada topilmagan xodim ham yo'qolib qolmaydi: bo'lim nomi bitta
        # bo'limga mos kelsa — o'sha yerda, aks holda faqat qidiruvda
        if not _has_contact(rec) and structure.people:
            continue
        dept = str(rec.get("department") or "").strip()
        key = _dept_key(dept)
        ids = by_name.get(key, []) if key else []
        entries.append(
            StaffEntry(
                entry_id=f"rec-{i}",
                full_name=_display_name(to_latin(str(rec.get("fish", "")))),
                position=str(rec.get("position") or ""),
                department=dept,
                unit_id=ids[0] if len(ids) == 1 else None,
                ip=_ip(rec),
            )
        )
    return StaffDirectory(structure=structure, entries=entries)


# Raqam o'zgarsa bir-ikki daqiqada ko'rinadi; fayl (vektor baza) kam o'zgaradi
_STAFF_TTL_SECONDS = 60.0
_FILE_TTL_SECONDS = 300.0
_staff_cache: tuple[float, StaffDirectory] | None = None
_file_cache: tuple[float, list[Record]] | None = None
_lock = asyncio.Lock()


async def _file_employees() -> list[Record]:
    """Bilim bazasiga yuklangan xodimlar fayli. Xato bo'lsa — bo'sh."""
    global _file_cache
    now = time.monotonic()
    if _file_cache and now - _file_cache[0] < _FILE_TTL_SECONDS:
        return _file_cache[1]
    try:
        points: list[dict[str, Any]] = await get_vector_store().scroll_all_pages()
        emps = _kb_employees(points)[0]
    except Exception:  # noqa: BLE001 — users jadvali va tuzilma baribir ko'rinsin
        logger.exception("Yuklangan xodimlar ro'yxatini o'qib bo'lmadi")
        return []
    _file_cache = (now, emps)
    return emps


async def load_staff() -> StaffDirectory:
    """Raqamlari bog'langan tuzilma (keshdan)."""
    global _staff_cache
    async with _lock:
        if _staff_cache and time.monotonic() - _staff_cache[0] < _STAFF_TTL_SECONDS:
            return _staff_cache[1]
        users, emps = await directory_users(), await _file_employees()
        structure = await org_structure()
        # Minglab xodimni solishtirish — boshqa so'rovlarni to'xtatib turmasin
        staff = await asyncio.to_thread(
            lambda: link_staff(_merge_employee_sources(users, emps), structure)
        )
        numbered = sum(1 for e in staff.entries if e.unit_id and e.ip)
        logger.info(
            "Tuzilma raqamlari: %d o'rin, %d tasida IP, %d yozuv tuzilmada topilmadi",
            len(structure.people),
            numbered,
            sum(1 for e in staff.entries if e.entry_id.startswith("rec-")),
        )
        _staff_cache = (time.monotonic(), staff)
        return staff
