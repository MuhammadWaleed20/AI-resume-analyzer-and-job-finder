"""Preflight checks and launcher. Usage: python run.py"""

from __future__ import annotations

import os
import secrets
import shutil
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).parent
DEFAULT_SECRET = "dev-local-secret-change-in-prod"
REQUIRED = ["fastapi", "uvicorn", "pydantic", "pypdf", "docx", "bs4", "dotenv"]


def fail(msg: str) -> None:
    print(f"\n  x  {msg}\n")
    sys.exit(1)


def ok(msg: str) -> None:
    print(f"  ok {msg}")


def warn(msg: str) -> None:
    print(f"  !  {msg}")


def main() -> None:
    print("\nJobHunt AI - preflight\n")

    if sys.version_info < (3, 11):
        fail(f"Python 3.11+ required, found {sys.version.split()[0]}")

    missing = []
    for mod in REQUIRED:
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        fail(f"Missing packages: {', '.join(missing)}. Run: pip install -r requirements.txt")

    try:
        import curl_cffi  # noqa: F401
        ok("curl_cffi present (Indeed bypass enabled)")
    except ImportError:
        warn("curl_cffi missing - Indeed will be blocked often. pip install curl_cffi")

    env = ROOT / ".env"
    if not env.exists():
        shutil.copyfile(ROOT / ".env.example", env)
        ok("created .env from .env.example")

    lines = env.read_text(encoding="utf-8").splitlines()
    secret = ""
    for line in lines:
        if line.startswith("APP_SECRET="):
            secret = line.split("=", 1)[1].strip()
    if not secret or secret == DEFAULT_SECRET:
        new_secret = secrets.token_urlsafe(48)
        lines = [ln for ln in lines if not ln.startswith("APP_SECRET=")]
        lines.append(f"APP_SECRET={new_secret}")
        env.write_text("\n".join(lines) + "\n", encoding="utf-8")
        ok("generated a strong APP_SECRET")

    text = env.read_text(encoding="utf-8")
    provider = ""
    for line in text.splitlines():
        if line.startswith("LLM_PROVIDER="):
            provider = line.split("=", 1)[1].strip().lower()
    if provider == "gemini" and "GEMINI_API_KEY=" in text:
        key = ""
        for line in text.splitlines():
            if line.startswith("GEMINI_API_KEY="):
                key = line.split("=", 1)[1].strip()
        if not key:
            warn("no GEMINI_API_KEY - switching this run to LLM_PROVIDER=mock")
            os.environ["LLM_PROVIDER"] = "mock"

    Path("data").mkdir(exist_ok=True)
    probe = Path("data/.write_test")
    try:
        probe.write_text("x")
        probe.unlink()
        ok("data directory writable")
    except OSError:
        fail("data/ is not writable")

    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    with socket.socket() as s:
        if s.connect_ex((host, port)) == 0:
            fail(f"port {port} already in use. Set PORT to something else.")

    ok(f"starting on http://{host}:{port}\n")
    import uvicorn
    uvicorn.run("server:app", host=host, port=port, reload=False, log_level="info")


if __name__ == "__main__":
    main()
