"""Removing the temporary folder of a streaming upload."""

import pytest

from chacc_file_manager.chacc_file_manager_src import stream_service
from chacc_file_manager.chacc_file_manager_src.stream_service import cleanup_stream_dir


@pytest.fixture
def temp_dir(tmp_path, monkeypatch):
    path = tmp_path / "streams"
    path.mkdir()
    monkeypatch.setattr(stream_service, "STREAM_TEMP_DIR", path)
    return path


@pytest.mark.asyncio
async def test_removes_the_folder_of_the_upload_only(temp_dir):
    (temp_dir / "one").mkdir()
    (temp_dir / "two").mkdir()

    await cleanup_stream_dir("one")

    assert [path.name for path in temp_dir.iterdir()] == ["two"]


@pytest.mark.asyncio
async def test_finds_the_folder_when_the_id_was_cleaned(temp_dir):
    await stream_service.StreamService(file_service=object()).write_chunk("my upload", 1, _parts(b"x"))
    assert [path.name for path in temp_dir.iterdir()] == ["myupload"]

    await cleanup_stream_dir("my upload")

    assert list(temp_dir.iterdir()) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("stream_id", ["{outside}", "../outside", "one/../../outside", "..", ".", ""])
async def test_leaves_every_other_folder_alone(temp_dir, stream_id):
    outside = temp_dir.parent / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (temp_dir / "one").mkdir()

    await cleanup_stream_dir(stream_id.format(outside=outside))

    assert (outside / "keep.txt").exists()
    assert (temp_dir / "one").exists()


async def _parts(*parts):
    for part in parts:
        yield part
