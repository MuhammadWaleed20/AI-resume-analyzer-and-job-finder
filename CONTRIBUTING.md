# Contributing

1. Fork the repository and create a branch (`git checkout -b feat/your-feature`).
2. Follow the source adapter contract in `src/sources/base.py` when adding a new job board.
   - Prefer official public APIs/RSS feeds.
   - Never bypass CAPTCHAs, logins, or anti-bot walls.
   - Never widen user filters silently.
3. Add unit/fixture tests under `tests/`.
4. Run `ruff check src server.py tests eval`, `mypy src server.py`, and `pytest -v` before opening a PR.
