"""Give every unit the demo photos and video (until staff upload real ones from their dashboard).

    python -m scripts.attach_demo_media                     (from D:\\daleel\\data\\demo_media)
    python -m scripts.attach_demo_media --dir D:\\photos

The folder: up to 6 photos (JPG / PNG / WebP) and at most one .mp4. Photos are used in file-name order, so the
first one (e.g. 01.jpg) is every card's cover. Each photo is resized ONCE into two WebP files and stored once;
every unit points to the same files. Running it again replaces the units' media with the folder's current content.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from daleel.core.config import BACKEND_DIR, MediaSettings, get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.models import Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.repositories.media import MediaRepository
from daleel.services.media import (
    LocalMediaStore,
    MediaRejected,
    prepare_photo,
    prepare_video,
    store_photo,
    store_video,
)

DEFAULT_DIR = BACKEND_DIR.parent / "data" / "demo_media"
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


@dataclass(frozen=True, slots=True)
class Stored:
    """Output of store_folder: the keys to give every unit."""
    photo_keys: list[str]
    video_key: str | None


def store_folder(folder: Path, settings: MediaSettings) -> Stored | None:
    """Input: the demo folder. Output: the stored keys, or None (the reason is printed). Files only, no database."""
    if not folder.is_dir():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ".gitignore").write_text("*\n", encoding="utf-8")          # demo photos are data, not code
        print(f"عملت الفولدر {folder}\nحط فيه الصور (لحد {settings.max_photos}) والفيديو، وشغّل الأمر تاني.")
        return None
    photos = sorted(p for p in folder.iterdir() if p.suffix.lower() in PHOTO_SUFFIXES)
    videos = sorted(p for p in folder.iterdir() if p.suffix.lower() == ".mp4")
    if not photos:
        print(f"مفيش صور في {folder} (JPG أو PNG أو WebP).")
        return None
    if len(photos) > settings.max_photos:
        print(f"فيه {len(photos)} صورة، هاخد أول {settings.max_photos} بس بترتيب الأسماء.")
        photos = photos[:settings.max_photos]
    if len(videos) > 1:
        print(f"فيه {len(videos)} فيديو، هاخد الأول بس: {videos[0].name}")

    store = LocalMediaStore(settings)
    store.ensure_root()
    keys: list[str] = []
    current = photos[0]                                  # the file being processed (named if it is rejected)
    try:
        for i, path in enumerate(photos, 1):
            current = path
            photo = prepare_photo(path.read_bytes(), settings)
            store_photo(photo, store)
            keys.append(photo.key)
            cover = "  <- الغلاف" if i == 1 else ""
            print(f"صورة {i}: {path.name}  {photo.width}x{photo.height}  ->  كارت {len(photo.card) // 1024}KB، "
                  f"معرض {len(photo.large) // 1024}KB{cover}")
        video_key = None
        if videos:
            current = videos[0]
            video = prepare_video(current, settings)
            store_video(video, current, store)
            video_key = video.key
            print(f"فيديو: {current.name}  {int(video.seconds) // 60}:{int(video.seconds) % 60:02d} دقيقة، "
                  f"{video.size // (1024 * 1024)}MB")
    except MediaRejected as exc:
        print(f"اترفض {current.name}: {exc.message_ar}")
        return None
    return Stored(keys, video_key)


async def attach(db: Database, stored: Stored) -> tuple[int, int]:
    """Every unit (sold ones too: an old chat card still opens their page) gets the stored media.
    Output: (units, unit_media rows)."""
    async with UnitOfWork(db) as uow:
        unit_ids = list(await uow.session.scalars(select(Unit.id)))
        rows = await MediaRepository(uow.session).replace(unit_ids, stored.photo_keys, stored.video_key)
        await uow.commit()
    return len(unit_ids), rows


async def main(folder: Path) -> int:
    settings = get_settings()
    configure_logging(settings)
    stored = await asyncio.to_thread(store_folder, folder, settings.media)   # resizing photos is CPU work
    if stored is None:
        return 1
    db = Database(settings.db)
    try:
        units, rows = await attach(db, stored)
    except DaleelError as exc:
        print(f"مقدرتش أحفظ في الداتابيز: {exc.for_operator()}")
        return 1
    finally:
        await db.dispose()
    video = " وفيديو" if stored.video_key else ""
    photos = f"{len(stored.photo_keys)} {'صورة' if len(stored.photo_keys) == 1 else 'صور'}"
    print(f"\nتمام: {units} وحدة، كل واحدة فيها {photos}{video} ({rows} سطر في unit_media).\n"
          f"الملفات في {settings.media.local_dir}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    sys.exit(asyncio.run(main(parser.parse_args().dir)))
