"""Who may call the file manager's HTTP routes."""

import asyncio

import pytest
from fastapi import FastAPI, HTTPException

from .. import context_factory
from ..context_factory import get_async_db
from ..main import setup_plugin
from ..routes import router
from .conftest import FakeContext

FILE = "/files/11111111-1111-1111-1111-111111111111"
MANAGEMENT_ROUTES = [
    ("POST", "/files/"),
    ("DELETE", FILE),
    ("POST", "/files/stream-upload"),
    ("GET", "/files/stream/session-1"),
    ("GET", "/files/adapters"),
    ("GET", "/files/adapters/local"),
    ("GET", "/files/module-mappings"),
    ("POST", "/files/module-mappings"),
    ("DELETE", "/files/module-mappings/menu"),
]
PUBLIC_PATHS = {"/{uuid}/content", "/health"}
TOKENS = {"admin": ["FILES_MANAGE"], "stranger": []}


class FakePrivilegeService:
    def __init__(self):
        self.ensured = []

    async def ensure(self, privileges):
        self.ensured.extend(privileges)


async def fake_get_current_user(credentials):
    if credentials is None or credentials.credentials not in TOKENS:
        return None
    return {"token": credentials.credentials}


async def fake_has_privileges(credentials, privilege_names, *, require_all=False):
    user = await fake_get_current_user(credentials)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if not set(privilege_names) & set(TOKENS[user["token"]]):
        raise HTTPException(status_code=403, detail="Missing required privilege(s)")
    return user


AUTH_SERVICES = {
    "get_current_user": fake_get_current_user,
    "has_privileges": fake_has_privileges,
}


class NoRows:
    def scalar_one_or_none(self):
        return None

    def scalars(self):
        return self

    def all(self):
        return []


class EmptyDatabase:
    async def execute(self, *args, **kwargs):
        return NoRows()


@pytest.fixture
def client_for(monkeypatch):
    from fastapi.testclient import TestClient

    def build(context):
        monkeypatch.setattr(context_factory, "_module_context", context)
        app = FastAPI()
        app.include_router(router, prefix="/files")
        app.dependency_overrides[get_async_db] = lambda: EmptyDatabase()
        return TestClient(app, raise_server_exceptions=False)

    return build


def call(client, method, path, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.request(method, path, headers=headers)


def test_every_route_that_is_not_public_is_listed_here():
    declared = [
        (method, route.path)
        for route in router.routes
        if getattr(route, "path", None) not in PUBLIC_PATHS | {None}
        for method in route.methods
    ]

    assert len(declared) == len(MANAGEMENT_ROUTES)


@pytest.mark.parametrize("method,path", MANAGEMENT_ROUTES)
def test_caller_who_is_not_signed_in_gets_401(client_for, method, path):
    assert call(client_for(FakeContext(AUTH_SERVICES)), method, path).status_code == 401


@pytest.mark.parametrize("method,path", MANAGEMENT_ROUTES)
def test_user_without_the_privilege_gets_403(client_for, method, path):
    client = client_for(FakeContext(AUTH_SERVICES))

    assert call(client, method, path, token="stranger").status_code == 403


@pytest.mark.parametrize("method,path", MANAGEMENT_ROUTES)
def test_user_with_the_privilege_reaches_the_route(client_for, method, path):
    client = client_for(FakeContext(AUTH_SERVICES))

    assert call(client, method, path, token="admin").status_code not in (401, 403)


def test_opening_a_file_needs_no_sign_in(client_for, monkeypatch):
    from ..adapters.base import AdapterRegistry
    from ..models import FileRecord
    from ..service import FileService

    class MemoryAdapter:
        async def get_size(self, storage_key):
            return 5

        async def read_stream(self, storage_key, start=None, end=None):
            yield b"photo"

    async def get_file(self, file_uuid, db_session):
        return FileRecord(
            adapter_name="memory",
            storage_key="key",
            filename="a.png",
            content_type="image/png",
            checksum="abc",
        )

    monkeypatch.setattr(FileService, "get_file", get_file)
    monkeypatch.setattr(AdapterRegistry, "get", lambda name: MemoryAdapter())

    response = call(client_for(FakeContext(AUTH_SERVICES)), "GET", f"{FILE}/content")

    assert response.status_code == 200
    assert response.content == b"photo"


def test_routes_stay_open_when_authentication_is_not_installed(client_for):
    assert call(client_for(FakeContext()), "GET", "/files/module-mappings").status_code == 200


@pytest.mark.parametrize("context", [FakeContext({"get_current_user": fake_get_current_user}), None])
def test_routes_are_closed_when_privileges_cannot_be_checked(client_for, context):
    client = client_for(context)

    assert call(client, "GET", "/files/module-mappings", token="admin").status_code == 500


@pytest.fixture
def run_setup(monkeypatch, tmp_path):
    from .. import stream_service
    from ..adapters.base import AdapterRegistry

    monkeypatch.setattr(context_factory, "_module_context", None)
    monkeypatch.setattr(stream_service, "startup_cleanup_orphaned_streams", lambda: None)
    monkeypatch.setattr(AdapterRegistry, "register", lambda *args, **kwargs: None)
    routes = list(router.routes)

    def run(services=None):
        context = FakeContext(services, {"STORAGE_DIR": str(tmp_path)})
        return context, asyncio.run(setup_plugin(context))

    yield run
    router.routes[:] = routes


def test_setup_registers_the_privilege(run_setup):
    privilege_service = FakePrivilegeService()

    run_setup({"privilege_service": privilege_service})

    assert [name for name, _, _ in privilege_service.ensured] == ["FILES_MANAGE"]


def test_setup_works_without_authentication(run_setup):
    context, result = run_setup()

    assert result is router
    assert context.get_service("file_service") is not None
