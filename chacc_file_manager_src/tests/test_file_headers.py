"""How GET /files/{uuid}/content sends each type of file."""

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
def open_file(tmp_path, monkeypatch):
    monkeypatch.setattr(AdapterRegistry, "_adapters", {"local": LocalAdapter(str(tmp_path))})
    (tmp_path / UUID).write_bytes(b"content")
    app = FastAPI()
    app.include_router(router, prefix="/files")
    app.dependency_overrides[get_async_db] = lambda: None

    def _open(content_type, headers=None, filename="name", **params):
        async def get_file(self, file_uuid, db_session):
            return FileRecord(
                uuid=UUID,
                adapter_name="local",
                storage_key=UUID,
                filename=filename,
                content_type=content_type,
                checksum="c",
            )

        monkeypatch.setattr(FileService, "get_file", get_file)
        response = TestClient(app).get(f"/files/{UUID}/content", params=params, headers=headers)
        assert response.content == b"content"
        return response

    return _open


@pytest.mark.parametrize("content_type", ["image/jpeg", "image/png", "image/webp", "image/gif", "IMAGE/PNG"])
def test_photos_open_in_the_browser(open_file, content_type):
    response = open_file(content_type)
    assert response.headers["content-disposition"] == 'inline; filename="name"'
    assert response.headers["content-type"] == content_type
    assert open_file(content_type, download=True).headers["content-disposition"] == 'attachment; filename="name"'


@pytest.mark.parametrize(
    "content_type",
    ["text/html", "image/svg+xml", "application/xhtml+xml", "text/xml", "application/pdf", "text/html; x=image/png", ""],
)
def test_other_types_are_downloads(open_file, content_type):
    assert open_file(content_type).headers["content-disposition"].startswith("attachment;")


@pytest.mark.parametrize("headers, status", [(None, 200), ({"Range": "bytes=0-6"}, 206)])
def test_every_file_has_the_protective_headers(open_file, headers, status):
    for content_type in ("image/png", "text/html"):
        response = open_file(content_type, headers=headers)
        assert response.status_code == status
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-security-policy"] == "default-src 'none'; sandbox"


@pytest.mark.parametrize(
    "filename, sent",
    [
        ("my photo.jpg", 'filename="my photo.jpg"'),
        ("菜单.jpg", "filename=\"__.jpg\"; filename*=UTF-8''%E8%8F%9C%E5%8D%95.jpg"),
        ("café.png", "filename=\"caf_.png\"; filename*=UTF-8''caf%C3%A9.png"),
        ('a"; b\r\n.png', "filename=\"a_; b__.png\"; filename*=UTF-8''a%22%3B%20b%0D%0A.png"),
    ],
)
def test_any_file_name_can_be_sent(open_file, filename, sent):
    assert open_file("image/png", filename=filename).headers["content-disposition"] == f"inline; {sent}"
