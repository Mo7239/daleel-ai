"""Manage knowledge documents from the command line (until the owner dashboard exists).

    python -m scripts.documents import                 # register everything in data/documents/manifest.json
    python -m scripts.documents list
    python -m scripts.documents approve EXT-03 [--version 2]
    python -m scripts.documents reject  EXT-03 --reason "old prices"
    python -m scripts.documents ingest EXT-03          # one approved document → chunks → vectors → live
    python -m scripts.documents ingest --all           # every approved document waiting for ingestion
    python -m scripts.documents reconcile              # remove orphan vectors + list live versions without vectors
    python -m scripts.documents reindex                # rebuild vectors of live versions that have none
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.session import Database
from daleel.rag import wiring
from daleel.services.documents import DocumentRegistry
from daleel.services.ingestion import IngestionService
from daleel.services.leads import ProjectDirectory


async def main(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    clock, projects = SystemClock(settings.app.tz), ProjectDirectory(db, settings.app.project_code)
    registry = DocumentRegistry(db, clock, projects, settings.app.data_dir)
    who = f"cli:{getpass.getuser()}"
    qdrant = None
    try:
        if args.command in ("ingest", "reconcile", "reindex"):
            qdrant = wiring.qdrant_client(settings)
            ingestion = IngestionService(db, clock, projects, settings.app.data_dir, wiring.extractor(settings),
                                         wiring.chunker(settings), wiring.vector_index(settings, qdrant))
        match args.command:
            case "import":
                imp = await registry.import_manifest(settings.app.data_dir / "documents", actor_id=who)
                print(f"✅ data v{imp.data_version}: {imp.created} جديد، {imp.unchanged} موجود قبل كده، "
                      f"{imp.linked_price_lists} قائمة أسعار اتربطت بملفها")
            case "list":
                for v in await registry.list():
                    flag = "RAG" if v.indexed else "—"
                    print(f"{v.code:7} v{v.version_no} {v.label:12} {v.audience.value:8} {flag:4} "
                          f"{v.status.value:17} {v.ingestion_status.value:10} {v.title_ar}")
            case "approve":
                v = await registry.approve(args.code, args.version, actor_id=who)
                print(f"✅ {v.code} v{v.version_no} → {v.status.value}")
            case "reject":
                v = await registry.reject(args.code, args.version, reason=args.reason, actor_id=who)
                print(f"⛔ {v.code} v{v.version_no} → {v.status.value}")
            case "ingest" if args.all:
                for item in await ingestion.ingest_pending(actor_id=who):
                    print(f"❌ {item}" if isinstance(item, str)
                          else f"✅ {item.code} v{item.version_no}: {item.chunks} chunks — live")
            case "ingest":
                if not args.code:
                    print("❌ اكتب كود المستند أو --all")
                    return 1
                rep = await ingestion.ingest(args.code, args.version, actor_id=who)
                old = f" (النسخ {', '.join(map(str, rep.superseded))} بقت expired)" if rep.superseded else ""
                print(f"✅ {rep.code} v{rep.version_no}: {rep.chunks} chunks — live{old}")
            case "reconcile":
                rec = await ingestion.reconcile()
                print(f"✅ اتمسح {rec.removed} vector قديم")
                for item in rec.missing:
                    print(f"⚠️ {item} شغالة بس ملهاش vectors — شغّل: python -m scripts.documents reindex")
            case "reindex":
                done = await ingestion.reindex()
                if not done:
                    print("✅ كل النسخ الشغالة ليها vectors — مفيش حاجة تتعمل")
                for item in done:
                    print(f"❌ {item}" if isinstance(item, str)
                          else f"✅ {item.code} v{item.version_no}: {item.chunks} chunks — اتعملها vectors تاني")
    except DaleelError as exc:
        print(f"❌ {exc.for_operator()}")
        return 1
    finally:
        if qdrant is not None:
            qdrant.close()
        await db.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("import")
    sub.add_parser("list")
    ing = sub.add_parser("ingest")
    ing.add_argument("code", nargs="?")
    ing.add_argument("--version", type=int, default=None)
    ing.add_argument("--all", action="store_true")
    sub.add_parser("reconcile")
    sub.add_parser("reindex")
    for name in ("approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("code")
        p.add_argument("--version", type=int, default=None)
        if name == "reject":
            p.add_argument("--reason", required=True)
    sys.exit(asyncio.run(main(parser.parse_args())))
