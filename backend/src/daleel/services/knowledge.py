"""KnowledgeService — answers a customer question from APPROVED documents only, or says there is no source.

Every search is inside ONE project's documents (the main project when none is named): projects have different
policies (a deposit, a refund window, pets), so a passage of another project must never answer. Two locks:
  * lock 1 (recall): the vector search looks only in the project's servable versions, so other projects'
    passages never take the places of its own;
  * lock 2 (safety): every hit is checked again in MySQL against the project (step 3), whatever the vectors say.

Pipeline for one `search`:
  0. the project's servable versions (MySQL); none → no_source without calling the embedding API
  1. the distinct query texts (clear question + the customer's own words) → ONE embedding request
  2. each text → top `retrieve_k` from the vector store (external audience, those versions only), in parallel
  3. authority check in MySQL: keep only chunks of ACTIVE, unexpired, EXTERNAL documents OF THIS PROJECT; text
     comes from MySQL
  4. the answer gate: the best servable cosine (`best_live`) under `min_score` → no_source. It decides only
     WHETHER to answer: once a search passes, no passage is dropped for its own cosine (a rule's exception or a
     second fee often scores lower than the main hit; the reranker judges relevance, not the threshold)
  5. order the servable candidates (`rank_candidates`): by best cosine (max) or by reciprocal rank fusion (rrf).
     The fusion only ORDERS: the score shown and gated is always the cosine (it has a fixed meaning).
  6. small-to-big: search on the small pieces, answer with the section a piece came from
     (a rule never arrives without its exception). Per section, one CONTIGUOUS block grows from the best piece
     until `section_max_tokens`: the whole section when it fits, otherwise towards the other hits, else forwards.
     Blocks never overlap, so no piece is ever sent twice.
  7. optional rerank: an LLM grades the first `rerank_pool` passages 0-3; best grades first (ties keep the fused
     order), those under `rerank_min_relevance` dropped, `return_k` returned. Failure → the fused order.
The vector store only suggests; MySQL decides. A stale vector can never reach a customer.

`search` is what the agent's tool calls. `retrieve` is the same search plus `best_live` — the number step 4
compares with `min_score` — for the evaluation, which must judge thresholds exactly as production applies them.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from daleel.core.clock import Clock
from daleel.core.config import Fusion, RagSettings
from daleel.core.logging import get_logger
from daleel.db.session import Database
from daleel.domain.knowledge import Citation, KnowledgeQuery, KnowledgeResult, KnowledgeStatus, Passage
from daleel.rag.index import Hit, VectorIndex
from daleel.rag.rerank import Reranker, apply_relevance
from daleel.repositories.chunks import ChunkRepository, LiveChunk
from daleel.services.leads import ProjectDirectory

log = get_logger(__name__)

_SCORE_DIGITS = 6                # ranking precision: equal at 6 decimals = a tie, broken by document order
_RRF_DIGITS = 12                 # RRF sums of the same ranks in another order must compare equal
_MIN_OVERLAP_CHARS = 10          # shorter "overlaps" are coincidence (a shared word), not the splitter's repeat


def rank_candidates(hit_lists: Sequence[Sequence[Hit]], live: Mapping[uuid.UUID, LiveChunk], fusion: Fusion,
                    rrf_k: int) -> list[tuple[LiveChunk, float]]:
    """Merge the hit lists of the query texts into ONE order, best first: (chunk, its best cosine).

    Only servable (`live`) hits take part, so a stale hit never holds a rank.
      max  sort by the best cosine any text reached
      rrf  sort by  Σ 1 / (rrf_k + rank in each list)  — a chunk both texts found rises, and each text's best
           hit gets a place even when the other text's scores run higher. Ties → best cosine.
    With a single text both give the same order. Remaining ties → document order (reproducible runs).
    """
    best: dict[uuid.UUID, float] = {}
    fused: dict[uuid.UUID, float] = {}
    for hits in hit_lists:
        rank = 0
        for hit in hits:
            if hit.chunk_id not in live:
                continue
            score = round(hit.score, _SCORE_DIGITS)     # Qdrant scores carry float32 noise (~1e-7) from call
                                                        # to call, which would flip ties between runs
            rank += 1
            best[hit.chunk_id] = max(score, best.get(hit.chunk_id, -1.0))
            fused[hit.chunk_id] = fused.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + rank)

    def order(cid: uuid.UUID) -> tuple[float, float, str, int]:
        primary = round(fused[cid], _RRF_DIGITS) if fusion is Fusion.RRF else best[cid]
        return -primary, -best[cid], live[cid].document_code, live[cid].ordinal

    return [(live[cid], best[cid]) for cid in sorted(best, key=order)]


def stitch(pieces: list[str]) -> str:
    """Join consecutive pieces of one section, writing the text the splitter repeated (the overlap) only once."""
    out = pieces[0]
    for nxt in pieces[1:]:
        k = next((k for k in range(min(len(out), len(nxt)), _MIN_OVERLAP_CHARS - 1, -1) if out.endswith(nxt[:k])), 0)
        out = out + nxt[k:] if k else f"{out}\n{nxt}"
    return out


@dataclass(frozen=True, slots=True)
class Retrieval:
    """Output of `retrieve`: the result the agent gets, plus what only the evaluation needs."""
    result: KnowledgeResult
    best_live: float | None     # best cosine of a servable candidate (None = none): no_source ⇔ below min_score


@dataclass(frozen=True, slots=True)
class _Span:
    """What one passage covers: a run of consecutive pieces of one section."""
    pieces: tuple[LiveChunk, ...]
    score: float


def grow_block(run: Sequence[LiveChunk], scores: Mapping[uuid.UUID, float], seed: int, max_tokens: int,
               taken: Collection[int] = ()) -> tuple[int, int]:
    """Grow a contiguous block of `run` (the pieces of one section, in order) from index `seed`, one neighbour at
    a time, while it fits in `max_tokens`. Returns (first, last) indices, inclusive.

    Which neighbour is added next:
      1. a neighbour that is itself a search hit (the higher score wins)
      2. else the side where another hit is still waiting outside the block
      3. else the text that comes AFTER (consequences and exceptions follow the rule they qualify)
    `taken` = indices already sent in another block: never crossed, so two blocks never share a piece.
    A section that fits entirely is therefore returned whole.
    """
    lo = hi = seed
    size = run[seed].token_count

    def waiting(side: range) -> bool:
        return any(run[i].id in scores and i not in taken for i in side)

    while True:
        options = [i for i in (lo - 1, hi + 1)
                   if 0 <= i < len(run) and i not in taken and size + run[i].token_count <= max_tokens]
        if not options:
            return lo, hi
        nxt = max(options, key=lambda i: (scores.get(run[i].id, -1.0),
                                          waiting(range(i)) if i < lo else waiting(range(i + 1, len(run))),
                                          i > hi))
        size += run[nxt].token_count
        lo, hi = min(lo, nxt), max(hi, nxt)


class KnowledgeService:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory, index: VectorIndex,
                 settings: RagSettings, reranker: Reranker | None = None) -> None:
        self._db, self._clock, self._projects, self._index, self._s = db, clock, projects, index, settings
        self._reranker = reranker                         # None = no rerank (wiring decides from RAG__RERANK)

    async def embed(self, query: KnowledgeQuery) -> list[list[float]]:
        """The query texts' vectors — once, when the same question is asked in several projects."""
        return await self._index.embed_queries(query.texts())

    async def search(self, query: KnowledgeQuery, project: str | None = None,
                     vectors: list[list[float]] | None = None) -> KnowledgeResult:
        """The agent's search in ONE project's documents (`project` = its code; None = the main project):
        approved passages with citations, or no_source. `vectors`: from `embed`, to skip embedding again."""
        return (await self.retrieve(query, project, vectors)).result

    async def retrieve(self, query: KnowledgeQuery, project: str | None = None,
                       vectors: list[list[float]] | None = None) -> Retrieval:
        """`search` plus `best_live`, for the evaluation (never sent to the agent)."""
        started = time.perf_counter()
        project_id = await self._projects.project_id(project)
        today = self._clock.today_local()
        async with self._db.session() as s:
            versions = await ChunkRepository(s).servable_versions(project_id, today)
        if not versions:                                      # nothing approved in this project: nothing to embed
            log.info("knowledge_search", project=project, versions=0, returned=0)
            return Retrieval(KnowledgeResult(status=KnowledgeStatus.NO_SOURCE), None)
        texts = query.texts()
        if vectors is None:
            vectors = await self._index.embed_queries(texts)
        hit_lists = await asyncio.gather(*(self._index.search_by_vector(v, self._s.retrieve_k, versions=versions)
                                           for v in vectors))
        candidates = {hit.chunk_id for hits in hit_lists for hit in hits}

        async with self._db.session() as s:
            repo = ChunkRepository(s)
            live = await repo.live_external(project_id, list(candidates), today)
            best_live = max((round(hit.score, _SCORE_DIGITS) for hits in hit_lists for hit in hits
                             if hit.chunk_id in live), default=None)      # the same rounding rank_candidates uses
            answer = best_live is not None and best_live >= self._s.min_score            # step 4: the gate
            ranked = rank_candidates(hit_lists, live, self._s.fusion, self._s.rrf_k) if answer else []
            runs = await repo.section_runs([c for c, _ in ranked]) if ranked else {}
        pool = self._s.rerank_pool if self._reranker is not None else self._s.return_k
        spans = self._spans(ranked, runs, pool)
        passages = [self._passage(sp) for sp in spans]
        grades = None
        if self._reranker is not None and passages:
            grades = await self._reranker.relevance(texts, passages)
            passages = apply_relevance(passages, grades, self._s.return_k, self._s.rerank_min_relevance)

        best_candidate = max((hit.score for hits in hit_lists for hit in hits), default=None)
        log.info("knowledge_search", project=project, queries=len(texts), fusion=self._s.fusion.value,
                 candidates=len(candidates),
                 not_live=len(candidates) - len(live), passed=len(ranked), graded=grades, returned=len(passages),
                 top_score=round(passages[0].score, 3) if passages else None,
                 best_live=round(best_live, 3) if best_live is not None else None,
                 best_candidate=round(best_candidate, 3) if best_candidate is not None else None,
                 ms=round((time.perf_counter() - started) * 1000))
        if not passages:
            return Retrieval(KnowledgeResult(status=KnowledgeStatus.NO_SOURCE), best_live)
        return Retrieval(KnowledgeResult(status=KnowledgeStatus.FOUND, passages=tuple(passages)), best_live)

    def _spans(self, ranked: list[tuple[LiveChunk, float]], runs: dict[uuid.UUID, list[LiveChunk]],
               limit: int) -> list[_Span]:
        """In ranked order: each hit seeds a block in its section, unless an earlier block already holds it.
        Stops at `limit` passages (return_k, or the rerank pool)."""
        scores = {chunk.id: score for chunk, score in ranked}
        taken: dict[tuple[uuid.UUID, int], set[int]] = {}       # (version, section's first ordinal) → used indices
        spans: list[_Span] = []
        for chunk, score in ranked:
            run = runs.get(chunk.id, [chunk])
            used = taken.setdefault((chunk.version_id, run[0].ordinal), set())
            seed = next(i for i, p in enumerate(run) if p.id == chunk.id)
            if seed in used:
                continue                                    # already inside an earlier hit's block
            lo, hi = grow_block(run, scores, seed, self._s.section_max_tokens, used)
            used.update(range(lo, hi + 1))
            spans.append(_Span(tuple(run[lo:hi + 1]), score))
            if len(spans) == limit:
                break
        return spans

    @staticmethod
    def _passage(span: _Span) -> Passage:
        first = span.pieces[0]
        return Passage(text=stitch([p.text for p in span.pieces]), score=round(span.score, 4),
                       citation=Citation(document=first.document_title, document_code=first.document_code,
                                         section=first.section_ar, page=first.page, version=first.version_label))
