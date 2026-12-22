"""The private photo store and upload handling (CAPSTONE_ARCHITECTURE.md section 7).

The store hands out opaque keys, never URLs, and staff pages read photos through an API route that
checks access. Passengers only get a small copy of a photo staff chose to show.
"""

import asyncio
import hashlib
import re
import uuid
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from core.config import get_settings

# The API and the worker start in different folders, so a relative store path means the repo root.
REPO_ROOT = Path(__file__).resolve().parents[5]
PUBLIC_PX = 480
_KEY = re.compile(r"[0-9a-f]{32}\.jpg")
# Pillow refuses images over twice this (60 MP): above a 50 MP phone photo, far below the
# 170 MP a crafted 10 MB PNG can hold. Between 30 and 60 MP it only warns.
Image.MAX_IMAGE_PIXELS = 30_000_000


def prepare_photo(upload: bytes) -> tuple[str, bytes]:
    """Return the upload's sha256 and the photo to store: turned upright, at most
    recovery_photo_max_px on the long side, re-encoded as JPEG, which drops EXIF data and GPS.
    Raises PIL.UnidentifiedImageError for a non-image and DecompressionBombError over 60 MP.
    CPU-bound: call it with asyncio.to_thread from a request."""
    image = ImageOps.exif_transpose(Image.open(BytesIO(upload))).convert("RGB")
    size = get_settings().recovery_photo_max_px
    image.thumbnail((size, size))
    out = BytesIO()
    image.save(out, "JPEG", quality=85)
    return hashlib.sha256(upload).hexdigest(), out.getvalue()


def small_copy(photo: bytes) -> bytes:
    """The size passengers get: enough to recognise an item, too small to read fine print.
    CPU-bound, like prepare_photo."""
    image = Image.open(BytesIO(photo))
    image.thumbnail((PUBLIC_PX, PUBLIC_PX))
    out = BytesIO()
    image.save(out, "JPEG", quality=80)
    return out.getvalue()


def _root() -> Path:
    store = get_settings().recovery_photo_store
    # shortcut: only local files; add an s3:// branch (aioboto3) once the API and worker run on
    # different machines.
    if not store.startswith("file:"):
        raise ValueError(f"Unsupported photo store {store!r}; use file:<path>")
    return REPO_ROOT / store.removeprefix("file:")  # an absolute path replaces REPO_ROOT


def _path(key: str) -> Path:
    if not _KEY.fullmatch(key):  # keys come from the database, but never let one leave the store
        raise ValueError("Not a photo key")
    return _root() / key


async def save_photo(data: bytes) -> str:
    """Store a prepared photo and return its key."""
    key = f"{uuid.uuid4().hex}.jpg"
    path = _path(key)
    await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_bytes, data)
    return key


async def read_photo(key: str) -> bytes:
    return await asyncio.to_thread(_path(key).read_bytes)


async def delete_photo(key: str) -> None:
    """Deleting a photo that is already gone is fine, so the purge job can retry."""
    await asyncio.to_thread(_path(key).unlink, missing_ok=True)
