# AI Resume Analyzer & Job Finder (v2.1 Production Ready)

A multi-industry job search assistant built with **FastAPI**, **Tailwind CSS + Alpine.js**, **SQLite** (with PostgreSQL + Redis Docker Compose stack ready), and a swappable LLM layer (**Google Gemini**, local **Ollama**, or offline **Mock** mode).

## Architecture

```
Browser (Tailwind + Alpine.js)
        │  SSE live progress + X-Request-ID
        ▼
FastAPI Backend (server.py)
  ├── Security: PBKDF2 (600k), expiring HMAC cookies, IP+session rate limiting,
  │             SSRF URL guard, PUBLIC_MODE APP_SECRET startup enforcement
  ├── 11 Job Source Adapters (src/sources/)
  │     LinkedIn · Indeed · RemoteOK · Remotive · Himalayas · WWR ·
  │     Arbeitnow · Greenhouse · Lever · Ashby · Rozee
  ├── Hybrid Retrieval & Scoring (src/hybrid_retrieval.py, src/scoring.py)
  │     BM25 + Embeddings/TF-IDF (batched <= 100) -> Whole-term & Semantic Skill Match
  │     Formula: 0.45*skills + 0.25*experience + 0.15*level + 0.15*location
  ├── Career Tools & Grounding (src/career_tools.py, src/tailor_check.py)
  │     CV Analyzer · Tailored CV Hallucination Verifier · Skill Gap · Interview Prep
  └── Persistence (src/database.py)
        User-scoped llm_cache (purged on Delete All Data), Application Tracker,
        Consent-gated Match Feedback, Unseen Jobs Tracking
```

## Quick Start (One Command)

### Option A: Local Python
```bash
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env
# Set GEMINI_API_KEY (or LLM_PROVIDER=mock for offline testing)
uvicorn server:app --reload
```

### Option B: Docker Compose (App + PostgreSQL + Redis)
```bash
cp .env.example .env
docker compose up --build
```

## Running Quality Checks & Evaluation

```bash
ruff check .
mypy src server.py
LLM_PROVIDER=mock pytest -q
```

To run the offline ranking benchmark (after restoring your local `eval/sample_dataset.jsonl`):
```bash
python -m eval.run_eval eval/sample_dataset.jsonl
```

## Key Production Upgrades Included
- **Privacy & History Cleanup:** `.gitignore` ignores `data/*.db*`; `Delete All My Data` now purges user-scoped `llm_cache`, `match_feedback`, and `seen_jobs` rows too. See `PHASE0_AND_SETUP_INSTRUCTIONS.md` for stripping `data/jobhunt.db` from GitHub history.
- **Whole-Term & Multilingual Skill Matching:** Properly handles `C`, `C++`, `C#`, `R`, `Go`, `.NET`, semantic skill clusters, and Urdu/Roman Urdu aliases without substring false positives.
- **Indeed Country Detection Fix:** Correctly maps US state abbreviations (`San Jose, CA`, `Indianapolis, IN`) to USA and avoids mapping unknown countries to USA.
- **Embedding Batching:** Automatically chunks Gemini `embed_texts` calls into batches of `<= 100`.
- **Hardened Security:** Refuses startup in `PUBLIC_MODE=true` with a default/missing `APP_SECRET`, enforces IP + session rate limiting, rejects non-expiring legacy tokens, and blocks private/loopback SSRF URLs.
- **Tailored CV Verifier:** `/api/jobs/verify-tailored-cv` flags ungrounded skills, numbers, and employers.
- **User Features:** Consent-gated `/api/feedback`, `/api/health/sources`, `/api/analytics/skill-demand`, and unseen-job filtering.

## Known Limits
- In-memory `RunManager` and `SlidingWindowRateLimiter` are designed for single-worker deployments; multi-worker horizontal scaling requires wiring the Redis service included in `docker-compose.yml`.
- `eval/sample_dataset.jsonl` is not bundled in this repo because it was previously excluded by `.gitignore`; restore your local labelled copy to reproduce benchmark metrics.
- Public job scraping adapters depend on third-party HTML/API structures and should be used in accordance with each site's terms of service.
