"""Concurrent multi-portal orchestrator with cross-portal deduplication."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from src.models import JobListing, ResumeProfile
from src.portals.ats_boards import AshbyPortal, GreenhousePortal, LeverPortal
from src.portals.base import BasePortal
from src.portals.linkedin import LinkedInPortal
from src.portals.remote_apis import HimalayasPortal, RemoteOKPortal
from src.portals.rozee import RozeePortal
from src.portals.weworkremotely import WeWorkRemotelyPortal


def get_all_portals() -> dict[str, BasePortal]:
    """Top 8 most famous & reliable portals (zero Cloudflare Turnstile)."""
    portals: list[BasePortal] = [
        LinkedInPortal(),
        GreenhousePortal(),
        LeverPortal(),
        AshbyPortal(),
        WeWorkRemotelyPortal(),
        RemoteOKPortal(),
        HimalayasPortal(),
        RozeePortal(),
    ]
    return {p.name: p for p in portals}


def fetch_from_portals(
    profile: ResumeProfile,
    portal_names: list[str] | None = None,
    limit_per_portal: int = 10,
    date_posted: str = "week",
    work_type: str = "",
    include_details: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[list[JobListing], dict[str, int]]:
    """Run all selected portals concurrently and deduplicate results."""
    registry = get_all_portals()
    selected = [registry[n] for n in (portal_names or list(registry.keys())) if n in registry]

    deduped: dict[str, JobListing] = {}
    counts_by_portal: dict[str, int] = {}

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(selected)))) as pool:
        future_map = {
            pool.submit(
                portal.fetch,
                profile,
                limit_per_portal,
                date_posted,
                work_type,
                include_details,
                progress_cb,
            ): portal
            for portal in selected
        }

        for fut in as_completed(future_map):
            portal = future_map[fut]
            try:
                jobs = fut.result()
            except Exception as exc:
                if progress_cb:
                    progress_cb(f"[{portal.label}] Skipped due to error: {exc}")
                jobs = []

            counts_by_portal[portal.label] = len(jobs)
            for job in jobs:
                key = f"{job.title.lower().strip()}::{job.company.lower().strip()}" if job.company else job.job_id
                if key not in deduped:
                    deduped[key] = job

    return list(deduped.values()), counts_by_portal
