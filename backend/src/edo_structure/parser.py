"""EDO sahifasi va tugun javobidan bo'limlarni ajratish (tarmoqsiz, sof kod).

Daraxt: `ul#department-tree` ichida `li.department-node[data-id]`. Tugun
ochilganda EDO `{"html": "<ul><li>...</li></ul>"}` qaytaradi; unda xodimlar
(checkbox'li `li`) ham bor. Xodimlar ATAYLAB olinmaydi: faqat bo'lim nomi.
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
class ParsedFragment:
    nodes: list[ParsedNode] = field(default_factory=list)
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


def _is_employee(li: Tag) -> bool:
    """Checkbox'i bevosita o'zida (ichki ro'yxatda emas) bo'lgan `li` — xodim."""
    return any(
        box.find_parent("li") is li for box in li.select('input[type="checkbox"]')
    )


def _name(li: Tag) -> str:
    """Tugunning o'z nomi — ichki ro'yxatlar (bolalar, xodimlar) siz."""
    clone = copy(li)
    while (el := clone.find(["ul", "ol", "li", "script", "style", "input", "svg"])):
        el.decompose()
    return " ".join(clone.get_text(" ").split())


def _collect(root: Tag) -> ParsedFragment:
    out = ParsedFragment()
    for li in root.find_all("li"):
        if not _is_department(li):
            # Xodim emas, lekin ochiladigan tugunga o'xshaydi — tuzilma
            # o'zgargan bo'lsa jimgina yo'qotib qo'ymaymiz
            if not _is_employee(li) and (li.get("data-id") or li.find("a") or li.find("i")):
                out.add_unknown(li)
            continue
        name = _name(li)
        if not name:
            out.add_unknown(li)
            continue
        parent = next((p for p in li.find_parents("li") if _is_department(p)), None)
        out.nodes.append(
            ParsedNode(
                edo_id=str(li["data-id"]).strip(),
                name=name[:500],
                parent_id=str(parent["data-id"]).strip() if parent else None,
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
