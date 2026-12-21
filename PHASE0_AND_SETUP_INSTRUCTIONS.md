# Phase 0 Privacy Cleanup & Setup Instructions

## 1. Remove `data/jobhunt.db` From Your GitHub History (Run Locally First!)

Because `data/jobhunt.db` was committed in 4 earlier commits (`83b314b`, `1c7faab`, `03b7ceb`, `4085d8d`), deleting the file in a normal commit is **not** enough — it still lives in Git history.

Run these exact steps on your local machine:

```bash
# 1. Back up your local database OUTSIDE the repository
mkdir -p ~/jobhunt_backup
cp data/jobhunt.db ~/jobhunt_backup/jobhunt.db

# 2. Install git-filter-repo
pip install git-filter-repo

# 3. Strip data/jobhunt.db from ALL commits in Git history
git filter-repo --path data/jobhunt.db --invert-paths --force

# 4. Purge unreachable local Git objects
git reflog expire --expire=now --all
git gc --prune=now --aggressive

# 5. Verify ZERO traces remain locally
git log --all --full-history -- "data/jobhunt.db"
git rev-list --objects --all | grep -i jobhunt
# Both commands above must output NOTHING.

# 6. Re-add your GitHub remote (git filter-repo removes origin for safety) and force-push
git remote add origin https://github.com/MuhammadWaleed20/AI-resume-analyzer-and-job-finder.git
git push --force --all origin
git push --force --tags origin
```

### Verify GitHub Caches & Forks
1. Open `https://github.com/MuhammadWaleed20/AI-resume-analyzer-and-job-finder/commit/4085d8d` in an incognito browser window.
2. If GitHub still shows the cached commit page, open a GitHub Support ticket requesting a **cached commit / dangling object purge** for `MuhammadWaleed20/AI-resume-analyzer-and-job-finder` (they clear server-side caches on request).
3. If anyone forks your repo before you force-push, forks retain their own history — rotate any sensitive details or API keys if any were ever stored in the DB.

---

## 2. Apply the Zip Contents on a New Branch

```bash
git checkout -b prod-overhaul
# Copy the extracted files from this zip over your repo folder
# (This zip already excludes data/jobhunt.db and all unused legacy v1 files.)
```

Remove the old unused v1 files from your working tree if they are still present:
```bash
git rm -rf app.py cli.py src/agent.py src/analyzer.py src/scorer.py src/scraper.py src/scrapers.py src/exporter.py src/portals/
```

---

## 3. Restore Your Local `eval/sample_dataset.jsonl`

`*.jsonl` in the old `.gitignore` hid `eval/sample_dataset.jsonl` from GitHub, so it was **not** present on GitHub (and we did not invent fake labels).
- `.gitignore` now includes `!eval/sample_dataset.jsonl`.
- Copy your local `eval/sample_dataset.jsonl` into `eval/` and run:
```bash
python -m eval.run_eval eval/sample_dataset.jsonl
```

---

## 4. Run All Checks & Start the App

```bash
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
mypy src server.py
LLM_PROVIDER=mock pytest -q

# Local dev run
cp .env.example .env
# Edit .env with GEMINI_API_KEY and a strong APP_SECRET
uvicorn server:app --reload

# Or full Docker stack (app + PostgreSQL + Redis)
docker compose up --build
```
