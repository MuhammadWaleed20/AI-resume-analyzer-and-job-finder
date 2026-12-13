"""Background search pipeline with progress streaming, cancellation, deduplication, and scoring."""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any

from src.database import Database
from src.dedupe import deduplicate_jobs
from src.llm import create_llm_provider
from src.models import CandidateProfile, SourceStatus
from src.scoring import score_and_split_jobs
from src.sources.base import SearchRequest
from src.sources.registry import run_sources

logger = logging.getLogger(__name__)


class RunManager:
    """Manages active SSE queues and background search threads cleanly."""

    def __init__(self, db: Database, max_concurrent_runs: int = 8) -> None:
        self.db = db
        self._queues: dict[str, queue.Queue[tuple[str, dict[str, Any]] | None]] = {}
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(max_concurrent_runs)
        self._done_at: dict[str, float] = {}

    def get_queue(self, run_id: str) -> queue.Queue[tuple[str, dict[str, Any]] | None] | None:
        with self._lock:
            return self._queues.get(run_id)

    def _release(self, run_id: str, q: queue.Queue) -> None:
        q.put(None)
        with self._lock:
            self._done_at[run_id] = time.time()

    def reap_finished(self, ttl_seconds: int = 300) -> None:
        """Drop finished queues after their TTL so a reconnecting client can still drain them."""
        now = time.time()
        with self._lock:
            for run_id, done_at in list(self._done_at.items()):
                if now - done_at > ttl_seconds:
                    self._queues.pop(run_id, None)
                    self._done_at.pop(run_id, None)

    def start_search(
        self,
        run_id: str,
        user_id: str,
        profile: CandidateProfile,
        sources: list[str],
        work_type: str = "",
        date_posted: str = "week",
        limit: int = 12,
        min_match: int = 65,
        custom_boards: dict[str, list[str]] | None = None,
    ) -> None:
        q: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()
        with self._lock:
            self._queues[run_id] = q

        self.db.update_run(
            run_id,
            user_id,
            status="running",
            progress="Starting multi-source search...",
            profile=profile.model_dump(),
            cancelled=0,
        )

        def emit(event: str, payload: dict[str, Any]) -> None:
            q.put((event, payload))

        def worker() -> None:
            with self._slots:
                try:
                    queries = [q_str.strip() for q_str in (profile.search_queries or profile.target_roles) if q_str.strip()]
                    if not queries:
                        queries = [profile.field or "Specialist"]
                    locations = [loc.strip() for loc in (profile.target_locations or [profile.location]) if loc.strip()]

                    emit("status", {"text": f"Searching {len(sources)} sources with {len(queries)} queries..."})

                    req = SearchRequest(
                        queries=queries[:3],
                        locations=locations[:3],
                        work_type=work_type,
                        date_posted=date_posted,
                        experience_level=profile.experience_level,
                        limit=limit,
                        custom_boards=custom_boards or {},
                    )

                    def on_src(st: SourceStatus) -> None:
                        emit("source_status", st.model_dump())

                    raw_jobs, statuses = run_sources(sources, req, db=self.db, on_source_done=on_src)

                    if self.db.is_cancelled(run_id):
                        self.db.update_run(run_id, user_id, status="cancelled", progress="Search cancelled by user.")
                        emit("cancelled", {"message": "Search cancelled."})
                        return

                    unique_jobs = deduplicate_jobs(raw_jobs)
                    emit(
                        "status",
                        {"text": f"Fetched {len(raw_jobs)} postings ({len(unique_jobs)} unique after deduplication). Scoring..."},
                    )

                    provider = create_llm_provider(db=self.db)
                    try:
                        primary, other, shortlist_method = score_and_split_jobs(
                            jobs=unique_jobs,
                            profile=profile,
                            provider=provider,
                            min_match=min_match,
                        )
                        usage = provider.usage.to_dict()
                    except Exception as exc:
                        logger.warning("LLM provider unavailable during scoring (%s); using honest keyword fallback.", exc)
                        primary, other, shortlist_method = score_and_split_jobs(
                            jobs=unique_jobs,
                            profile=profile,
                            provider=None,
                            min_match=min_match,
                        )
                        usage = {"note": f"Keyword fallback used ({exc})"}

                    if self.db.is_cancelled(run_id):
                        self.db.update_run(run_id, user_id, status="cancelled", progress="Search cancelled by user.")
                        emit("cancelled", {"message": "Search cancelled."})
                        return

                    primary_dump = [r.model_dump() for r in primary]
                    other_dump = [r.model_dump() for r in other]
                    sources_dump = [s.model_dump() for s in statuses]

                    self.db.update_run(
                        run_id,
                        user_id,
                        status="completed",
                        progress=f"Done: {len(primary)} top matches, {len(other)} other possibilities.",
                        primary_jobs=primary_dump,
                        other_jobs=other_dump,
                        sources=sources_dump,
                        token_usage={**usage, "shortlist_method": shortlist_method},
                    )

                    emit(
                        "results",
                        {
                            "primary_jobs": primary_dump,
                            "other_jobs": other_dump,
                            "sources": sources_dump,
                            "token_usage": {**usage, "shortlist_method": shortlist_method},
                        },
                    )
                    emit("done", {"primary_count": len(primary), "other_count": len(other)})
                except Exception as exc:
                    logger.exception("Search pipeline failed for run %s", run_id)
                    self.db.update_run(run_id, user_id, status="failed", progress=str(exc))
                    emit("error", {"message": str(exc)})
                finally:
                    self._release(run_id, q)

        threading.Thread(target=worker, daemon=True).start()
