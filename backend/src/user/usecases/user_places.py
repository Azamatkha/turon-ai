"""Foydalanuvchilarning departament va lavozimi — tarkibiy tuzilmadan.

users jadvaliga YOZILMAYDI: tuzilma yangilansa jadval ham yangilanadi, noto'g'ri
moslik esa asl ma'lumotni buzmaydi.
"""

import asyncio

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from loggers import get_logger
from src.knowledge.directory import _to_record, org_structure
from src.knowledge.staff_directory import find_places
from src.user.dependencies import get_user_repository
from src.user.repositories import UserRepository
from src.user.schemas import UserPlaceModel

logger = get_logger(__name__)


class UserPlacesUseCase:
    def __init__(self, repository: UserRepository) -> None:
        self.repository = repository

    async def execute(self, session: AsyncSession) -> list[UserPlaceModel]:
        """Faqat tuzilmada aniq topilganlar; qolganlari ro'yxatda bo'lmaydi."""
        structure = await org_structure()
        if not structure.people:
            return []
        users = await self.repository.search_list(session)
        # Solishtirish og'ir — boshqa so'rovlarni to'xtatib turmasin
        places = await asyncio.to_thread(
            find_places, [_to_record(u) for u in users], structure
        )
        found = [
            UserPlaceModel(
                user_id=u.id,
                department=p.department,
                unit=p.unit or None,
                position=p.position or None,
            )
            for u, p in zip(users, places, strict=True)
            if p is not None
        ]
        logger.info("Tuzilmada topilgan foydalanuvchilar: %d / %d", len(found), len(users))
        return found


def get_user_places_use_case(
    repository: UserRepository = Depends(get_user_repository),
) -> UserPlacesUseCase:
    return UserPlacesUseCase(repository=repository)
