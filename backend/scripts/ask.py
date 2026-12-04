"""Ask the knowledge base a question from the command line — the same search the agent's tool runs.

    python -m scripts.ask "هل مسموح بالحيوانات الأليفة؟"
    python -m scripts.ask "هل مسموح بالحيوانات الأليفة؟" --original "ينفع أجيب الكلب معايا؟"

Prints the status, each passage's score and citation: the way to eyeball real scores before 3.A.4 calibrates
RAG__MIN_SCORE. Uses the real embeddings (one small OpenAI request per question).
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.session import Database
from daleel.domain.knowledge import KnowledgeQuery
from daleel.rag import wiring
from daleel.services.knowledge import KnowledgeService
from daleel.services.leads import ProjectDirectory


async def main(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    qdrant = wiring.qdrant_client(settings)
    try:
        service = KnowledgeService(db, SystemClock(settings.app.tz), ProjectDirectory(db, settings.app.project_code),
                                   wiring.vector_index(settings, qdrant), settings.rag,
                                   reranker=wiring.reranker(settings))
        result = await service.search(KnowledgeQuery(question=args.question, original_text=args.original))
        print(f"status: {result.status.value}")
        for p in result.passages:
            c = p.citation
            print(f"\n[{p.score:.3f}] {c.document} ({c.document_code} v{c.version}) — {c.section or '-'} — ص {c.page}")
            print(p.text[:300] + ("…" if len(p.text) > 300 else ""))
    except DaleelError as exc:
        print(f"❌ {exc.for_operator()}")
        return 1
    finally:
        qdrant.close()
        await db.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("question")
    parser.add_argument("--original", default=None, help="the customer's own words, if different")
    sys.exit(asyncio.run(main(parser.parse_args())))
