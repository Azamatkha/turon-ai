"""EDO tashkiliy tuzilmasi: parser, mijoz (soxta EDO bilan), sinx."""

from collections.abc import Callable
from datetime import UTC, datetime
import json
import logging
from typing import Any
from urllib.parse import parse_qs

import httpx
from pydantic import SecretStr, ValidationError
import pytest

from src.edo_structure import sync as sync_module
from src.edo_structure.client import EdoAuthError, EdoClient, EdoError
from src.edo_structure.models import EdoDepartment
from src.edo_structure.parser import (
    EdoParseError,
    csrf_token,
    parse_fragment,
    parse_root,
)
from src.edo_structure.sync import (
    AUTH_BLOCK_KEY,
    LAST_KEY,
    RUNNING_KEY,
    TreeNode,
    apply_tree,
    crawl,
    run_sync,
)
from src.main.config import EdoSyncConfig

PASSWORD = "maxfiy-parol-123"
SETTINGS = EdoSyncConfig(
    EDO_BASE_URL="https://edo.test",
    EDO_LOGIN="robot",
    EDO_PASSWORD=SecretStr(PASSWORD),
    EDO_TREE_NODE_PATH="/tree/{id}",
)
LOGIN_HTML = (
    '<form action="/login"><input type="hidden" name="_token" value="tok-1">'
    '<input name="username"><input type="password" name="password"></form>'
)
COMPOSE_HTML = """
<meta name="csrf-token" content="tok-2">
<ul><li><a>menyu</a></li></ul>
<ul id="department-tree" class="department-tree">
  <li class="department-node" data-id="1"><i class="fa"></i><span>Kengash  a'zolar</span></li>
  <li class="department-node" data-id="2"><i class="fa"></i><span>Bosh bank</span><ul class="children"></ul></li>
</ul>"""
EMPLOYEE = (
    '<li>\r\n<label class="x"><input type="checkbox" value="77">Aliyev Vali'
    '<span title="Direktor">Direktor</span></label></li>'
)
CHILDREN = {
    "1": f"<ul>{EMPLOYEE}</ul>",
    "2": f'<ul>{EMPLOYEE}<li class="department-node" data-id="3"><i></i>IT departamenti</li></ul>',
    "3": f"""<ul>{EMPLOYEE}
        <li class="department-node" data-id="4"><i></i>SI boshqarmasi
          <ul><li class="department-node" data-id="5">SI bo'limi</li></ul></li></ul>""",
    "4": "<ul></ul>",
    "5": "",
}


class FakeEdo:
    """Laravel'ga o'xshash soxta EDO."""

    def __init__(self, accept: bool = True) -> None:
        self.accept = accept
        self.logged_in = False
        self.calls: list[str] = []
        self.login_bodies: list[dict[str, list[str]]] = []
        self.override: Callable[[httpx.Request], httpx.Response | None] = lambda _: None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        custom = self.override(request)
        if custom is not None:
            return custom
        if path == "/login" and request.method == "GET":
            return httpx.Response(200, html=LOGIN_HTML)
        if path == "/login":
            self.login_bodies.append(parse_qs(request.content.decode()))
            self.logged_in = self.accept
            where = "/home" if self.accept else "/login"
            return httpx.Response(302, headers={"location": f"https://edo.test{where}"})
        if path == "/logout":
            self.logged_in = False
            return httpx.Response(302, headers={"location": "/login"})
        if not self.logged_in:
            return httpx.Response(302, headers={"location": "https://edo.test/login"})
        if path == "/fe/new/compose":
            return httpx.Response(200, html=COMPOSE_HTML)
        return httpx.Response(200, json={"html": CHILDREN[path.rsplit("/", 1)[-1]]})

    def count(self, call: str) -> int:
        return self.calls.count(call)


async def _no_sleep(_: float) -> None:
    return None


@pytest.fixture
def edo(monkeypatch: pytest.MonkeyPatch) -> FakeEdo:
    fake = FakeEdo()
    real = httpx.AsyncClient

    def make(**kwargs: Any) -> httpx.AsyncClient:
        return real(transport=httpx.MockTransport(fake.handler), **kwargs)

    monkeypatch.setattr(sync_module.httpx, "AsyncClient", make)
    monkeypatch.setattr(
        sync_module, "EdoClient", lambda s, h: EdoClient(s, h, sleep=_no_sleep)
    )
    return fake


# --- Parser ------------------------------------------------------------------
def test_parse_root_only_tree_nodes() -> None:
    nodes = parse_root(COMPOSE_HTML).nodes
    assert [(n.edo_id, n.name) for n in nodes] == [("1", "Kengash a'zolar"), ("2", "Bosh bank")]


def test_fragment_skips_employees_and_keeps_nesting() -> None:
    result = parse_fragment(CHILDREN["3"])
    assert [(n.edo_id, n.name, n.parent_id) for n in result.nodes] == [
        ("4", "SI boshqarmasi", None),
        ("5", "SI bo'limi", "4"),
    ]
    assert result.unknown == 0
    assert "Aliyev" not in str(result)


def test_unknown_expandable_item_is_reported() -> None:
    assert parse_fragment('<ul><li data-id="9">Yangi tur</li></ul>').unknown == 1
    # Xato xabaridagi namunada faqat qolip: ism ham, id qiymati ham yo'q
    sample = parse_fragment(
        '<ul><li class="x" data-id="9"><i class="fa"></i><b title="Vali">Aliyev</b></li></ul>'
    ).unknown_sample
    assert sample == "li.x[data-id] > i.fa > b[title]"
    # "Ma'lumot yo'q" kabi oddiy qator — xato emas
    assert parse_fragment("<ul><li>Ma'lumot yo'q</li></ul>").unknown == 0


def test_missing_tree_is_error() -> None:
    with pytest.raises(EdoParseError):
        parse_root("<html></html>")


def test_csrf_from_form_and_meta() -> None:
    assert csrf_token(LOGIN_HTML) == "tok-1"
    assert csrf_token(COMPOSE_HTML) == "tok-2"
    assert csrf_token("<p></p>") is None


# --- Mijoz -------------------------------------------------------------------
async def test_full_tree_and_logout(edo: FakeEdo) -> None:
    tree = await sync_module.fetch_tree(SETTINGS)
    assert [(n.edo_id, n.parent_id, n.level) for n in tree] == [
        ("1", None, 0),
        ("2", None, 0),
        ("3", "2", 1),
        ("4", "3", 2),
        ("5", "4", 3),
    ]
    assert tree[-1].path == "Bosh bank / IT departamenti / SI boshqarmasi / SI bo'limi"
    assert edo.login_bodies == [
        {"_token": ["tok-1"], "username": ["robot"], "password": [PASSWORD]}
    ]
    assert edo.calls[-1] == "GET /logout"


async def test_rejected_login_not_retried(edo: FakeEdo) -> None:
    edo.accept = False
    with pytest.raises(EdoAuthError):
        await sync_module.fetch_tree(SETTINGS)
    assert edo.count("POST /login") == 1
    assert edo.count("GET /logout") == 1


async def test_login_rejected_without_login_redirect(edo: FakeEdo) -> None:
    """EDO rad etib boshqa sahifaga yo'naltirsa ham ikkinchi marta kirilmaydi."""
    edo.accept = False

    def override(request: httpx.Request) -> httpx.Response | None:
        if request.method == "POST" and request.url.path == "/login":
            return httpx.Response(302, headers={"location": "https://edo.test/"})
        return None

    edo.override = override
    with pytest.raises(EdoAuthError):
        await sync_module.fetch_tree(SETTINGS)
    assert edo.count("POST /login") == 1


async def test_login_network_error_not_retried(edo: FakeEdo) -> None:
    def override(request: httpx.Request) -> httpx.Response | None:
        if request.method == "POST" and request.url.path == "/login":
            raise httpx.ReadTimeout("t", request=request)
        return None

    edo.override = override
    with pytest.raises(EdoError) as err:
        await sync_module.fetch_tree(SETTINGS)
    assert edo.count("POST /login") == 1
    assert err.value.__cause__ is None
    assert edo.calls[-1] == "GET /logout"


async def test_expired_session_relogins_once(edo: FakeEdo) -> None:
    def override(request: httpx.Request) -> httpx.Response | None:
        if request.url.path == "/tree/3" and edo.count("GET /tree/3") == 1:
            return httpx.Response(401, json={})
        return None

    edo.override = override
    assert len(await sync_module.fetch_tree(SETTINGS)) == 5
    assert edo.count("POST /login") == 2


async def test_session_expired_twice_stops(edo: FakeEdo) -> None:
    edo.override = lambda r: (
        httpx.Response(419) if r.url.path == "/tree/3" else None
    )
    with pytest.raises(EdoError, match="qayta uzildi"):
        await sync_module.fetch_tree(SETTINGS)
    assert edo.count("POST /login") == 2
    assert edo.calls[-1] == "GET /logout"


async def test_get_retried_three_times_then_logout(edo: FakeEdo) -> None:
    edo.override = lambda r: httpx.Response(503) if r.url.path == "/tree/2" else None
    with pytest.raises(EdoError, match="HTTP 503"):
        await sync_module.fetch_tree(SETTINGS)
    assert edo.count("GET /tree/2") == 3
    assert edo.calls[-1] == "GET /logout"


async def test_foreign_redirect_refused(edo: FakeEdo) -> None:
    edo.override = lambda r: (
        httpx.Response(302, headers={"location": "https://evil.test/x"})
        if r.url.path == "/tree/1"
        else None
    )
    with pytest.raises(EdoError, match="boshqa saytga"):
        await sync_module.fetch_tree(SETTINGS)


async def test_logout_falls_back_to_post(edo: FakeEdo) -> None:
    edo.override = lambda r: (
        httpx.Response(405) if r.url.path == "/logout" and r.method == "GET" else None
    )
    await sync_module.fetch_tree(SETTINGS)
    assert edo.calls[-1] == "POST /logout"


async def test_secrets_not_logged(
    edo: FakeEdo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    edo.override = lambda r: httpx.Response(503) if r.url.path == "/tree/2" else None
    with pytest.raises(EdoError):
        await sync_module.fetch_tree(SETTINGS)
    for secret in (PASSWORD, "tok-1", "tok-2", "Aliyev"):
        assert secret not in caplog.text
    assert PASSWORD not in repr(SETTINGS)


async def test_pauses_between_requests() -> None:
    fake = FakeEdo()
    pauses: list[float] = []

    async def record(seconds: float) -> None:
        pauses.append(seconds)

    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        client = EdoClient(SETTINGS, http, sleep=record)
        await client.login()
        await crawl(client)
    assert len(pauses) == len(fake.calls)
    assert all(0.5 <= p <= 1.0 for p in pauses)


def test_node_path_must_have_placeholder() -> None:
    with pytest.raises(ValidationError):
        EdoSyncConfig(EDO_TREE_NODE_PATH="/tree/5")
    assert not EdoSyncConfig().configured
    assert EdoSyncConfig().EDO_TREE_NODE_PATH == "/departments/children/{id}"
    assert SETTINGS.configured


# --- Bazaga yozish -----------------------------------------------------------
class _Rows:
    def __init__(self, rows: list[EdoDepartment]) -> None:
        self._rows = rows

    def all(self) -> list[EdoDepartment]:
        return list(self._rows)


class FakeSession:
    def __init__(self, rows: list[EdoDepartment] | None = None) -> None:
        self.rows = rows or []

    async def scalars(self, _: Any) -> _Rows:
        return _Rows(self.rows)

    def add(self, row: EdoDepartment) -> None:
        self.rows.append(row)

    async def flush(self) -> None:
        return None


NOW = datetime(2026, 12, 1, tzinfo=UTC)
LATER = datetime(2026, 12, 2, tzinfo=UTC)


def _node(edo_id: str, name: str, order: int = 0, parent: str | None = None) -> TreeNode:
    return TreeNode(edo_id, parent, name, 1 if parent else 0, name, order)


async def test_apply_upsert_and_deactivate() -> None:
    session: Any = FakeSession()
    first = [_node("1", "A"), _node("2", "B", 1), _node("3", "C", 2, "2")]
    report = await apply_tree(session, first, NOW)
    assert (report.found, report.created, report.deactivated) == (3, 3, 0)

    second = [_node("2", "B yangi"), _node("1", "A", 1), _node("4", "D", 2)]
    report = await apply_tree(session, second, LATER)
    assert (report.created, report.updated, report.unchanged, report.deactivated) == (
        1, 1, 1, 1,
    )
    rows = {r.edo_id: r for r in session.rows}
    assert len(session.rows) == 4  # dublikat yo'q, o'chirilmagan
    assert not rows["3"].is_active and rows["3"].synced_at == NOW
    assert rows["1"].synced_at == LATER and rows["2"].name == "B yangi"

    # Qaytib paydo bo'lgan tugun yana faol
    report = await apply_tree(session, [*second, _node("3", "C", 3, "2")], LATER)
    assert rows["3"].is_active and report.updated == 1


async def test_apply_refuses_empty_or_shrunk_tree() -> None:
    session: Any = FakeSession()
    await apply_tree(session, [_node(str(i), f"N{i}") for i in range(10)], NOW)
    with pytest.raises(EdoError, match="keskin kamaygan"):
        await apply_tree(session, [_node("1", "N1")], LATER)
    with pytest.raises(EdoError, match="bo'sh"):
        await apply_tree(session, [], LATER, force=True)
    assert all(r.is_active for r in session.rows)
    report = await apply_tree(session, [_node("1", "N1")], LATER, force=True)
    assert report.deactivated == 9


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def exists(self, key: str) -> int:
        return int(key in self.data)

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str, nx: bool = False, ex: int = 0) -> bool:
        if nx and key in self.data:
            return False
        self.data[key] = value
        return True

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


async def test_run_sync_auth_failure_blocks_next_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    async def rejected() -> list[TreeNode]:
        nonlocal attempts
        attempts += 1
        raise EdoAuthError("rad etildi")

    monkeypatch.setattr(sync_module, "fetch_tree", rejected)
    redis: Any = FakeRedis()
    factory: Any = None
    for _ in range(2):
        with pytest.raises(EdoError):
            await run_sync(factory, redis)
    assert attempts == 1
    assert AUTH_BLOCK_KEY in redis.data and RUNNING_KEY not in redis.data
    assert json.loads(redis.data[LAST_KEY])["error"] == "rad etildi"


async def test_run_sync_single_at_a_time() -> None:
    redis: Any = FakeRedis()
    redis.data[RUNNING_KEY] = "boshqa"
    factory: Any = None
    with pytest.raises(EdoError, match="hozir ishlayapti"):
        await run_sync(factory, redis)
    assert redis.data[RUNNING_KEY] == "boshqa"
