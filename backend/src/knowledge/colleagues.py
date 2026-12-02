"""Raqami yo'q xodim o'rniga BO'LIMDOSHLARINI topish (EDO tarkibiy tuzilmasi).

So'ralgan xodimning IP raqami ham, telefoni ham kiritilmagan bo'lsa, foydalanuvchi
quruq "yo'q" emas, o'sha bo'limdagi raqami bor xodimlarni oladi. Kim qaysi bo'limda
ekani — EDO tuzilmasidan (src/edo_structure), raqamlar — odatdagi xodim manbalaridan
(users jadvali + yuklangan fayl). Sof kod: bazaga ham, modelga ham murojaat qilmaydi.
"""

from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re
from typing import Any

from src.core.utils.uzbek_script import to_latin
from src.knowledge.answer_helpers import (
    _BRANCH_DEPT_RE,
    _best_name_matches,
    _branch_words,
    _dept_key,
    _display_name,
    _drop_apos,
    _has_contact,
    _has_value,
    _is_ogli_marker,
    _name_norm,
    _name_query_tokens,
    _own_name_tokens,
    _person_key,
    _place_score,
    _same_place,
    _sort_by_ip,
    _words,
)

Record = dict[str, Any]

# Ko'pi bilan shuncha bo'limdosh taklif qilinadi (avval IP raqami borlar)
MAX_COLLEAGUES = 3


@dataclass(slots=True)
class OrgUnit:
    unit_id: str
    parent_id: str | None
    name: str
    level: int
    path: str


@dataclass(slots=True)
class OrgStructure:
    """EDO tuzilmasi: bo'limlar va ulardagi xodimlar (`edo_unit` — bo'lim id'si)."""

    units: dict[str, OrgUnit] = field(default_factory=dict)
    people: list[Record] = field(default_factory=list)

    def subtree(self, unit_id: str) -> set[str]:
        out = {unit_id}
        while True:
            more = {u.unit_id for u in self.units.values() if u.parent_id in out} - out
            if not more:
                return out
            out |= more

    def department(self, unit_id: str) -> OrgUnit | None:
        """Bo'lim qaysi departamentda: bosh bankda — ildizdan keyingi tugun,
        filialda — filialning o'zi."""
        chain: list[OrgUnit] = []
        unit = self.units.get(unit_id)
        while unit is not None and unit not in chain:
            chain.insert(0, unit)
            unit = self.units.get(unit.parent_id or "")
        if not chain:
            return None
        branch = next((u for u in chain if _BRANCH_DEPT_RE.search(u.name)), None)
        return branch or (chain[1] if len(chain) > 1 else chain[0])

    def scopes(self, unit_id: str) -> list[tuple[str, set[str]]]:
        """Qidiruv doiralari, yaqindan uzoqqa: o'z bo'limi -> ichki bo'limlari ->
        yuqori bo'lim ... departamentgacha. "Bosh bank" (ildiz) butunicha
        olinmaydi — u "bitta departament" emas; filial (BXM) esa olinadi."""
        out: list[tuple[str, set[str]]] = []
        unit = self.units.get(unit_id)
        if unit is not None:
            out.append((unit.name, {unit.unit_id}))
        seen: set[str] = set()
        while unit is not None and unit.unit_id not in seen:
            seen.add(unit.unit_id)
            if unit.level >= 1 or _BRANCH_DEPT_RE.search(unit.name):
                out.append((unit.name, self.subtree(unit.unit_id)))
            unit = self.units.get(unit.parent_id) if unit.parent_id else None
        return out


def _patronym(fish: str) -> str:
    """Otasining ismi (qo'shimchasiz): "Salim o'g'li" / "Salimovich" -> "salim"."""
    own = {_name_norm(t) for t in _own_name_tokens(fish)}
    rest = [
        _name_norm(w)
        for w in fish.split()
        if not _is_ogli_marker(w) and _name_norm(w) not in own and len(w) > 2
    ]
    return re.sub(r"(ovich|evich|ovna|evna)$", "", rest[0]) if rest else ""


# Ismning qo'shimchali shakli: "Behruz" / "Behruzbek", "Ali" / "Alijon"
_NAME_SUFFIXES = ("bek", "jon", "xon", "hon", "boy", "ali", "mirzo")


def name_variant(a: str, b: str) -> bool:
    """Bir ismning ikki yozilishimi (normallashtirilgan so'zlar): qo'shimcha
    ("Behruz"/"Behruzbek") yoki bir-ikki harf farqi ("Baxromjon"/"Bahromjon")."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    if (
        len(short) >= 3
        and long_.startswith(short)
        and long_[len(short) :] in _NAME_SUFFIXES
    ):
        return True
    return (
        min(len(a), len(b)) >= 6
        and a[:1] == b[:1]
        and SequenceMatcher(None, a, b).ratio() >= 0.85
    )


def _variant_person(rec: Record, edo: Record) -> bool:
    """Ism-familiya boshqacha yozilgan, lekin bir odam: bir so'zi AYNAN bir xil,
    ikkinchisi uning varianti va otasining ismi ham mos."""
    fish_a, fish_b = to_latin(str(rec.get("fish", ""))), str(edo.get("fish", ""))
    own_a = [_name_norm(t) for t in _own_name_tokens(fish_a)[:2]]
    own_b = [_name_norm(t) for t in _own_name_tokens(fish_b)[:2]]
    if len(own_a) != 2 or len(own_b) != 2:
        return False
    if not any(
        own_a[i] == own_b[j] and name_variant(own_a[1 - i], own_b[1 - j])
        for i in (0, 1)
        for j in (0, 1)
    ):
        return False
    # Otasining ismi ikkalasida ham bo'lishi shart: bo'lim mosligi yetmaydi
    pa, pb = _patronym(fish_a), _patronym(fish_b)
    if not (
        pa
        and pb
        and (name_variant(pa, pb) or SequenceMatcher(None, pa, pb).ratio() >= 0.8)
    ):
        return False
    # Bo'limi aytilgan bo'lsa — tuzilmadagi o'rniga zid bo'lmasin ("Boshqa" — noma'lum)
    place = to_latin(str(rec.get("department") or "")).strip()
    if not place or place.lower() == "boshqa":
        return True
    return _same_place(
        {"department": place}, {"department": str(edo.get("edo_path") or "")}
    )


def _same_person(rec: Record, edo: Record) -> bool:
    """Bir odammi: ism-familiya bir xil, otasining ismi va filiali zid emas.
    Adashning raqami boshqa odamniki deb berilmasligi kerak."""
    fish_a, fish_b = to_latin(str(rec.get("fish", ""))), str(edo.get("fish", ""))
    key = _person_key(fish_a)
    if key is None or key != _person_key(fish_b):
        return False
    pa, pb = _patronym(fish_a), _patronym(fish_b)
    if pa and pb and SequenceMatcher(None, pa, pb).ratio() < 0.7:
        return False
    place_a, place_b = str(rec.get("department", "")), str(edo.get("edo_path", ""))
    if _BRANCH_DEPT_RE.search(place_a) and place_b:
        # Filial xodimi — tuzilmada ham shu filialda bo'lishi kerak
        return bool(_branch_words(place_a) & _branch_words(place_b))
    return True


def _edo_index(structure: OrgStructure) -> dict[str, list[Record]]:
    index: dict[str, list[Record]] = {}
    for p in structure.people:
        if key := _person_key(str(p["fish"])):
            index.setdefault(key, []).append(p)
        # Ism varianti qidiruvi uchun: har so'zi bo'yicha ("t:" — kalitlar bilan
        # aralashmasin)
        for t in {_name_norm(t) for t in _own_name_tokens(str(p["fish"]))[:2]}:
            index.setdefault(f"t:{t}", []).append(p)
    return index


def _edo_records(rec: Record, index: dict[str, list[Record]]) -> list[Record]:
    """Xodimning tuzilmadagi o'rinlari; kimligi noaniq bo'lsa — bo'sh."""
    fish = to_latin(str(rec.get("fish", "")))
    key = _person_key(fish)
    found = [e for e in index.get(key or "", []) if _same_person(rec, e)]
    if not found:
        # "Behruzbek" (users) / "Behruz" (EDO) — qat'iyroq qoida bilan
        cands = {
            id(e): e
            for t in {_name_norm(t) for t in _own_name_tokens(fish)[:2]}
            for e in index.get(f"t:{t}", [])
        }
        found = [e for e in cands.values() if _variant_person(rec, e)]
    if len({e["edo_id"] for e in found}) > 1:
        # Adashlar — faqat bo'limi mos kelgani
        found = [
            e
            for e in found
            if rec.get("department") and _same_place(rec, {"department": e["edo_path"]})
        ]
        if len({e["edo_id"] for e in found}) > 1:
            return []
    return found


def edo_only_people(people: list[Record], structure: OrgStructure) -> list[Record]:
    """Tuzilmada bor, lekin xodim manbalarida (users, fayl) yo'q xodimlar."""
    by_key: dict[str, list[Record]] = {}
    for p in people:
        if key := _person_key(to_latin(str(p.get("fish", "")))):
            by_key.setdefault(key, []).append(p)
    out: list[Record] = []
    seen: set[str] = set()
    for e in structure.people:
        key = _person_key(str(e["fish"]))
        if key is None or e["edo_id"] in seen:
            continue
        if any(_same_person(p, e) for p in by_key.get(key, [])):
            continue
        if _edo_records_any(e, people):
            continue
        seen.add(e["edo_id"])
        out.append(e)
    return out


def _edo_records_any(edo: Record, people: list[Record]) -> bool:
    """Tuzilmadagi xodim xodim manbalarida boshqacha yozilgan ismi bilan bormi."""
    own = {_name_norm(t) for t in _own_name_tokens(str(edo["fish"]))[:2]}
    return any(
        own
        & {
            _name_norm(t)
            for t in _own_name_tokens(to_latin(str(p.get("fish", ""))))[:2]
        }
        and _variant_person(p, edo)
        for p in people
    )


def _located_contacts(
    people: list[Record], index: dict[str, list[Record]], skip_ids: set[str]
) -> dict[str, list[tuple[Record, Record]]]:
    """Bo'lim id'si -> undagi raqami bor xodimlar [(yozuv, tuzilmadagi o'rni)]."""
    out: dict[str, list[tuple[Record, Record]]] = {}
    for rec in people:
        if not _has_contact(rec):
            continue
        for e in _edo_records(rec, index):
            if e["edo_id"] not in skip_ids:
                out.setdefault(e["edo_unit"], []).append((rec, e))
    return out


@dataclass(slots=True)
class Colleagues:
    # So'ralgan odamning o'z bo'limi va lavozimi (tuzilmadan; topilmasa — o'zinikidek)
    own_unit: str
    # Uning departamenti (yoki filiali); bo'limning o'zi departament bo'lsa — bo'sh
    department: str
    position: str
    # Raqami borlar topilgan doira: o'z bo'limi yoki yuqoriroq bo'lim/departament
    scope: str
    same_unit: bool
    people: list[Record]


def _home_unit(person: Record, structure: OrgStructure) -> str | None:
    """Tuzilmada topilmagan xodim — bo'lim nomi bir xil tugun (bitta bo'lsa)."""
    key = _dept_key(str(person.get("department") or ""))
    ids = [
        u.unit_id for u in structure.units.values() if key and _dept_key(u.name) == key
    ]
    return ids[0] if len(ids) == 1 else None


def _contacts(
    person: Record, people: list[Record], structure: OrgStructure
) -> Colleagues | None:
    """Raqami bor hamkasblar — eng yaqin doiradan: o'z bo'limi, keyin yuqori
    bo'lim (yonidagi bo'limlari bilan) ... departamentgacha."""
    index = _edo_index(structure)
    if person.get("edo_unit"):
        places = [p for p in structure.people if p["edo_id"] == person["edo_id"]]
    else:
        places = _edo_records(person, index)
    places = [p for p in places if p["edo_unit"] in structure.units]
    own_position = str(person.get("position") or "")
    if places:
        # Bir necha bo'limda bo'lsa — eng quyisi (aniqrog'i)
        place = max(places, key=lambda p: structure.units[p["edo_unit"]].level)
        unit_id: str | None = place["edo_unit"]
        own_position = str(place["position"] or own_position)
    else:
        unit_id = _home_unit(person, structure)
    if unit_id is not None:
        located = _located_contacts(people, index, {p["edo_id"] for p in places})
        for i, (name, unit_ids) in enumerate(structure.scopes(unit_id)):
            found: dict[int, tuple[Record, int]] = {}
            for uid in unit_ids:
                for rec, e in located.get(uid, []):
                    found[id(rec)] = (
                        {
                            **rec,
                            "department": structure.units[uid].name,
                            "division": "",
                            "position": e["position"] or rec.get("position", ""),
                            # Bo'lim sarlavhada aytilgan — qatorda takrorlanmaydi
                            "hide_dept": True,
                        },
                        structure.units[uid].level,
                    )
            if found:
                # Raqami (IP) borlar, ular ichida yaqinrog'i (yuqori bo'limdagi rahbar
                # emas, avval yonidagilar) — oldinda
                ranked = sorted(
                    found.values(),
                    key=lambda x: (not _has_value(x[0].get("ip")), -x[1]),
                )
                top = structure.department(unit_id)
                return Colleagues(
                    own_unit=structure.units[unit_id].name,
                    department=top.name if top and top.unit_id != unit_id else "",
                    position=own_position,
                    scope=name,
                    same_unit=i == 0,
                    people=[r for r, _ in ranked],
                )
        if places:
            return None
    # Tuzilmada topilmadi — bo'lim nomi bir xil yozuvlar
    dept = str(person.get("department") or "").strip()
    key = _dept_key(dept)
    same = [
        p
        for p in people
        if key
        and p is not person
        and _has_contact(p)
        and _dept_key(str(p.get("department") or "")) == key
    ]
    if not same:
        return None
    return Colleagues(dept, "", own_position, dept, True, _sort_by_ip(same))


def suggest_colleagues(
    person: Record, people: list[Record], structure: OrgStructure
) -> tuple[list[Record], str]:
    """Raqami yo'q xodim uchun -> (ko'rsatiladigan xodimlar, sarlavha)."""
    found = _contacts(person, people, structure)
    who = _display_name(str(person.get("fish", "")))
    position = (found.position if found else str(person.get("position") or "")).strip()
    unit = found.own_unit if found else str(person.get("department") or "").strip()
    dept = found.department if found else ""
    about = ", ".join(
        x for x in (position, *(f"«{u}»" for u in (unit, dept) if u)) if x
    )
    head = f"{who} — {about}.\n" if about else f"{who}.\n"
    head += "Uning ichki raqami (IP) ham, telefoni ham bazaga kiritilmagan."
    if found is None:
        return [
            person
        ], f"{head}\n\nBo'limidagi boshqa xodimlarning raqami ham topilmadi:"
    if found.same_unit:
        where = "U bilan bir bo'limda ishlaydigan, raqami bor xodimlar"
    else:
        where = (
            "Uning bo'limida raqami bor xodim yo'q. Yuqori bo'lim "
            f"(«{found.scope}») xodimlaridan raqami borlar"
        )
    return found.people[:MAX_COLLEAGUES], (
        f"{head}\n\n{where} — kerakli odamni ulardan so'rashingiz mumkin:"
    )


def silent_in_unit(candidates: list[Record], q_lower: str) -> list[Record]:
    """Raqamsizlar orasidan savoldagi BO'LIMda ishlaydigan va ismi mos xodimlar
    ("IT dagi Azamat"). Tuzilmadagi xodimning bo'limi to'liq yo'li bilan qaraladi:
    "IT departamenti / SI boshqarmasi" dagi odam ham "IT dagi"."""
    toks = _name_query_tokens(q_lower)
    names = [t for t in toks if _best_name_matches(candidates, [t])[1]]
    qwords = {
        w
        for w in _words(_drop_apos(q_lower))
        if not any(w.startswith(n) for n in names)
    }
    inside = [
        c
        for c in candidates
        if _place_score(
            str(c.get("edo_path") or c.get("department") or ""), qwords, True
        )
    ]
    return _best_name_matches(inside, names)[1] if names else []
