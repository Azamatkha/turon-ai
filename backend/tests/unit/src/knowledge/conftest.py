from collections.abc import Awaitable, Callable

import pytest

from src.knowledge import usecases as uc_mod
from src.knowledge.colleagues import OrgStructure


@pytest.fixture(autouse=True)
def empty_org_structure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Xodim qidiruvi testlarda bazaga (EDO tuzilmasi) ulanmasin."""

    async def empty() -> OrgStructure:
        return OrgStructure()

    fake: Callable[[], Awaitable[OrgStructure]] = empty
    monkeypatch.setattr(uc_mod, "org_structure", fake)
