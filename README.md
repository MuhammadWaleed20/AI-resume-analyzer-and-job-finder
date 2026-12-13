# AI Resume Analyzer & Job Finder (v2.0)

A reliable, transparent, multi-industry job search assistant built with **FastAPI**, **Tailwind CSS + Alpine.js**, **SQLite**, and a **swappable LLM layer** (Google Gemini `google-genai`, local Ollama, or offline Mock mode). Designed for students, fresh graduates, and professionals across **any field** (AI/Software, Accounting, Marketing, Teaching, Healthcare, Engineering, Design, and more).

## Architecture (Honest Pipeline — No Fake "Agent" Claims)

```mermaid
flowchart LR
    A[Upload CV / Sample CV / CV Builder] --> B[Upload Validator & Text Extractor]
    B --> C[LLM CV Analyzer + CV Health Check]
    C --> D[User Reviews & Edits Profile]
    D --> E[Parallel Job Source Adapters - 10 Portals + Custom ATS Boards]
    E --> F[Cross-Source Deduplication + URL & Scam Checks]
    F --> G[Stage 1: Embedding / TF-IDF Shortlist]
    G --> H[Stage 2: Multi-Component LLM Scoring + Verbatim Quote Verification]
    H --> I[Strict Min-Score Split: Top Matches vs. Other Possibilities]
    I --> J[Tailored CV, EN/UR Drafts, Skill Gaps, Interview Prep & Tracker]
```

## Key Features
- **10 Modular Job Sources (`src/sources/`):** One adapter file per site with a shared HTTP client and explicit status reporting (`success`, `empty`, `blocked`, `timeout`, `error`). Includes LinkedIn, RemoteOK, Remotive, Himalayas, We Work Remotely, Arbeitnow, Rozee.pk (Pakistan), and user-configurable **Greenhouse, Lever, and Ashby** company career pages. Never bypasses CAPTCHAs or widens filters silently.
- **Editable Profile & Multi-Query / Multi-Location Search:** Correct your detected field, seniority, skills, locations (including Remote), and queries before searching.
- **Transparent Verifiable Scoring (`src/scoring.py`):**
  - Formula: `0.45 * skills + 0.25 * experience + 0.15 * level + 0.15 * location`
  - Canonical skill normalization (`JS` -> `JavaScript`, `MS Excel` -> `Excel`, `GA4` -> `Google Analytics`, etc.)
  - Verbatim quote verification against the actual job description
  - Honest labeling of keyword fallback estimates (never disguised as AI verdicts)
  - Strict separation of **Top Matches (`>= min_match`)** vs. **Other Possibilities (`< min_match`)**
- **Career Toolkit (`src/career_tools.py`):** CV Health Check, Before/After Tailored CV Draft (never invents skills), Cover Letter & Email Drafts (English & Urdu, tone & length controls), Skill Gap Report with project ideas, Interview Practice with answer feedback, Application Tracker, and a 2-minute CV Builder.
- **Security & Privacy (`src/security.py`, `src/database.py`):** User accounts & session isolation, prompt-injection delimiters, http/https-only URLs, CSV formula-injection escaping, scam-signal warnings, automatic CV TTL deletion, "Delete All My Data", and server-side SMTP automatically disabled when `PUBLIC_MODE=true`.
- **Accessible & Bilingual UI:** Warm charcoal & amber high-contrast interface, keyboard accessible, mobile-friendly, and **English + Urdu (RTL)** toggle.

## Measured Evaluation Results (`eval/run_eval.py`)

Evaluated on 50 labelled cross-industry CV-job pairs (`eval/sample_dataset.jsonl`, covering AI, Accounting, Marketing, Teaching, and Mechanical Engineering):

| Ranking Method | Precision@10 | NDCG@10 |
| :--- | :---: | :---: |
| Keyword Overlap Baseline | 0.5 | 0.997 |
| Embedding / TF-IDF + Weighted Formula | 0.5 | 0.997 |

Run the evaluation or label your own pairs:
```bash
python eval/run_eval.py
python eval/label_tool.py eval/sample_dataset.jsonl
```

## Quick Start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate | macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Add GEMINI_API_KEY in .env (or set LLM_PROVIDER=ollama / LLM_PROVIDER=mock)
uvicorn server:app --reload --port 8000
```

Open **http://127.0.0.1:8000**.

## Testing & Quality Checks

```bash
pytest -v
ruff check src server.py tests eval
mypy src server.py
```

## Docker Deployment

```bash
docker build -t jobhunt-ai .
docker run -p 8000:8000 -e GEMINI_API_KEY=your_key -e PUBLIC_MODE=true jobhunt-ai
```
