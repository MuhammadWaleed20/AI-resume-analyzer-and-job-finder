"""Source adapter registry and parallel runner with caching and explicit per-source status."""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from src.models import JobItem, SourceStatus
from src.sources.arbeitnow import ArbeitnowAdapter
from src.sources.ashby import AshbyAdapter
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult
from src.sources.greenhouse import GreenhouseAdapter
from src.sources.himalayas import HimalayasAdapter
from src.sources.indeed import IndeedAdapter
from src.sources.lever import LeverAdapter
from src.sources.linkedin import LinkedInAdapter
from src.sources.remoteok import RemoteOKAdapter
from src.sources.remotive import RemotiveAdapter
from src.sources.rozee import RozeeAdapter
from src.sources.wwr import WeWorkRemotelyAdapter

logger = logging.getLogger(__name__)

ALL_ADAPTERS: dict[str, JobSourceAdapter] = {
    a.name: a
    for a in [
        LinkedInAdapter(),
        IndeedAdapter(),
        RemoteOKAdapter(),
        RemotiveAdapter(),
        HimalayasAdapter(),
        WeWorkRemotelyAdapter(),
        ArbeitnowAdapter(),
        GreenhouseAdapter(),
        LeverAdapter(),
        AshbyAdapter(),
        RozeeAdapter(),
    ]
}


def list_sources() -> list[dict[str, Any]]:
    return [{"id": a.name, "label": a.label, "supports_non_tech": a.supports_non_tech} for a in ALL_ADAPTERS.values()]


def _cache_key(source: str, req: SearchRequest) -> str:
    payload = {
        "source": source,
        "queries": req.queries,
        "locations": req.locations,
        "work_type": req.work_type,
        "date_posted": req.date_posted,
        "level": req.experience_level,
        "limit": req.limit,
        "boards": req.custom_boards.get(source, []),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def run_sources(
    source_names: list[str],
    req: SearchRequest,
    db: Any | None = None,
    on_source_done: Callable[[SourceStatus], None] | None = None,
) -> tuple[list[JobItem], list[SourceStatus]]:
    """Run selected source adapters in parallel and return (all_jobs, per_source_statuses)."""
    selected = [ALL_ADAPTERS[s] for s in source_names if s in ALL_ADAPTERS]
    if not selected:
        return [], []

    all_jobs: list[JobItem] = []
    statuses: list[SourceStatus] = []

    def _run_one(adapter: JobSourceAdapter) -> SourceResult:
        ckey = _cache_key(adapter.name, req)
        if db is not None:
            cached = db.get_job_cache(ckey)
            if cached is not None:
                jobs = [JobItem.model_validate(item) for item in cached]
                return SourceResult(
                    jobs,
                    SourceStatus(
                        source=adapter.name,
                        status="success" if jobs else "empty",
                        jobs_found=len(jobs),
                        duration_ms=0,
                        detail="Served from local cache",
                    ),
                )
        res = adapter.search(req)
        if db is not None and res.status.status in {"success", "empty"}:
            db.set_job_cache(ckey, adapter.name, [j.model_dump() for j in res.jobs], ttl_seconds=1800)
        return res

    with ThreadPoolExecutor(max_workers=min(8, len(selected))) as ex:
        fut_map = {ex.submit(_run_one, adapter): adapter.name for adapter in selected}
        for fut in as_completed(fut_map):
            name = fut_map[fut]
            try:
                res = fut.result()
            except Exception as exc:
                logger.exception("Unhandled error in source adapter %s", name)
                res = SourceResult([], SourceStatus(source=name, status="error", detail=str(exc)))
            all_jobs.extend(res.jobs)
            statuses.append(res.status)
            if on_source_done:
                on_source_done(res.status)

    return all_jobs, statuses
