"""Interactive CLI tool for labelling CV-job pairs (0=not relevant, 1=partial, 2=strong match)."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("eval/sample_dataset.jsonl")
    if not path.exists():
        print(f"Dataset not found: {path}")
        sys.exit(1)

    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    updated = 0
    print(f"Loaded {len(records)} pairs from {path}. Enter 0, 1, 2, [Enter]=keep current, or q=save & quit.\n")

    for rec in records:
        p = rec["profile"]
        j = rec["job"]
        print("=" * 72)
        print(f"Pair: {rec['pair_id']} | Current label: {rec.get('relevance')}")
        print(f"CV  : {p.get('field')} ({p.get('experience_level')}) | Skills: {', '.join(p.get('skills', []))}")
        print(f"Job : {j.get('title')} @ {j.get('company')} ({j.get('location')})")
        print(f"Desc: {j.get('description', '')[:220]}")
        ans = input("Label [0=no, 1=partial, 2=strong, Enter=keep, q=quit]: ").strip().lower()
        if ans == "q":
            break
        if ans in {"0", "1", "2"}:
            rec["relevance"] = int(ans)
            updated += 1

    with path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"\nSaved {path} ({updated} labels updated).")


if __name__ == "__main__":
    main()
