from datetime import datetime

from pydantic import BaseModel, ConfigDict


class EdoDepartmentView(BaseModel):
    edo_id: str
    parent_id: str | None
    name: str
    level: int
    path: str
    is_active: bool
    synced_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EdoEmployeeView(BaseModel):
    edo_id: str
    department_id: str
    full_name: str
    position: str
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class EdoSyncResultView(BaseModel):
    """Oxirgi urinish natijasi (muvaffaqiyatli yoki xato)."""

    started_at: datetime
    finished_at: datetime
    ok: bool
    error: str | None = None
    found: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deactivated: int = 0
    employees_found: int = 0
    employees_created: int = 0
    employees_updated: int = 0
    employees_deactivated: int = 0


class EdoStructureView(BaseModel):
    # .env da EDO sinxi sozlanganmi
    configured: bool
    running: bool
    # Oxirgi MUVAFFAQIYATLI sinx vaqti (bazadan)
    last_synced_at: datetime | None
    last: EdoSyncResultView | None
    # EDO ko'rinishidagi tartibda, tekis ro'yxat — daraxt parent_id bo'yicha
    items: list[EdoDepartmentView]
    # Bo'lim ichida EDO tartibida — bo'limga department_id bo'yicha
    employees: list[EdoEmployeeView]
