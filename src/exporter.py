"""Export ranked job matches to CSV and JSONL."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from src.models import MatchedJob


def export_csv(matches: list[MatchedJob], path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = [m.to_flat_dict() for m in matches]
    if not rows:
        out.write_text("", encoding="utf-8")
        return out

    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return out


def export_jsonl(matches: list[MatchedJob], path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for m in matches:
            f.write(json.dumps(m.model_dump(), ensure_ascii=False) + "\n")
    return out
