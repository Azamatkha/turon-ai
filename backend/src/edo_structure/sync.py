"""EDO tashkiliy tuzilmasini olish va bazaga yozish.

1) `fetch_tree` — EDO'dan butun daraxt (bazaga tegmaydi, --dry-run ham shu);
2) `apply_tree` — bitta tranzaksiyada upsert + ko'rinmaganlarni nofaol qilish;
3) `run_sync`   — ikkalasi, qulf va natijani Redis'ga yozish bilan.
"""

import asyncio
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import json
from typing import Any
import uuid

import httpx
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from loggers import get_logger
from src.core.utils.datetime_utils import get_utc_now
from src.edo_structure.client import EdoAuthError, EdoClient, EdoError
from src.edo_structure.models import EdoDepartment, EdoEmployee
from src.edo_structure.parser import EdoParseError, ParsedFragment
from src.main.config import EdoSyncConfig, config

logger = get_logger(__name__)

RUNNING_KEY = "edo-structure:running"
LAST_KEY = "edo-structure:last"
# EDO parolni rad etsa — panel va jadval shuncha vaqt urinmaydi (akkaunt
# bloklanmasin). Parol to'g'rilangach buyruq bilan ishga tushirilsa, ochiladi.
AUTH_BLOCK_KEY = "edo-structure:auth-blocked"
AUTH_BLOCK_SECONDS = 7 * 24 * 3600
# Celery task_time_limit (1800 s) dan oldin o'zimiz to'xtaymiz — aks holda
# worker majburan o'ldirilib, logout bajarilmay qolardi.
MAX_RUN_SECONDS = 1500
LOCK_SECONDS = 1800
# Muvaffaqiyatli sinxdan keyin shuncha vaqt fon vazifasi qayta ishlamaydi:
# navbatda takror xabar qolgan bo'lsa, EDO bekorga boshidan o'qilmasin.
COOLDOWN = timedelta(minutes=10)
# Cheksiz aylanishdan himoya
MAX_NODES = 5000
MAX_DEPTH = 15
# Oldingi faol tugunlarning shuncha ulushidan kami topilsa — sinx to'xtaydi
# (EDO yarim sahifa bergan bo'lsa, butun tuzilma nofaol bo'lib qolmasin)
MIN_KEEP_RATIO = 0.5


@dataclass(slots=True)
class TreeEmployee:
    edo_id: str
    full_name: str
    position: str


@dataclass(slots=True)
class TreeNode:
    edo_id: str
    parent_id: str | None
    name: str
    level: int
    path: str
    sort_order: int
    # EDO'dagi ko'rinish tartibida
    employees: list[TreeEmployee] = field(default_factory=list)


@dataclass(slots=True)
class SyncReport:
    found: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deactivated: int = 0
    employees_found: int = 0
    employees_created: int = 0
    employees_updated: int = 0
    employees_deactivated: int = 0


async def crawl(client: EdoClient) -> list[TreeNode]:
    """Daraxtni kengligi bo'yicha (BFS) aylanadi. Natijada ota har doim
    boladan oldin turadi."""
    nodes: dict[str, TreeNode] = {}
    queue: deque[str] = deque()
    # Bitta xodim bir necha bo'limda bo'lishi mumkin, bitta bo'limda — bir marta
    placed: set[tuple[str, str]] = set()
    skipped = 0

    def add(fragment: ParsedFragment, parent: TreeNode | None) -> None:
        nonlocal skipped
        if fragment.unknown:
            where = parent.path if parent else "ildiz"
            raise EdoError(
                f"EDO daraxtida {fragment.unknown} ta element tanilmadi ({where}) — "
                "sahifa tuzilishi kutilganidan boshqa, hech narsa yozilmadi. "
                f"Namuna: {fragment.unknown_sample}"
            )
        for item in fragment.nodes:
            if item.edo_id in nodes:
                continue  # ayni tugun qayta keldi (yoki sikl)
            up = nodes.get(item.parent_id) if item.parent_id else None
            up = up or parent
            level = up.level + 1 if up else 0
            if level > MAX_DEPTH or len(nodes) >= MAX_NODES:
                raise EdoError("EDO daraxti kutilganidan katta — to'xtatildi")
            nodes[item.edo_id] = TreeNode(
                edo_id=item.edo_id,
                parent_id=up.edo_id if up else None,
                name=item.name,
                level=level,
                path=f"{up.path} / {item.name}" if up else item.name,
                sort_order=len(nodes),
            )
            queue.append(item.edo_id)
        skipped += fragment.skipped
        for person in fragment.employees:
            owner = nodes.get(person.department_id) if person.department_id else parent
            if owner is None:
                skipped += 1
                continue
            if (owner.edo_id, person.edo_id) in placed:
                continue
            placed.add((owner.edo_id, person.edo_id))
            owner.employees.append(
                TreeEmployee(person.edo_id, person.full_name, person.position)
            )

    add(await client.roots(), None)
    visited = 0
    while queue:
        current = nodes[queue.popleft()]
        add(await client.children(current.edo_id), current)
        visited += 1
        if visited % 25 == 0:
            logger.info(
                "[EDO] %d tugun o'qildi, %d ta topildi, %d ta xodim",
                visited,
                len(nodes),
                len(placed),
            )
    if skipped:
        logger.warning("[EDO] %d ta xodim qatori o'qilmadi", skipped)
    return list(nodes.values())


async def fetch_tree(settings: EdoSyncConfig | None = None) -> list[TreeNode]:
    settings = settings or config.edo_sync
    if not settings.configured:
        raise EdoError(
            "EDO sinxi sozlanmagan: .env da EDO_LOGIN va EDO_PASSWORD bo'lishi kerak"
        )
    async with httpx.AsyncClient(
        timeout=settings.EDO_SYNC_TIMEOUT_SECONDS, follow_redirects=False
    ) as http:
        client = EdoClient(settings, http)
        try:
            async with asyncio.timeout(MAX_RUN_SECONDS):
                await client.login()
                return await crawl(client)
        except TimeoutError:
            raise EdoError("EDO daraxtini olish juda uzoq davom etdi") from None
        except EdoParseError as exc:
            raise EdoError(str(exc)) from exc
        finally:
            await client.logout()


async def apply_tree(
    session: AsyncSession, tree: list[TreeNode], now: datetime, force: bool = False
) -> SyncReport:
    """Upsert. COMMIT QILMAYDI — tranzaksiya chaqiruvchida."""
    if not tree:
        raise EdoError("EDO bo'sh daraxt qaytardi — hech narsa yozilmadi")
    existing = {d.edo_id: d for d in (await session.scalars(select(EdoDepartment))).all()}
    active_before = sum(1 for d in existing.values() if d.is_active)
    if not force and len(tree) < active_before * MIN_KEEP_RATIO:
        raise EdoError(
            f"EDO {len(tree)} ta tugun berdi, bazada {active_before} ta faol bor — "
            "keskin kamaygan, hech narsa yozilmadi"
        )

    report = SyncReport(found=len(tree))
    for node in tree:
        values: dict[str, Any] = {**asdict(node), "is_active": True}
        del values["employees"]
        row = existing.get(node.edo_id)
        if row is None:
            session.add(EdoDepartment(**values, synced_at=now))
            # Ota boladan oldin yozilsin (jadval o'ziga FK bilan bog'langan)
            await session.flush()
            report.created += 1
            continue
        # Tartib raqami siljishi (yuqoriga tugun qo'shilsa) "yangilandi" emas
        changed = any(
            getattr(row, key) != value
            for key, value in values.items()
            if key != "sort_order"
        )
        for key, value in values.items():
            setattr(row, key, value)
        row.synced_at = now
        if changed:
            report.updated += 1
        else:
            report.unchanged += 1

    seen = {node.edo_id for node in tree}
    for row in existing.values():
        if row.edo_id not in seen and row.is_active:
            row.is_active = False
            report.deactivated += 1
    await session.flush()
    await _apply_employees(session, tree, now, force, report)
    return report


async def _apply_employees(
    session: AsyncSession,
    tree: list[TreeNode],
    now: datetime,
    force: bool,
    report: SyncReport,
) -> None:
    existing = {
        (e.department_id, e.edo_id): e
        for e in (await session.scalars(select(EdoEmployee))).all()
    }
    active_before = sum(1 for e in existing.values() if e.is_active)
    report.employees_found = sum(len(node.employees) for node in tree)
    if not force and report.employees_found < active_before * MIN_KEEP_RATIO:
        raise EdoError(
            f"EDO {report.employees_found} ta xodim berdi, bazada {active_before} ta "
            "faol bor — keskin kamaygan, hech narsa yozilmadi"
        )

    seen: set[tuple[str, str]] = set()
    for node in tree:
        for order, person in enumerate(node.employees):
            key = (node.edo_id, person.edo_id)
            seen.add(key)
            row = existing.get(key)
            if row is None:
                session.add(
                    EdoEmployee(
                        department_id=node.edo_id,
                        **asdict(person),
                        sort_order=order,
                        is_active=True,
                        synced_at=now,
                    )
                )
                report.employees_created += 1
                continue
            if (row.full_name, row.position, row.is_active) != (
                person.full_name,
                person.position,
                True,
            ):
                report.employees_updated += 1
            row.full_name = person.full_name
            row.position = person.position
            row.sort_order = order
            row.is_active = True
            row.synced_at = now

    for key, row in existing.items():
        if key not in seen and row.is_active:
            row.is_active = False
            report.employees_deactivated += 1
    await session.flush()


async def recently_synced(redis: Redis) -> bool:
    """Oxirgi sinx COOLDOWN ichida MUVAFFAQIYATLI tugaganmi."""
    raw = await redis.get(LAST_KEY)
    if not raw:
        return False
    try:
        last = json.loads(raw)
        finished = datetime.fromisoformat(last["finished_at"])
    except (ValueError, KeyError, TypeError):
        return False
    return bool(last.get("ok")) and get_utc_now() - finished < COOLDOWN


async def run_sync(
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    force: bool = False,
    ignore_auth_block: bool = False,
) -> SyncReport:
    if not ignore_auth_block and await redis.exists(AUTH_BLOCK_KEY):
        raise EdoError(
            "EDO oldingi urinishda login/parolni rad etgan — .env ni to'g'rilab, "
            "sinxni buyruq orqali ishga tushiring"
        )
    lock = uuid.uuid4().hex
    if not await redis.set(RUNNING_KEY, lock, nx=True, ex=LOCK_SECONDS):
        raise EdoError("Sinx hozir ishlayapti")

    last: dict[str, Any] = {
        "started_at": get_utc_now().isoformat(),
        "ok": False,
        "error": "Kutilmagan xato — server loglarini ko'ring",
    }
    try:
        tree = await fetch_tree()
        async with session_factory() as session, session.begin():
            report = await apply_tree(session, tree, get_utc_now(), force=force)
        last |= {"ok": True, "error": None, **asdict(report)}
        await redis.delete(AUTH_BLOCK_KEY)
        return report
    except EdoError as exc:
        last["error"] = str(exc)
        if isinstance(exc, EdoAuthError):
            await redis.set(AUTH_BLOCK_KEY, "1", ex=AUTH_BLOCK_SECONDS)
        raise
    finally:
        last["finished_at"] = get_utc_now().isoformat()
        try:
            await redis.set(LAST_KEY, json.dumps(last, ensure_ascii=False))
        finally:
            # Faqat O'Z qulfimiz (muddati tugab, boshqasi olgan bo'lishi mumkin)
            if await redis.get(RUNNING_KEY) == lock:
                await redis.delete(RUNNING_KEY)
