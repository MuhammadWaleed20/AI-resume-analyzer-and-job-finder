"""FastAPI backend: SSE agent streaming, multi-portal scraping, AI email drafting & SMTP CV sending."""

from __future__ import annotations

import csv
import io
import json
import queue
import threading
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.agent import draft_application_email, run_job_agent
from src.mailer import send_application_email, test_smtp_connection
from src.models import CandidateProfile, JobItem, RankedJob
from src.resume_parser import extract_resume_text

load_dotenv()

app = FastAPI(title="JobHunt AI Agent Pro")
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

RUNS: dict[str, dict[str, Any]] = {}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


class TestSmtpRequest(BaseModel):
    smtp_host: str
    smtp_port: int = 587
    smtp_user: str
    smtp_password: str


@app.post("/api/test-smtp")
def api_test_smtp(req: TestSmtpRequest):
    try:
        return test_smtp_connection(req.smtp_host, req.smtp_port, req.smtp_user, req.smtp_password)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/run")
async def start_run(
    resume: UploadFile = File(...),
    portals: str = Form("linkedin,remoteok,remotive,himalayas,wwr,greenhouse,rozee"),
    location: str = Form(""),
    work_type: str = Form(""),
    date_posted: str = Form("week"),
    limit: int = Form(10),
    min_match: int = Form(70),
):
    cv_bytes = await resume.read()
    cv_filename = resume.filename or "resume.pdf"
    try:
        resume_text = extract_resume_text(cv_bytes, cv_filename)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if len(resume_text) < 30:
        raise HTTPException(status_code=400, detail="Could not extract enough text from this resume.")

    portal_list = [p.strip() for p in portals.split(",") if p.strip()]
    run_id = uuid.uuid4().hex[:12]
    q: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()
    RUNS[run_id] = {
        "queue": q,
        "resume_text": resume_text,
        "cv_bytes": cv_bytes,
        "cv_filename": cv_filename,
        "profile": None,
        "ranked": [],
    }

    def _worker():
        def emit(event: str, payload: dict[str, Any]) -> None:
            q.put((event, payload))

        try:
            profile, ranked = run_job_agent(
                resume_text=resume_text,
                portals=portal_list,
                location_override=location,
                work_type=work_type,
                date_posted=date_posted,
                limit_per_portal=limit,
                min_match=min_match,
                emit=emit,
            )
            RUNS[run_id]["profile"] = profile
            RUNS[run_id]["ranked"] = ranked
            emit("done", {"total": len(ranked)})
        except Exception as exc:
            emit("error", {"message": str(exc)})
        finally:
            q.put(None)

    threading.Thread(target=_worker, daemon=True).start()
    return {"run_id": run_id}


@app.get("/api/stream/{run_id}")
def stream_run(run_id: str):
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="Run not found")
    q: queue.Queue = RUNS[run_id]["queue"]

    def event_gen():
        while True:
            item = q.get()
            if item is None:
                break
            ev, payload = item
            yield f"event: {ev}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


class DraftEmailRequest(BaseModel):
    run_id: str
    job: JobItem


@app.post("/api/draft-email")
def api_draft_email(req: DraftEmailRequest):
    run = RUNS.get(req.run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Session expired. Please run the agent again.")
    profile = run.get("profile") or CandidateProfile()
    try:
        return draft_application_email(run["resume_text"], profile, req.job)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class SendEmailRequest(BaseModel):
    run_id: str
    to_email: str
    subject: str
    body: str
    smtp_host: str = ""
    smtp_port: int = 0
    smtp_user: str = ""
    smtp_password: str = ""
    sender_name: str = ""


@app.post("/api/send-email")
def api_send_email(req: SendEmailRequest):
    run = RUNS.get(req.run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Session expired. Please run the agent again.")
    try:
        return send_application_email(
            to_email=req.to_email,
            subject=req.subject,
            body=req.body,
            cv_bytes=run["cv_bytes"],
            cv_filename=run["cv_filename"],
            smtp_host=req.smtp_host,
            smtp_port=req.smtp_port,
            smtp_user=req.smtp_user,
            smtp_password=req.smtp_password,
            sender_name=req.sender_name,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/export/{run_id}")
def export_csv(run_id: str):
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    ranked: list[RankedJob] = run.get("ranked", [])

    buf = io.StringIO()
    fields = [
        "match_score", "portal", "title", "company", "location",
        "work_type", "seniority", "contact_email",
        "matched_skills", "missing_skills", "ai_verdict", "url",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    for r in ranked:
        writer.writerow(
            {
                "match_score": r.match_score,
                "portal": r.job.portal,
                "title": r.job.title,
                "company": r.job.company,
                "location": r.job.location,
                "work_type": r.job.work_type,
                "seniority": r.job.seniority,
                "contact_email": r.job.contact_email,
                "matched_skills": ", ".join(r.matched_skills),
                "missing_skills": ", ".join(r.missing_skills),
                "ai_verdict": r.ai_verdict,
                "url": r.job.url,
            }
        )
    return StreamingResponse(
        iter([buf.getvalue().encode("utf-8-sig")]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=matched_jobs.csv"},
    )
