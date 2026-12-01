"""Ichki raqamlar — tarkibiy tuzilma bo'ylab (web)."""

from src.core.errors.exceptions import InstanceProcessingException
from src.knowledge.staff_directory import load_staff
from src.user.schemas import DirectoryStaffModel, DirectoryUnitModel
from src.user.usecases.directory import DIRECTORY_LIMIT, MIN_SEARCH_LEN


class StaffDirectoryUseCase:
    async def units(self) -> list[DirectoryUnitModel]:
        staff = await load_staff()
        return [
            DirectoryUnitModel(id=u.unit_id, parent_id=u.parent_id, name=u.name)
            for u in staff.units()
        ]

    async def staff(self, unit: str | None, q: str | None) -> list[DirectoryStaffModel]:
        unit = (unit or "").strip() or None
        q = (q or "").strip()
        if q and len(q) < MIN_SEARCH_LEN:
            q = ""
        if not unit and not q:
            raise InstanceProcessingException(
                "Bo'limni tanlang yoki kamida 2 ta belgi kiriting"
            )
        directory = await load_staff()
        found = (
            directory.search(q, unit, DIRECTORY_LIMIT)
            if q
            else directory.members(unit or "")
        )
        return [
            DirectoryStaffModel(
                id=e.entry_id,
                full_name=e.full_name,
                position=e.position or None,
                department=e.department or None,
                ip_number=e.ip or None,
            )
            for e in found
        ]


def get_staff_directory_use_case() -> StaffDirectoryUseCase:
    return StaffDirectoryUseCase()
