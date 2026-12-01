"""EDO sahifasi va tugun javobidan bo'limlarni ajratish (tarmoqsiz, sof kod).

Daraxt: `ul#department-tree` ichida `li.department-node[data-id]`. Tugun
ochilganda EDO `{"html": "<ul>xodimlar</ul><li>bo'lim</li>..."}` qaytaradi.
Xodim — checkbox'li `li`: `input[value]` (EDO'dagi id), F.I.Sh. va
`span.position` (lavozim).
"""

from copy import copy
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, Tag

NODE_CLASS = "department-node"


class EdoParseError(Exception):
    """Sahifa tuzilishi kutilganidan boshqacha."""


@dataclass(slots=True)
class ParsedNode:
    edo_id: str
    name: str
    # Shu HTML bo'lagi ichidagi ota tugun; None — bo'lakning o'z darajasi
    parent_id: str | None


@dataclass(slots=True)
class ParsedEmployee:
    edo_id: str
    full_name: str
    position: str
    # Shu HTML bo'lagi ichidagi bo'limi; None — bo'lak egasi bo'lgan bo'lim
    department_id: str | None


@dataclass(slots=True)
class ParsedFragment:
    nodes: list[ParsedNode] = field(default_factory=list)
    employees: list[ParsedEmployee] = field(default_factory=list)
    # Checkbox'i bor, lekin id yoki ismi yo'q qatorlar
    skipped: int = 0
    # Xodim ham, tanish bo'lim ham bo'lmagan `li` lar soni (matni logga
    # yozilmaydi — ichida xodim ismi bo'lishi mumkin)
    unknown: int = 0
    # Birinchi tanilmagan `li` ning QOLIPI (matn va qiymatlarsiz) — xato xabarida
    # parserni moslash uchun yetarli, shaxsiy ma'lumot esa chiqmaydi
    unknown_sample: str = ""

    def add_unknown(self, li: Tag) -> None:
        self.unknown += 1
        if not self.unknown_sample:
            self.unknown_sample = " > ".join(
                _skeleton(el) for el in [li, *li.find_all(True)[:8]]
            )


def _skeleton(el: Tag) -> str:
    """Teg, klasslar va atribut NOMLARI: `li.node[data-id]`."""
    classes = "".join(f".{c}" for c in el.get("class") or [])
    attrs = ",".join(sorted(a for a in el.attrs if a != "class"))
    return f"{el.name}{classes}" + (f"[{attrs}]" if attrs else "")


def is_login_page(html: str) -> bool:
    return bool(BeautifulSoup(html, "html.parser").select_one('input[name="password"]'))


def csrf_token(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    hidden = soup.select_one('form input[name="_token"]')
    if hidden and hidden.get("value"):
        return str(hidden["value"])
    meta = soup.select_one('meta[name="csrf-token"]')
    return str(meta["content"]) if meta and meta.get("content") else None


def _is_department(li: Tag) -> bool:
    return NODE_CLASS in (li.get("class") or []) and bool(li.get("data-id"))


def _checkbox(li: Tag) -> Tag | None:
    """`li` ning O'Z checkbox'i (ichki ro'yxatdagi emas). Bor bo'lsa — xodim."""
    return next(
        (
            box
            for box in li.select('input[type="checkbox"]')
            if box.find_parent("li") is li
        ),
        None,
    )


def _text(el: Tag) -> str:
    return " ".join(el.get_text(" ").split())


def _employee(li: Tag, box: Tag, department_id: str | None) -> ParsedEmployee | None:
    """Xodim emas (masalan "hammasini tanlash") yoki to'liq emas bo'lsa — None."""
    edo_id = str(box.get("value") or "").strip()
    body = copy(li.find("label") or li)
    span = body.select_one("span.position") or body.find("span", title=True)
    position = ""
    if span is not None:
        # Matn sahifada qisqartirilgan bo'lishi mumkin — title to'liq
        position = " ".join(str(span.get("title") or "").split()) or _text(span)
    while (el := body.find(["span", "ul", "ol", "script", "style", "input"])):
        el.decompose()
    full_name = _text(body)
    if edo_id in ("", "on") or len(edo_id) > 64 or not full_name:
        return None
    return ParsedEmployee(edo_id, full_name[:300], position[:500], department_id)


def _name(li: Tag) -> str:
    """Tugunning o'z nomi — ichki ro'yxatlar (bolalar, xodimlar) siz."""
    # EDO uzun nomni "..." bilan kesib ko'rsatadi, to'lig'i — title'da
    strong = li.select_one("strong.dept-name[title]")
    if strong is not None and strong.find_parent("li") is li:
        if title := " ".join(str(strong["title"]).split()):
            return title
    clone = copy(li)
    while (el := clone.find(["ul", "ol", "li", "script", "style", "input", "svg"])):
        el.decompose()
    return _text(clone)


def _collect(root: Tag) -> ParsedFragment:
    out = ParsedFragment()
    for li in root.find_all("li"):
        parent = next((p for p in li.find_parents("li") if _is_department(p)), None)
        parent_id = str(parent["data-id"]).strip() if parent else None
        if not _is_department(li):
            box = _checkbox(li)
            if box is not None:
                if employee := _employee(li, box, parent_id):
                    out.employees.append(employee)
                else:
                    out.skipped += 1
                continue
            # Xodim emas, lekin ochiladigan tugunga o'xshaydi — tuzilma
            # o'zgargan bo'lsa jimgina yo'qotib qo'ymaymiz
            if li.get("data-id") or li.find("a") or li.find("i"):
                out.add_unknown(li)
            continue
        name = _name(li)
        if not name:
            out.add_unknown(li)
            continue
        out.nodes.append(
            ParsedNode(
                edo_id=str(li["data-id"]).strip(),
                name=name[:500],
                parent_id=parent_id,
            )
        )
    return out


def parse_root(html: str) -> ParsedFragment:
    tree = BeautifulSoup(html, "html.parser").select_one("ul#department-tree")
    if tree is None:
        raise EdoParseError("EDO sahifasida ul#department-tree topilmadi")
    result = _collect(tree)
    if not result.nodes:
        raise EdoParseError("EDO daraxti bo'sh: li.department-node topilmadi")
    return result


def parse_fragment(html: str) -> ParsedFragment:
    return _collect(BeautifulSoup(html, "html.parser"))
