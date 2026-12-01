from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import Base
from src.core.database.mixins import TimestampMixin


class EdoDepartment(Base, TimestampMixin):
    """EDO'dagi tashkiliy tuzilma tuguni (boshqarma, departament, bo'lim).

    Faqat sinx (src/edo_structure/sync.py) yozadi, admin panel faqat o'qiydi.
    EDO'dan yo'qolgan tugun o'chirilmaydi — `is_active=false` bo'ladi.
    """

    __tablename__ = "edo_departments"

    # EDO'dagi `data-id`. Dublikat bo'lmasligi shu asosiy kalitdan.
    edo_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Yuqori tugun; ildizda NULL
    parent_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("edo_departments.edo_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(500))
    # Chuqurlik: ildiz — 0
    level: Mapped[int] = mapped_column(Integer, default=0)
    # "Bosh bank / Ijro nazorati departamenti / Devonxona"
    path: Mapped[str] = mapped_column(Text)
    # EDO'dagi ko'rinish tartibi (daraxtni o'sha tartibda chizish uchun)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Oxirgi marta EDO'da ko'rilgan vaqt
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
