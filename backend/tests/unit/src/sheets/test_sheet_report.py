"""Excel hisobot, 3-bosqich: oqim hodisalari, javob tuzilishi va endpoint."""

from collections.abc import Iterator
import io
import json
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook as XlsxBook
import pytest

from src.core.ai.dependencies import get_ai_client
from src.core.errors.exceptions import InstanceProcessingException
from src.sheets import routers
from src.sheets.schemas import SheetReportView
from src.sheets.strings import _RU, _UZ
from src.sheets.usecases import SheetReportUseCase
from src.user.auth.dependencies import get_current_user

ROWS: list[list[Any]] = [
    ["Filial", "Hudud", "Kredit"],
    ["A", "X", 100], ["B", "X", 200], ["C", "Y", 300], ["D", "Z", 400],
]


def _xlsx(*sheets: list[list[Any]]) -> bytes:
    wb = XlsxBook()
    wb.remove(wb.active)
    for i, rows in enumerate(sheets, 1):
        ws = wb.create_sheet(f"V{i}")
        for r in rows:
            ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


class DeadAI:
    """Model ishlamaydi — hisobot baribir chiqishi kerak."""

    async def context_window(self) -> int | None:
        raise RuntimeError("off")

    async def generate_json(self, *a: Any, **kw: Any) -> Any:
        raise RuntimeError("off")


async def _run(data: bytes, filename: str = "f.xlsx", **kw: Any) -> list[dict[str, Any]]:
    uc = SheetReportUseCase(ai_client=DeadAI(), convert_timeout=5)  # type: ignore[arg-type]
    return [ev async for ev in uc.stream(data=data, filename=filename, lang=kw.pop("lang", "uz"), **kw)]


@pytest.mark.parametrize("lang", ["uz", "uz_cyrl", "ru"])
@pytest.mark.asyncio
async def test_stream_events_and_schema(lang: str) -> None:
    events = await _run(_xlsx(ROWS), lang=lang)
    assert [e.get("step") or e["type"] for e in events] == [
        "sheet_read", "sheet_plan", "sheet_write", "report",
    ]
    report = SheetReportView.model_validate(events[-1]["report"])
    assert report.charts and report.kpis and report.insights and not report.by_model
    json.dumps(events)  # sana yoki boshqa turdagi qiymat qolib ketmagan


@pytest.mark.asyncio
async def test_notes_explain_the_numbers() -> None:
    rows = [*ROWS, ["Jami", None, 1100]]
    notes = (await _run(_xlsx(rows)))[-1]["report"]["notes"]
    text = " ".join(n["text"] for n in notes)
    assert "4 ta qator" in text and "Jami" in text
    warn = [n["text"] for n in notes if n["level"] == "warn"]
    assert len(warn) == 1 and "1 100" in warn[0] and "1 000" in warn[0]


@pytest.mark.asyncio
async def test_table_choice() -> None:
    small = [["Karta", "Soni"], ["Humo", 5], ["Visa", 6]]
    data = _xlsx(ROWS, small)
    report = (await _run(data))[-1]["report"]
    assert len(report["tables"]) == 2 and report["table"] == 0
    other = (await _run(data, table=1))[-1]["report"]
    assert other["table"] == 1 and "Humo" in other["charts"][0]["labels"]
    # Mavjud bo'lmagan raqam — odatdagi jadval
    assert (await _run(data, table=9))[-1]["report"]["table"] == 0


@pytest.mark.asyncio
async def test_nothing_to_draw() -> None:
    with pytest.raises(InstanceProcessingException):
        await _run(_xlsx([["Izoh", "Yana"], ["a", "b"], ["a", "b"]]))


def test_all_languages_have_same_keys() -> None:
    assert set(_UZ) == set(_RU)


# --- endpoint ----------------------------------------------------------------
@pytest.fixture
def logged() -> list[Any]:
    return []


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, logged: list[Any]) -> Iterator[TestClient]:
    async def log(entry: Any) -> None:
        logged.append(entry)

    monkeypatch.setattr(routers, "log_question", log)
    app = FastAPI()
    app.include_router(routers.router, prefix="/v1/tools")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_ai_client] = DeadAI
    app.dependency_overrides[routers.SHEET_RATE_LIMIT] = lambda: None
    with TestClient(app) as c:
        yield c


def _post(client: TestClient, data: bytes, name: str = "f.xlsx", **form: Any) -> Any:
    return client.post("/v1/tools/sheet-report", files={"file": (name, data)}, data=form)


def _events(res: Any) -> list[dict[str, Any]]:
    return [json.loads(ln[6:]) for ln in res.text.splitlines() if ln.startswith("data: ")]


def test_endpoint_returns_report(client: TestClient, logged: list[Any]) -> None:
    res = _post(client, _xlsx(ROWS), lang="ru")
    assert res.status_code == 200 and _events(res)[-1]["type"] == "report"
    entry = logged[0]
    assert entry.intent == "sheet_report" and entry.outcome == "answered"
    # Jadval mazmuni jurnalga tushmaydi
    assert entry.answer is None and "400" not in (entry.verdict_note or "")


def test_endpoint_explains_bad_file(client: TestClient, logged: list[Any]) -> None:
    ev = _events(_post(client, b"salom", "f.docx"))[-1]
    assert ev["type"] == "error" and "xlsx" in ev["message"]
    assert logged[0].outcome == "no_info"


def test_endpoint_hides_internal_errors(
    client: TestClient, logged: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*a: Any, **kw: Any) -> None:
        raise ValueError("ichki sir")

    monkeypatch.setattr("src.sheets.usecases.make_report", boom)
    ev = _events(_post(client, _xlsx(ROWS)))[-1]
    assert ev["type"] == "error" and "sir" not in ev["message"]
    assert logged[0].outcome == "error"


def test_endpoint_checks_params(client: TestClient) -> None:
    assert _post(client, _xlsx(ROWS), lang="en").status_code == 422
    assert _post(client, _xlsx(ROWS), table="-1").status_code == 422


def test_route_is_registered() -> None:
    from src.main import presentation

    app = FastAPI()
    presentation.include_routers(app)
    assert "/v1/tools/sheet-report" in str(app.openapi()["paths"].keys())
