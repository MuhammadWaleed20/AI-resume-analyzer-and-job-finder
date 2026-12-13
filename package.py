"""Build a clean distributable zip. Usage: python package.py"""

import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "jobhunt-ai.zip"
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", "output"}
SKIP_FILES = {".env", "jobhunt-ai.zip"}
SKIP_SUFFIX = {".db", ".pyc", ".pyo"}

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.name in SKIP_FILES or path.suffix in SKIP_SUFFIX:
            continue
        zf.write(path, rel)

print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
