"""FastAPI backend for AI Resume Analyzer & Job Finder v2.0."""

from __future__ import annotations

import csv
import io
import json
import logging
import queue
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Cookie, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.career_tools import (
    analyze_cv,
    build_cv_from_form,
    check_cv_health,
    draft_application,
    evaluate_interview_answer,
    generate_interview_questions,
    generate_skill_gap_report,
    tailor_cv_for_job,
)
from src.config import get_settings, reset_settings_cache, validate_settings
from src.database import Database
from src.llm import create_llm_provider
from src.mailer import PublicModeSMTPDisabledError, send_application_email, test_smtp_connection
from src.models import (
    AppStatus,
    CandidateProfile,
    CVBuilderInput,
    JobItem,
    RankedJob,
)
from src.pipeline import RunManager
from src.resume_parser import ResumeValidationError, extract_resume_text
from src.sample_data import SAMPLE_CVS
from src.security import (
    SlidingWindowRateLimiter,
    hash_password,
    needs_rehash,
    sanitize_csv_cell,
    sanitize_job_url,
    sign_token,
    verify_password,
    verify_token,
)
from src.sources.registry import list_sources
from src.tailor_check import verify_tailored_cv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger("jobhunt.server")


# ── Module-Level Request Schemas ──
class AuthRequest(BaseModel):
    email: str
    password: str
    display_name: str = ""


class StartSearchRequest(BaseModel):
    run_id: str
    profile: CandidateProfile
    sources: list[str] = Field(
        default_factory=lambda: [
            "linkedin", "indeed", "remoteok", "remotive", "himalayas",
            "wwr", "arbeitnow", "greenhouse", "lever", "ashby", "rozee",
        ]
    )
    work_type: str = ""
    date_posted: str = "week"
    limit: int = Field(default=12, ge=3, le=30)
    min_match: int = Field(default=65, ge=0, le=100)
    custom_boards: dict[str, list[str]] = Field(default_factory=dict)


class DraftRequest(BaseModel):
    run_id: str
    job: JobItem
    tone: str = "professional"
    length: str = "medium"
    language: str = "en"


class TailorRequest(BaseModel):
    run_id: str
    job: JobItem


class InterviewAnswerRequest(BaseModel):
    run_id: str
    job: JobItem
    question: str
    answer: str


class TrackerUpsertRequest(BaseModel):
    id: str | None = None
    job_id: str
    title: str
    company: str = ""
    portal: str = ""
    url: str = ""
    status: AppStatus = "saved"
    notes: str = ""
    applied_date: str = ""
    follow_up_date: str = ""


class TestSmtpRequest(BaseModel):
    smtp_host: str
    smtp_port: int = 587
    smtp_user: str
    smtp_password: str


class SendEmailRequest(BaseModel):
    run_id: str
    to_email: str
    subject: str
    body: str
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    sender_name: str = ""


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class FeedbackRequest(BaseModel):
    run_id: str
    job_id: str
    label: str
    reason: str = ""
    consent: bool = False


class VerifyTailoredCVRequest(BaseModel):
    run_id: str
    tailored_cv: str


def create_app(db_path: str | None = None) -> FastAPI:
    reset_settings_cache()
    cfg = get_settings()
    validate_settings(cfg)
    db = Database(db_path or cfg.db_path)
    run_manager = RunManager(db)
    rate_limiter = SlidingWindowRateLimiter(max_requests=cfg.rate_limit_per_hour, window_seconds=3600)
    login_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=900)

    app = FastAPI(title="AI Resume Analyzer & Job Finder", version="2.1.0")

    @app.middleware("http")
    async def add_request_id(request: Request, call_next):
        req_id = request.headers.get("x-request-id") or f"req_{uuid.uuid4().hex[:12]}"
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response
    static_dir = Path(__file__).parent / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

    def _set_session_cookie(request: Request, response: Response, token: str, max_age: int) -> None:
        is_https = (
            request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").lower() == "https"
        )
        response.set_cookie(
            key="jh_session",
            value=token,
            httponly=True,
            samesite="lax",
            secure=cfg.cookie_secure and is_https,
            max_age=max_age,
        )

    def _get_or_create_user_id(request: Request, response: Response, session_cookie: str | None) -> str:
        uid = verify_token(session_cookie or "", cfg.app_secret)
        if uid:
            return uid
        guest_id = f"guest_{uuid.uuid4().hex[:12]}"
        token = sign_token(guest_id, cfg.app_secret)
        _set_session_cookie(request, response, token, 60 * 60 * 24 * 7)
        return guest_id

    @app.get("/")
    def index():
        return FileResponse(static_dir / "index.html")

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "version": "2.0.0",
            "public_mode": cfg.public_mode,
            "llm_provider": cfg.llm_provider,
            "sources_available": len(list_sources()),
        }

    @app.get("/api/config")
    def api_config(request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        user = db.get_user_by_id(uid) if uid.startswith("usr_") else None
        return {
            "public_mode": cfg.public_mode,
            "smtp_enabled": not cfg.public_mode,
            "llm_provider": cfg.llm_provider,
            "cv_retention_hours": cfg.cv_retention_hours,
            "sources": list_sources(),
            "sample_cvs": [{"id": k, "label": v["label"]} for k, v in SAMPLE_CVS.items()],
            "user": user,
        }

    # ── User Accounts & Privacy ──
    @app.post("/api/auth/register")
    def auth_register(req: AuthRequest, request: Request, response: Response):
        if "@" not in req.email or len(req.password) < 6:
            raise HTTPException(status_code=400, detail="Enter a valid email and a password of at least 6 characters.")
        if db.get_user_by_email(req.email):
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        user = db.create_user(req.email, hash_password(req.password), req.display_name)
        token = sign_token(user["id"], cfg.app_secret)
        _set_session_cookie(request, response, token, 60 * 60 * 24 * 14)
        return {"user": user}

    @app.post("/api/auth/login")
    def auth_login(req: AuthRequest, request: Request, response: Response):
        allowed, retry_after = login_limiter.allow(f"login:{req.email.strip().lower()}")
        if not allowed:
            raise HTTPException(status_code=429, detail=f"Too many attempts. Try again in {retry_after}s.")
        user = db.get_user_by_email(req.email)
        if not user or not verify_password(req.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        if needs_rehash(user["password_hash"]):
            db.update_user_password(user["id"], hash_password(req.password))
        token = sign_token(user["id"], cfg.app_secret)
        _set_session_cookie(request, response, token, 60 * 60 * 24 * 14)
        return {"user": {"id": user["id"], "email": user["email"], "display_name": user["display_name"]}}

    @app.post("/api/auth/logout")
    def auth_logout(response: Response):
        response.delete_cookie("jh_session")
        return {"status": "logged_out"}

    @app.delete("/api/auth/delete-all-data")
    def delete_all_data(request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        summary = db.delete_all_user_data(uid)
        response.delete_cookie("jh_session")
        logger.info("User data purged cleanly.")
        return {"status": "deleted", **summary}

    # ── Step 1: Analyze CV (Upload, Sample CV, or Skills/Experience Profile-as-CV) ──
    @app.post("/api/analyze-cv")
    async def api_analyze_cv(
        request: Request,
        response: Response,
        resume: UploadFile | None = File(default=None),  # noqa: B008
        sample_id: str = Form(""),
        jh_session: str | None = Cookie(default=None),
    ):
        uid = _get_or_create_user_id(request, response, jh_session)
        allowed, retry_after = rate_limiter.allow_all([f"analyze:{uid}", f"analyze_ip:{_client_ip(request)}"])
        if not allowed:
            raise HTTPException(status_code=429, detail=f"Rate limit reached. Try again in {retry_after}s.")

        cv_bytes: bytes | None = None
        if sample_id and sample_id in SAMPLE_CVS:
            sample = SAMPLE_CVS[sample_id]
            cv_filename = sample["filename"]
            resume_text = sample["text"]
            cv_bytes = resume_text.encode("utf-8")
        elif resume is not None:
            cv_bytes = await resume.read()
            cv_filename = resume.filename or "resume.pdf"
            try:
                resume_text = extract_resume_text(
                    cv_bytes,
                    cv_filename,
                    max_mb=cfg.max_upload_mb,
                    max_pdf_pages=cfg.max_pdf_pages,
                )
            except ResumeValidationError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            raise HTTPException(status_code=400, detail="Please upload a CV or choose a sample CV.")

        provider = create_llm_provider(cfg, db=db, user_id=uid)
        try:
            profile = analyze_cv(resume_text, provider)
            health_report = check_cv_health(resume_text, provider)
        except Exception as exc:
            logger.exception("CV analysis failed")
            raise HTTPException(status_code=500, detail="CV analysis failed. Check the server log for details.") from exc

        run_id = db.create_run(
            user_id=uid,
            cv_filename=cv_filename,
            resume_text=resume_text,
            cv_bytes=cv_bytes,
            profile=profile.model_dump(),
            health=health_report.model_dump(),
            retention_hours=cfg.cv_retention_hours,
        )
        return {
            "run_id": run_id,
            "cv_filename": cv_filename,
            "profile": profile.model_dump(),
            "health": health_report.model_dump(),
            "token_usage": provider.usage.to_dict(),
        }

    @app.post("/api/build-cv")
    def api_build_cv(
        req: CVBuilderInput,
        request: Request,
        response: Response,
        jh_session: str | None = Cookie(default=None),
    ):
        uid = _get_or_create_user_id(request, response, jh_session)
        allowed, retry_after = rate_limiter.allow_all([f"analyze:{uid}", f"analyze_ip:{_client_ip(request)}"])
        if not allowed:
            raise HTTPException(status_code=429, detail=f"Rate limit reached. Try again in {retry_after}s.")

        try:
            resume_text = build_cv_from_form(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        safe_name = (req.full_name.strip().replace(" ", "_") or "my_profile")
        cv_filename = f"{safe_name}_CV.txt"
        provider = create_llm_provider(cfg, db=db, user_id=uid)
        try:
            profile = analyze_cv(resume_text, provider)
            health_report = check_cv_health(resume_text, provider)
        except Exception as exc:
            logger.exception("Profile analysis failed")
            raise HTTPException(status_code=500, detail="CV analysis failed. Check the server log for details.") from exc

        run_id = db.create_run(
            user_id=uid,
            cv_filename=cv_filename,
            resume_text=resume_text,
            cv_bytes=resume_text.encode("utf-8"),
            profile=profile.model_dump(),
            health=health_report.model_dump(),
            retention_hours=cfg.cv_retention_hours,
        )
        return {
            "run_id": run_id,
            "cv_filename": cv_filename,
            "resume_text": resume_text,
            "profile": profile.model_dump(),
            "health": health_report.model_dump(),
            "token_usage": provider.usage.to_dict(),
        }

    @app.get("/api/runs/{run_id}/download-cv")
    def api_download_cv(run_id: str, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        text = run.get("resume_text") or ""
        fname = (run.get("cv_filename") or "generated_CV.txt").replace('"', "")
        if not fname.lower().endswith(".txt"):
            fname = f"{Path(fname).stem}.txt"
        return StreamingResponse(
            iter([text.encode("utf-8")]),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    # ── Step 2: Launch Search with User-Edited Profile ──
    @app.post("/api/search")
    def api_start_search(
        req: StartSearchRequest,
        request: Request,
        response: Response,
        jh_session: str | None = Cookie(default=None),
    ):
        uid = _get_or_create_user_id(request, response, jh_session)
        allowed, retry_after = rate_limiter.allow_all([f"search:{uid}", f"search_ip:{_client_ip(request)}"])
        if not allowed:
            raise HTTPException(status_code=429, detail=f"Search rate limit reached. Try again in {retry_after}s.")

        run = db.get_run(req.run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found or access denied.")

        run_manager.reap_finished()
        run_manager.start_search(
            run_id=req.run_id,
            user_id=uid,
            profile=req.profile,
            sources=req.sources,
            work_type=req.work_type,
            date_posted=req.date_posted,
            limit=req.limit,
            min_match=req.min_match,
            custom_boards=req.custom_boards,
        )
        return {"run_id": req.run_id, "status": "running"}

    @app.get("/api/stream/{run_id}")
    def api_stream(run_id: str, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        if not db.get_run(run_id, uid):
            raise HTTPException(status_code=404, detail="Run not found.")
        q = run_manager.get_queue(run_id)
        if q is None:
            raise HTTPException(status_code=404, detail="No active stream for this run.")

        def event_gen():
            while True:
                try:
                    item = q.get(timeout=15)
                except queue.Empty:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    break
                ev, payload = item
                yield f"event: {ev}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    @app.post("/api/runs/{run_id}/cancel")
    def api_cancel_run(run_id: str, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        if not db.get_run(run_id, uid):
            raise HTTPException(status_code=404, detail="Run not found.")
        db.update_run(run_id, uid, cancelled=1, status="cancelled", progress="Cancellation requested.")
        return {"status": "cancelled"}

    @app.get("/api/runs/{run_id}")
    def api_get_run(run_id: str, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        run.pop("cv_bytes", None)
        return run

    # ── Per-Job Career Tools ──
    @app.post("/api/jobs/draft-email")
    def api_draft_email(req: DraftRequest, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(req.run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        profile = CandidateProfile.model_validate(run["profile"])
        provider = create_llm_provider(cfg, db=db, user_id=uid)
        return draft_application(run["resume_text"], profile, req.job, provider, req.tone, req.length, req.language).model_dump()

    @app.post("/api/jobs/tailor-cv")
    def api_tailor_cv(req: TailorRequest, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(req.run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        profile = CandidateProfile.model_validate(run["profile"])
        provider = create_llm_provider(cfg, db=db, user_id=uid)
        return tailor_cv_for_job(run["resume_text"], profile, req.job, provider).model_dump()

    @app.get("/api/runs/{run_id}/skill-gap")
    def api_skill_gap(run_id: str, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        profile = CandidateProfile.model_validate(run["profile"])
        ranked = [RankedJob.model_validate(x) for x in (run["primary_jobs"] or run["other_jobs"])]
        return generate_skill_gap_report(ranked, profile).model_dump()

    @app.post("/api/jobs/interview-questions")
    def api_interview_questions(req: TailorRequest, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(req.run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        provider = create_llm_provider(cfg, db=db, user_id=uid)
        qs = generate_interview_questions(run["resume_text"], req.job, provider)
        return {"questions": [q.model_dump() for q in qs]}

    @app.post("/api/jobs/interview-feedback")
    def api_interview_feedback(req: InterviewAnswerRequest, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        if not db.get_run(req.run_id, uid):
            raise HTTPException(status_code=404, detail="Run not found.")
        provider = create_llm_provider(cfg, db=db, user_id=uid)
        return evaluate_interview_answer(req.question, req.answer, req.job, provider).model_dump()

    # ── Application Tracker CRUD ──
    @app.get("/api/tracker")
    def api_list_tracker(request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        return {"items": db.list_applications(uid)}

    @app.post("/api/tracker")
    def api_upsert_tracker(req: TrackerUpsertRequest, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        data = req.model_dump()
        data["url"] = sanitize_job_url(data.get("url", ""))
        return db.upsert_application(uid, data)

    @app.delete("/api/tracker/{app_id}")
    def api_delete_tracker(app_id: str, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        if not db.delete_application(uid, app_id):
            raise HTTPException(status_code=404, detail="Tracked application not found.")
        return {"status": "deleted"}

    # ── Local-Only SMTP ──
    @app.post("/api/test-smtp")
    def api_test_smtp(req: TestSmtpRequest):
        try:
            return test_smtp_connection(req.smtp_host, req.smtp_port, req.smtp_user, req.smtp_password, public_mode=cfg.public_mode)
        except PublicModeSMTPDisabledError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/send-email")
    def api_send_email(req: SendEmailRequest, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(req.run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        try:
            return send_application_email(
                to_email=req.to_email,
                subject=req.subject,
                body=req.body,
                cv_bytes=run.get("cv_bytes"),
                cv_filename=run.get("cv_filename") or "resume.pdf",
                smtp_host=req.smtp_host,
                smtp_port=req.smtp_port,
                smtp_user=req.smtp_user,
                smtp_password=req.smtp_password,
                sender_name=req.sender_name,
                public_mode=cfg.public_mode,
            )
        except PublicModeSMTPDisabledError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ── Safe CSV Export ──
    @app.get("/api/export/{run_id}")
    def export_csv(run_id: str, request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")

        rows = (run.get("primary_jobs") or []) + (run.get("other_jobs") or [])
        buf = io.StringIO()
        fields = [
            "bucket", "match_score", "scoring_method", "portal", "title", "company", "location",
            "work_type", "salary", "visa_sponsorship", "contact_email",
            "matched_skills", "missing_skills", "verdict", "scam_warnings", "url",
        ]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        primary_ids = {r["job"]["job_id"] for r in (run.get("primary_jobs") or [])}
        for r in rows:
            j = r["job"]
            writer.writerow(
                {
                    "bucket": r.get("bucket") or ("top_match" if j["job_id"] in primary_ids else "other_possibility"),
                    "match_score": r.get("match_score", 0),
                    "scoring_method": r.get("scoring_method", ""),
                    "portal": sanitize_csv_cell(j.get("portal", "")),
                    "title": sanitize_csv_cell(j.get("title", "")),
                    "company": sanitize_csv_cell(j.get("company", "")),
                    "location": sanitize_csv_cell(j.get("location", "")),
                    "work_type": sanitize_csv_cell(j.get("work_type", "")),
                    "salary": sanitize_csv_cell(j.get("salary", "")),
                    "visa_sponsorship": sanitize_csv_cell(j.get("visa_sponsorship", "")),
                    "contact_email": sanitize_csv_cell(j.get("contact_email", "")),
                    "matched_skills": sanitize_csv_cell(", ".join(r.get("matched_skills") or [])),
                    "missing_skills": sanitize_csv_cell(", ".join(r.get("missing_skills") or [])),
                    "verdict": sanitize_csv_cell(r.get("verdict", "")),
                    "scam_warnings": sanitize_csv_cell(" | ".join(j.get("scam_warnings") or [])),
                    "url": sanitize_csv_cell(sanitize_job_url(j.get("url", ""))),
                }
            )
        return StreamingResponse(
            iter([buf.getvalue().encode("utf-8-sig")]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=matched_jobs.csv"},
        )

    # ── Production Upgrades: CV Verifier, Consent Feedback, Source Health & Skill Demand ──
    @app.post("/api/jobs/verify-tailored-cv")
    def api_verify_tailored_cv(
        req: VerifyTailoredCVRequest,
        request: Request,
        response: Response,
        jh_session: str | None = Cookie(default=None),
    ):
        uid = _get_or_create_user_id(request, response, jh_session)
        run = db.get_run(req.run_id, uid)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found.")
        return verify_tailored_cv(run.get("resume_text") or "", req.tailored_cv).to_dict()

    @app.post("/api/feedback")
    def api_feedback(
        req: FeedbackRequest,
        request: Request,
        response: Response,
        jh_session: str | None = Cookie(default=None),
    ):
        if not req.consent:
            raise HTTPException(status_code=400, detail="Explicit user consent is required to store match feedback.")
        if req.label not in {"good", "bad"}:
            raise HTTPException(status_code=400, detail="Label must be 'good' or 'bad'.")
        uid = _get_or_create_user_id(request, response, jh_session)
        return db.record_match_feedback(uid, req.run_id, req.job_id, req.label, req.reason)

    @app.get("/api/health/sources")
    def api_source_health(request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        runs = db.list_runs_for_user(uid, limit=10)
        summary: dict[str, dict[str, int]] = {}
        for r in runs:
            for src in r.get("sources") or []:
                name = str(src.get("source", "unknown"))
                st = str(src.get("status", "unknown"))
                summary.setdefault(name, {})[st] = summary.get(name, {}).get(st, 0) + 1
        return {"sources": summary, "runs_inspected": len(runs)}

    @app.get("/api/analytics/skill-demand")
    def api_skill_demand(request: Request, response: Response, jh_session: str | None = Cookie(default=None)):
        uid = _get_or_create_user_id(request, response, jh_session)
        runs = db.list_runs_for_user(uid, limit=10)
        matched_counts: dict[str, int] = {}
        missing_counts: dict[str, int] = {}
        for r in runs:
            for item in (r.get("primary_jobs") or []) + (r.get("other_jobs") or []):
                for s in item.get("matched_skills") or []:
                    matched_counts[s] = matched_counts.get(s, 0) + 1
                for s in item.get("missing_skills") or []:
                    missing_counts[s] = missing_counts.get(s, 0) + 1
        return {
            "top_matched_skills": sorted(matched_counts.items(), key=lambda x: x[1], reverse=True)[:15],
            "top_missing_skills": sorted(missing_counts.items(), key=lambda x: x[1], reverse=True)[:15],
        }

    return app


app = create_app()
