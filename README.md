# JobHunt AI Agent Pro (v4)

An autonomous **Gemini tool-calling Job Hunt & Auto-Apply Agent** with a modern **FastAPI + Tailwind/Alpine.js** SaaS command-center UI.

## Key Features
- **6+ Live Job Portals:** LinkedIn (paginated guest API), Indeed (L2 + Patchright fallback), RemoteOK, Remotive, Himalayas, We Work Remotely, Greenhouse ATS, and Rozee.pk.
- **Autonomous Gemini Agent:** Analyzes your CV, extracts seniority/skills/location, calls portal scrapers autonomously, and scores every job **0–100%** with matched/missing skills and an AI verdict.
- **Professional Email Auto-Apply (with CV Attachment):** Generates an experience-level-tailored application email (subject + body) for any job, attaches your original uploaded CV (`.pdf`/`.docx`), lets you review/edit, and sends it directly from your own email via SMTP (Gmail App Password / Outlook / custom SMTP).
- **CSV Export & Application Tracking:** Track applied jobs in real time and export all matches (including extracted `contact_email`s) to CSV.

## Quick Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Edit .env with your GEMINI_API_KEY and SMTP credentials
uvicorn server:app --reload --port 8000
```

Open **http://localhost:8000** in your browser.
