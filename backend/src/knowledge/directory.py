"""Chat-bot uchun xodimlar MA'LUMOTNOMASI (users jadvali) bo'yicha qidiruv.

Xodimlar o'z kontaktini (ichki IP raqam) o'zi kiritadi, admin esa ularga
kalit so'z qo'yadi ("edo", "ip telefoniya"). Bu ma'lumot vektor bazadagi
yuklangan xodimlar ro'yxatidan YANGIROQ — shuning uchun bot avval shu yerga
qaraydi, topilmasa vektor bazaga o'tadi.

Javobda: F.I.Sh., bo'lim, lavozim va IP; IP yo'q bo'lsa — telefon.

Oqim (SSE) yo'lida FastAPI dependency sessiyasi javob tugashidan oldin
yopilishi mumkin, shuning uchun har so'rov o'zining qisqa sessiyasini ochadi.
"""

import time
from typing import Any

from sqlalchemy import select

from loggers import get_logger
from src.core.database.session import async_session
from src.core.utils.uzbek_script import to_latin
from src.edo_structure.models import EdoDepartment, EdoEmployee
from src.knowledge.colleagues import OrgStructure, OrgUnit
from src.user.models import User
from src.user.repositories import UserRepository

logger = get_logger(__name__)


def _fmt_phone(phone: str | None) -> str:
    """"+998991234567" -> "+998 99 123 45 67" (boshqa ko'rinish — o'zgarishsiz)."""
    d = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(d) == 12 and d.startswith("998"):
        return f"+998 {d[3:5]} {d[5:8]} {d[8:10]} {d[10:12]}"
    return (phone or "").strip()


def _to_record(u: User) -> dict[str, Any]:
    """Users qatorini xodim yozuviga (_format_employee_answer formati) aylantiradi."""
    fish = " ".join(p for p in (u.last_name, u.first_name, u.patronym) if p)
    return {
        "fish": fish,
        "department": u.department or "",
        "division": "",
        "position": u.position or "",
        "ip": u.ip_number or "",
        "phone": _fmt_phone(u.phone_number),
    }


_USERS_TTL_SECONDS = 60.0
_users_cache: tuple[float, list[dict[str, Any]]] | None = None


async def directory_users() -> list[dict[str, Any]]:
    """Ma'lumotnomadagi barcha xodimlar (xodim qidiruvining BIRINCHI manbasi).

    Har savolda ishlaydi, shuning uchun 60 soniya xotirada saqlanadi —
    xodim raqamini o'zgartirsa, bir daqiqada botga ham yetib boradi.
    Xato bo'lsa — bo'sh (vektor bazaga o'tiladi)."""
    global _users_cache
    now = time.monotonic()
    if _users_cache is not None and now - _users_cache[0] < _USERS_TTL_SECONDS:
        return _users_cache[1]
    try:
        async with async_session() as session:
            users = await UserRepository().directory_all(session)
    except Exception:  # noqa: BLE001
        logger.exception("Ma'lumotnomani o'qib bo'lmadi")
        return []
    records = [_to_record(u) for u in users]
    _users_cache = (now, records)
    return records


# Tuzilma kuniga bir marta o'zgaradi (EDO sinxi) — kesh uzoqroq
_STRUCTURE_TTL_SECONDS = 300.0
_structure_cache: tuple[float, OrgStructure] | None = None


async def org_structure() -> OrgStructure:
    """EDO tarkibiy tuzilmasi (faqat faol bo'lim va xodimlar).

    Raqamlar bu yerda YO'Q — faqat kim qaysi bo'limda (qara: colleagues.py).
    Xato bo'lsa yoki sinx hali qilinmagan bo'lsa — bo'sh tuzilma."""
    global _structure_cache
    now = time.monotonic()
    if _structure_cache and now - _structure_cache[0] < _STRUCTURE_TTL_SECONDS:
        return _structure_cache[1]
    try:
        async with async_session() as session:
            units = (
                await session.scalars(
                    select(EdoDepartment)
                    .where(EdoDepartment.is_active.is_(True))
                    .order_by(EdoDepartment.sort_order)
                )
            ).all()
            people = (
                await session.scalars(
                    select(EdoEmployee)
                    .where(EdoEmployee.is_active.is_(True))
                    .order_by(EdoEmployee.department_id, EdoEmployee.sort_order)
                )
            ).all()
    except Exception:  # noqa: BLE001
        logger.exception("Tarkibiy tuzilmani o'qib bo'lmadi")
        return OrgStructure()
    by_id = {
        u.edo_id: OrgUnit(u.edo_id, u.parent_id, u.name, u.level, u.path) for u in units
    }
    structure = OrgStructure(
        units=by_id,
        people=[
            {
                # Ism moslash lotincha ishlaydi
                "fish": to_latin(p.full_name),
                "department": by_id[p.department_id].name,
                "division": "",
                "position": p.position,
                "ip": "",
                "phone": "",
                "edo_id": p.edo_id,
                "edo_unit": p.department_id,
                "edo_path": by_id[p.department_id].path,
            }
            for p in people
            if p.department_id in by_id
        ],
    )
    _structure_cache = (now, structure)
    return structure


async def users_with_keywords() -> list[tuple[list[str], dict[str, Any]]]:
    """Kalit so'zli xodimlar: [(kalit so'zlar, yozuv), ...]."""
    try:
        async with async_session() as session:
            users = await UserRepository().directory_with_keywords(session)
    except Exception:  # noqa: BLE001
        logger.exception("Ma'lumotnomadan kalit so'z bo'yicha qidiruv xatosi")
        return []
    return [(list(u.keywords or []), _to_record(u)) for u in users]
