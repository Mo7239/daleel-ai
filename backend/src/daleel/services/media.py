"""Unit photos and videos: check them, prepare them once, store them, and turn a stored key into a URL.

    photo bytes ─ check (a real JPG/PNG/WebP, not too big) ─ turn upright, RGB ─ two WebP sizes ─ store
        key  photos/<16 hex of its SHA-256>        files  <key>/card.webp (640 wide), <key>/large.webp (1600 wide)
    video file  ─ check (MP4, size, at most 6 minutes) ─ store as videos/<16 hex>.mp4

The key comes from the file's own content, so adding the same photo twice stores it once, and a key never points
to different content: the files can be cached by browsers "forever". The database keeps keys only
(unit_media.uri); the URL is built here, so moving from this computer's disk to cloud storage later means a new
MediaStore, nothing else.
"""
from __future__ import annotations

import hashlib
import io
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from mutagen import MutagenError
from mutagen.mp4 import MP4
from PIL import Image, ImageOps, UnidentifiedImageError

from daleel.core.config import MediaSettings
from daleel.core.errors import ValidationFailed

PHOTO_FORMATS = {"JPEG", "PNG", "WEBP"}
CARD, LARGE = "card.webp", "large.webp"
_KEY_HEX = 16                                   # 64 bits of SHA-256: no collision among a company's photos


class MediaRejected(ValidationFailed):
    code = "media_rejected"


class MediaStore(Protocol):
    """Where the files live. `key` is a relative path like "photos/ab12.../card.webp"."""

    def save(self, key: str, data: bytes) -> None: ...
    def save_file(self, key: str, source: Path) -> None: ...
    def exists(self, key: str) -> bool: ...
    def url(self, key: str) -> str: ...


class LocalMediaStore:
    """Files under settings.local_dir, served by the API at settings.public_path (the demo; GCS replaces it later)."""

    def __init__(self, settings: MediaSettings) -> None:
        self._root = settings.local_dir
        self._public = settings.public_path.rstrip("/")

    def ensure_root(self) -> Path:
        """Create the folder (and keep it out of git: uploaded files are data, not code)."""
        self._root.mkdir(parents=True, exist_ok=True)
        ignore = self._root / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        return self._root

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root.resolve()):            # "../" in a key must never escape the folder
            raise MediaRejected("اسم الملف مش مظبوط.", key=key)
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".part")
        temp.write_bytes(data)
        os.replace(temp, path)                                        # readers never see half a file

    def save_file(self, key: str, source: Path) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".part")
        with source.open("rb") as src, temp.open("wb") as dst:
            while chunk := src.read(1 << 20):
                dst.write(chunk)
        os.replace(temp, path)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def url(self, key: str) -> str:
        return f"{self._public}/{key}"


# --------------------------------------------------------------------------------------------------------- photos
@dataclass(frozen=True, slots=True)
class PreparedPhoto:
    """Output of prepare_photo: the key to save in unit_media.uri and the two files to store under it."""
    key: str
    card: bytes
    large: bytes
    width: int                                  # of the original (after turning it upright)
    height: int


def prepare_photo(data: bytes, settings: MediaSettings) -> PreparedPhoto:
    """Input: the uploaded file's bytes. Output: the photo in two WebP sizes. Raises MediaRejected for anything that
    is not a real JPG/PNG/WebP photo (the content is checked, not the file name) or is too big."""
    if len(data) > settings.max_image_mb * 1024 * 1024:
        raise MediaRejected(f"الصورة أكبر من {settings.max_image_mb} ميجا.", size=len(data))
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in PHOTO_FORMATS:
                raise MediaRejected("الصور المسموحة JPG أو PNG أو WebP بس.", format=probe.format)
            probe.verify()                                            # a broken / truncated file fails here
        with Image.open(io.BytesIO(data)) as img:
            upright = ImageOps.exif_transpose(img).convert("RGB")     # phone photos: rotate as taken, drop alpha
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise MediaRejected("الملف ده مش صورة سليمة.", error=type(exc).__name__) from exc
    return PreparedPhoto(key=f"photos/{_digest(data)}", card=_webp(upright, settings.card_width, settings),
                         large=_webp(upright, settings.large_width, settings),
                         width=upright.width, height=upright.height)


def store_photo(photo: PreparedPhoto, store: MediaStore) -> None:
    """Save both sizes (skipped when this exact photo is already stored)."""
    for name, data in ((CARD, photo.card), (LARGE, photo.large)):
        if not store.exists(f"{photo.key}/{name}"):
            store.save(f"{photo.key}/{name}", data)


def _webp(img: Image.Image, width: int, settings: MediaSettings) -> bytes:
    """Never upscaled: a small photo stays its size (blurry enlargements look worse than a smaller image)."""
    if img.width > width:
        img = img.resize((width, round(img.height * width / img.width)), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=settings.webp_quality, method=6)
    return out.getvalue()


# --------------------------------------------------------------------------------------------------------- video
@dataclass(frozen=True, slots=True)
class PreparedVideo:
    """Output of prepare_video."""
    key: str
    seconds: float
    size: int


def prepare_video(path: Path, settings: MediaSettings) -> PreparedVideo:
    """Input: a video file on disk. Output: its key and length. Raises MediaRejected unless it is an MP4 of at most
    max_video_mb and max_video_seconds (6 minutes)."""
    size = path.stat().st_size
    if size > settings.max_video_mb * 1024 * 1024:
        raise MediaRejected(f"الفيديو أكبر من {settings.max_video_mb} ميجا.", size=size)
    try:
        seconds = _mp4_seconds(path)
    except (MutagenError, OSError) as exc:
        raise MediaRejected("الفيديو لازم يكون MP4 سليم.", error=type(exc).__name__) from exc
    if seconds <= 0:
        raise MediaRejected("الفيديو لازم يكون MP4 سليم.", seconds=seconds)
    if seconds > settings.max_video_seconds:
        limit = settings.max_video_seconds
        said = f"{limit // 60} دقايق" if limit % 60 == 0 else f"{limit} ثانية"
        raise MediaRejected(f"الفيديو أطول من {said}.", seconds=seconds)
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return PreparedVideo(key=f"videos/{digest.hexdigest()[:_KEY_HEX]}.mp4", seconds=seconds, size=size)


def store_video(video: PreparedVideo, source: Path, store: MediaStore) -> None:
    if not store.exists(video.key):
        store.save_file(video.key, source)


# --------------------------------------------------------------------------------------------------------- URLs
@dataclass(frozen=True, slots=True)
class PhotoUrls:
    card: str                                   # 640 wide: cards, thumbnails
    large: str                                  # 1600 wide: the gallery


def photo_urls(key: str, store: MediaStore) -> PhotoUrls:
    return PhotoUrls(card=store.url(f"{key}/{CARD}"), large=store.url(f"{key}/{LARGE}"))


def _mp4_seconds(path: Path) -> float:
    """The MP4's length in seconds (mutagen reads the file's header only, no decoding; it ships no type hints)."""
    info = MP4(path).info                                             # type: ignore[no-untyped-call]
    return float(getattr(info, "length", 0.0))


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:_KEY_HEX]
