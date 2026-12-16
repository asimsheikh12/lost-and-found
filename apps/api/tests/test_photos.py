from io import BytesIO

import pytest
from PIL import Image

from core.config import get_settings
from core.lostfound import photos


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setenv("RECOVERY_PHOTO_STORE", f"file:{tmp_path}")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_default_store_is_under_the_repo_root():
    assert (photos.REPO_ROOT / "pnpm-workspace.yaml").exists()


def test_prepare_turns_upright_shrinks_and_drops_exif():
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation: the camera was turned, view rotated 90 degrees
    exif[0x8825] = {2: (28.0, 36.0, 0.0)}  # GPS latitude
    upload = BytesIO()
    Image.new("RGB", (4000, 3000)).save(upload, "JPEG", exif=exif)

    sha, prepared = photos.prepare_photo(upload.getvalue())

    image = Image.open(BytesIO(prepared))
    assert image.size == (1200, 1600)  # upright, long side at the limit
    assert not image.getexif()
    assert len(sha) == 64


def test_prepare_refuses_a_huge_image():
    upload = BytesIO()
    Image.new("1", (8000, 8000)).save(upload, "PNG")  # 64 MP, but a tiny file
    with pytest.raises(Image.DecompressionBombError):
        photos.prepare_photo(upload.getvalue())


async def test_save_read_delete(store):
    key = await photos.save_photo(b"jpeg bytes")
    assert await photos.read_photo(key) == b"jpeg bytes"
    assert (store / key).exists()

    await photos.delete_photo(key)
    await photos.delete_photo(key)  # a retry after the file is gone is fine
    assert not (store / key).exists()


async def test_a_key_cannot_leave_the_store(store):
    with pytest.raises(ValueError):
        await photos.read_photo("../../.env")
