# JobHunt AI Agent v2 (LinkedIn + Indeed + Gemini)

An autonomous **Gemini tool-calling AI Agent** with a modern **FastAPI + Tailwind/Alpine.js** real-time streaming UI.

## What's New in v2
- **Auto-retry & model fallback** (`gemini-2.5-flash` -> `gemini-2.0-flash` -> `gemini-2.5-flash-lite`) on 503/429 spikes.
- **Paginated LinkedIn scraping** (`start=0, 25, 50...`) supporting up to **50 jobs per portal** (default 20).
- **Automatic contact email extraction** (`contact_email`) from job descriptions into both the UI cards and `matched_jobs.csv`.

## Quick Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
copy .env.example .env
# Edit .env and paste your GEMINI_API_KEY
```

## Run the App

```powershell
uvicorn server:app --reload --port 8000
```

Open **http://localhost:8000** in your browser.
