"""EDO tashkiliy tuzilmasini bazaga sinxlash.

Ishlatish (app konteyneri ichida):

    python -m scripts.sync_edo_tree --dry-run   # faqat ko'rsatadi, yozmaydi
    python -m scripts.sync_edo_tree             # bazaga yozadi
    python -m scripts.sync_edo_tree --force     # tugunlar keskin kamaysa ham yozadi

Login/parol faqat `.env` dan: EDO_LOGIN, EDO_PASSWORD.
Xato bo'lsa chiqish kodi 1 (cron uchun).
"""

import argparse
import asyncio
import sys

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.core.redis.core import create_redis_client
from src.edo_structure.client import EdoError
from src.edo_structure.sync import TreeNode, fetch_tree, run_sync
from src.main.config import config


def print_tree(tree: list[TreeNode]) -> None:
    children: dict[str | None, list[TreeNode]] = {}
    for node in tree:
        children.setdefault(node.parent_id, []).append(node)
    stack = list(reversed(children.get(None, [])))
    while stack:
        node = stack.pop()
        # Xodimlar faqat SONI bilan — ismlar terminal tarixida qolmasin
        people = f"  ({len(node.employees)} xodim)" if node.employees else ""
        print(f"{'    ' * node.level}{node.name}  [{node.edo_id}]{people}")
        stack.extend(reversed(children.get(node.edo_id, [])))


async def main(dry_run: bool, force: bool) -> int:
    try:
        if dry_run:
            tree = await fetch_tree()
            print_tree(tree)
            people = sum(len(node.employees) for node in tree)
            print(
                f"\nTopildi: {len(tree)} ta tugun, {people} ta xodim. "
                "Bazaga hech narsa yozilmadi."
            )
            return 0

        engine = create_async_engine(config.postgres.dsn_async)
        redis = create_redis_client(config.redis.dsn)
        try:
            report = await run_sync(
                async_sessionmaker(bind=engine, expire_on_commit=False),
                redis,
                force=force,
                ignore_auth_block=True,
            )
        finally:
            await redis.aclose()
            await engine.dispose()
    except EdoError as exc:
        print(f"XATO: {exc}", file=sys.stderr)
        return 1
    print(
        f"Topildi: {report.found} | yangi: {report.created} | "
        f"yangilangan: {report.updated} | o'zgarmagan: {report.unchanged} | "
        f"nofaol qilingan: {report.deactivated}"
    )
    print(
        f"Xodimlar: {report.employees_found} | yangi: {report.employees_created} | "
        f"yangilangan: {report.employees_updated} | "
        f"nofaol qilingan: {report.employees_deactivated}"
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EDO tashkiliy tuzilmasini sinxlash")
    parser.add_argument("--dry-run", action="store_true", help="bazaga yozmaslik")
    parser.add_argument(
        "--force", action="store_true", help="tugunlar keskin kamaysa ham yozish"
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.dry_run, args.force)))
