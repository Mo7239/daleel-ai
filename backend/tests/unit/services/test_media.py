"""Unit photos and videos (batch 3-a): checked by content, resized once to WebP, stored under a content key."""
from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from daleel.core.config import MediaSettings
from daleel.services.media import (
    LocalMediaStore,
    MediaRejected,
    photo_urls,
    prepare_photo,
    prepare_video,
    store_photo,
)


def jpeg(width: int, height: int, color: tuple[int, int, int] = (200, 150, 100)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, "JPEG", quality=90)
    return out.getvalue()


def size_of(webp: bytes) -> tuple[int, int, str | None]:
    with Image.open(io.BytesIO(webp)) as img:
        return img.width, img.height, img.format


def test_a_big_photo_becomes_a_card_and_a_gallery_size() -> None:
    photo = prepare_photo(jpeg(3000, 2000), MediaSettings())
    assert size_of(photo.card) == (640, 427, "WEBP")
    assert size_of(photo.large) == (1600, 1067, "WEBP")
    assert photo.key.startswith("photos/") and len(photo.key) == len("photos/") + 16
    assert prepare_photo(jpeg(3000, 2000), MediaSettings()).key == photo.key           # same content, same key
    assert prepare_photo(jpeg(3000, 2000, (1, 2, 3)), MediaSettings()).key != photo.key


def test_a_small_photo_is_never_enlarged() -> None:
    photo = prepare_photo(jpeg(500, 300), MediaSettings())
    assert size_of(photo.card)[:2] == (500, 300) and size_of(photo.large)[:2] == (500, 300)


def test_png_with_transparency_is_accepted() -> None:
    out = io.BytesIO()
    Image.new("RGBA", (800, 600), (10, 20, 30, 128)).save(out, "PNG")
    assert size_of(prepare_photo(out.getvalue(), MediaSettings()).card)[:2] == (640, 480)


@pytest.mark.parametrize("data", [b"not an image at all", b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, jpeg(100, 100)[:200]])
def test_anything_that_is_not_a_whole_photo_is_rejected(data: bytes) -> None:
    with pytest.raises(MediaRejected) as err:
        prepare_photo(data, MediaSettings())
    assert err.value.message_ar == "الملف ده مش صورة سليمة."


def test_a_gif_or_an_oversized_photo_is_rejected() -> None:
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    with pytest.raises(MediaRejected, match="JPG أو PNG أو WebP"):
        prepare_photo(gif.getvalue(), MediaSettings())
    with pytest.raises(MediaRejected, match="أكبر من 1 ميجا"):
        prepare_photo(b"x" * (1024 * 1024 + 1), MediaSettings(max_image_mb=1))


def test_the_local_store_saves_once_and_builds_urls(tmp_path: Path) -> None:
    store = LocalMediaStore(MediaSettings(local_dir=tmp_path / "media"))
    root = store.ensure_root()
    assert (root / ".gitignore").read_text(encoding="utf-8") == "*\n"                # never committed
    photo = prepare_photo(jpeg(1200, 800), MediaSettings())
    store_photo(photo, store)
    assert (root / photo.key / "card.webp").read_bytes() == photo.card
    assert photo_urls(photo.key, store).large == f"/media/{photo.key}/large.webp"
    with pytest.raises(MediaRejected):
        store.save("../outside.txt", b"x")                                           # can't escape the folder


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg makes the test videos")
def test_a_video_is_checked_by_its_real_length(tmp_path: Path) -> None:
    def video(seconds: int) -> Path:
        path = tmp_path / f"v{seconds}.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=black:s=64x64:d={seconds}",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
        return path

    ok = prepare_video(video(3), MediaSettings())
    assert round(ok.seconds) == 3 and ok.key.startswith("videos/") and ok.key.endswith(".mp4")
    with pytest.raises(MediaRejected, match="أطول من 10 ثانية"):
        prepare_video(video(12), MediaSettings(max_video_seconds=10))
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"this is not a video")
    with pytest.raises(MediaRejected, match="MP4 سليم"):
        prepare_video(fake, MediaSettings())
