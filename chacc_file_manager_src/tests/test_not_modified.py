"""GET /files/{uuid}/content when the browser already has the file."""

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from ..adapters.base import AdapterRegistry
from ..adapters.local import LocalAdapter
from ..context_factory import get_async_db
from ..models import FileRecord
from ..routes import router
from ..service import FileService

UUID = "5f8d6800-cfeb-432d-bcdf-ee29cb21bdf6"


@pytest.fixture
def stored_file(tmp_path, monkeypatch):
    path = tmp_path / UUID
    path.write_bytes(b"content")
    monkeypatch.setattr(AdapterRegistry, "_adapters", {"local": LocalAdapter(str(tmp_path))})
    return path


@pytest.fixture
def open_file(stored_file, monkeypatch):
    app = FastAPI()
    app.include_router(router, prefix="/files")
    app.dependency_overrides[get_async_db] = lambda: None

    def _open(checksum="abc", **headers):
        async def get_file(self, file_uuid, db_session):
            return FileRecord(
                uuid=UUID,
                adapter_name="local",
                storage_key=UUID,
                filename="photo.png",
                content_type="image/png",
                checksum=checksum,
            )

        monkeypatch.setattr(FileService, "get_file", get_file)
        return TestClient(app).get(
            f"/files/{UUID}/content", headers={name.replace("_", "-"): value for name, value in headers.items()}
        )

    return _open


def test_a_file_the_browser_already_has_is_not_sent_again(open_file):
    first = open_file()
    assert (first.status_code, first.content) == (200, b"content")

    again = open_file(if_none_match=first.headers["etag"])
    assert (again.status_code, again.content) == (304, b"")
    assert again.headers["etag"] == first.headers["etag"]
    assert again.headers["cache-control"] == first.headers["cache-control"]
    assert "content-type" not in again.headers


@pytest.mark.parametrize("sent", ['W/"abc"', '"old", "abc"', '"old",W/"abc"', "*"])
def test_other_ways_to_name_the_same_file(open_file, sent):
    assert open_file(if_none_match=sent).status_code == 304


@pytest.mark.parametrize("sent", ['"old"', "abc", '"ab"', ""])
def test_another_etag_gets_the_file(open_file, sent):
    response = open_file(if_none_match=sent)
    assert (response.status_code, response.content) == (200, b"content")


def test_the_etag_goes_before_a_range(open_file):
    assert open_file(if_none_match='"abc"', range="bytes=0-2").status_code == 304
    assert open_file(if_none_match='"old"', range="bytes=0-2").status_code == 206


def test_a_file_that_is_gone_is_404(open_file, stored_file):
    stored_file.unlink()
    assert open_file(if_none_match='"abc"').status_code == 404
