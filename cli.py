"""CLI runner: analyze CV and scrape + rank jobs across all 9 portals."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from src.analyzer import analyze_resume
from src.exporter import export_csv, export_jsonl
from src.portals.manager import fetch_from_portals, get_all_portals
from src.resume_parser import extract_text_from_path
from src.scorer import score_jobs

load_dotenv()

app = typer.Typer(add_completion=False, help="Multi-Portal CV-to-Jobs Aggregator & Matcher")
console = Console()


@app.command()
def match(
    resume: Annotated[Path, typer.Argument(help="Path to CV/resume (.pdf, .docx, .txt)")],
    portals: Annotated[str, typer.Option("--portals", "-p", help="Comma-separated portal names or 'all'")] = "all",
    location: Annotated[str, typer.Option("--location", "-l", help="Override detected location")] = "",
    experience: Annotated[str, typer.Option("--experience", "-e", help="Override detected level")] = "",
    work_type: Annotated[str, typer.Option("--work-type", "-w", help="onsite | remote | hybrid")] = "",
    date_posted: Annotated[str, typer.Option("--date", "-d", help="24h | week | month")] = "week",
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max jobs per portal")] = 10,
    no_details: Annotated[bool, typer.Option("--no-details", help="Skip LinkedIn detail pages (faster)")] = False,
    out_dir: Annotated[Path, typer.Option("--out", help="Output directory")] = Path("output"),
) -> None:
    """Analyze a resume and fetch + rank live jobs from all selected portals."""
    console.print(f"[bold cyan]1. Analyzing resume:[/bold cyan] {resume}")
    profile = analyze_resume(extract_text_from_path(resume))
    if location:
        profile.location = location
    if experience:
        profile.experience_level = experience

    console.print(f"   [green]Level:[/green] {profile.experience_level} ({profile.years_experience} yrs) | [green]Location:[/green] {profile.location or 'Worldwide'}")
    console.print(f"   [green]Roles:[/green] {', '.join(profile.target_roles)}")
    console.print(f"   [green]Skills ({len(profile.skills)}):[/green] {', '.join(profile.skills[:15])}\n")

    selected = list(get_all_portals().keys()) if portals.lower() == "all" else [p.strip().lower() for p in portals.split(",") if p.strip()]
    console.print(f"[bold cyan]2. Fetching jobs concurrently from {len(selected)} portals...[/bold cyan]")

    jobs, counts = fetch_from_portals(
        profile=profile,
        portal_names=selected,
        limit_per_portal=limit,
        date_posted=date_posted,
        work_type=work_type,
        include_details=not no_details,
        progress_cb=lambda msg: console.print(f"   [dim]{msg}[/dim]"),
    )

    console.print("\n[bold cyan]Portal Summary:[/bold cyan] " + " | ".join(f"{k}: {v}" for k, v in counts.items()))
    ranked = score_jobs(profile, jobs)

    table = Table(title=f"Top Matched Jobs ({len(ranked)} unique)")
    table.add_column("Score", justify="right", style="bold green")
    table.add_column("Portal", style="cyan")
    table.add_column("Title", style="bold")
    table.add_column("Company")
    table.add_column("Location")
    table.add_column("Matched Skills")

    for item in ranked[:20]:
        table.add_row(
            f"{item.match_score}%",
            item.job.source,
            item.job.title[:35],
            item.job.company[:20],
            item.job.location[:20],
            ", ".join(item.matched_skills[:4]),
        )
    console.print(table)

    csv_path = export_csv(ranked, out_dir / "matched_jobs.csv")
    jsonl_path = export_jsonl(ranked, out_dir / "matched_jobs.jsonl")
    console.print(f"\n[bold green]Saved:[/bold green] {csv_path} & {jsonl_path}")


if __name__ == "__main__":
    app()
