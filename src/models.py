"""Pydantic v2 data contracts for the entire job search assistant."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


ExperienceLevel = Literal["internship", "entry", "associate", "mid", "senior", "director", "executive"]
SourceState = Literal["success", "empty", "blocked", "timeout", "error"]
ScoringMethod = Literal["llm", "keyword_fallback"]
AppStatus = Literal["saved", "applied", "interview", "offer", "rejected"]


class CandidateProfile(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    field: str = "General"
    location: str = ""
    target_locations: list[str] = Field(default_factory=list)
    years_experience: float = 0.0
    experience_level: ExperienceLevel = "entry"
    target_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
    summary: str = ""

    @field_validator("experience_level", mode="before")
    @classmethod
    def _coerce_level(cls, v: object) -> str:
        s = str(v or "entry").strip().lower()
        mapping = {
            "intern": "internship",
            "fresh": "entry",
            "junior": "entry",
            "mid-level": "mid",
            "lead": "senior",
            "principal": "senior",
            "staff": "senior",
            "manager": "director",
            "vp": "executive",
            "c-level": "executive",
        }
        s = mapping.get(s, s)
        valid = {"internship", "entry", "associate", "mid", "senior", "director", "executive"}
        return s if s in valid else "entry"


class SourceStatus(BaseModel):
    source: str
    status: SourceState
    jobs_found: int = 0
    duration_ms: int = 0
    detail: str = ""
    widened_suggestion: str = ""


class JobItem(BaseModel):
    job_id: str
    portal: str
    title: str
    company: str = ""
    location: str = ""
    posted_date: str = ""
    work_type: str = ""  # remote | hybrid | onsite | ""
    seniority: str = ""
    salary: str = ""
    visa_sponsorship: bool | None = None
    contact_email: str = ""
    url: str = ""
    description: str = ""
    key_sections: str = ""
    search_query: str = ""
    scam_warnings: list[str] = Field(default_factory=list)


class EvidenceQuote(BaseModel):
    skill: str
    status: Literal["matched", "missing"]
    quote: str = ""
    verified: bool = False


class ScoreBreakdown(BaseModel):
    skills_score: int = 0
    experience_score: int = 0
    level_score: int = 0
    location_score: int = 0
    formula: str = "0.45*skills + 0.25*experience + 0.15*level + 0.15*location"


class RankedJob(BaseModel):
    match_score: int
    scoring_method: ScoringMethod = "llm"
    is_ai_verdict: bool = True
    bucket: str = "other"  # ai_verified | similarity_only | other
    breakdown: ScoreBreakdown = Field(default_factory=ScoreBreakdown)
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    evidence: list[EvidenceQuote] = Field(default_factory=list)
    verdict: str = ""
    resume_tweaks: list[str] = Field(default_factory=list)
    interview_focus: list[str] = Field(default_factory=list)
    job: JobItem


class CVHealthIssue(BaseModel):
    category: str  # missing_section | weak_bullet | no_metrics | ats_layout | clarity
    severity: Literal["high", "medium", "low"] = "medium"
    issue: str
    suggestion: str
    why_it_matters: str


class CVHealthReport(BaseModel):
    overall_score: int = 0
    strengths: list[str] = Field(default_factory=list)
    issues: list[CVHealthIssue] = Field(default_factory=list)


class TailoredCVSection(BaseModel):
    section: str
    before: str
    after: str
    reason: str


class TailoredCVDraft(BaseModel):
    summary_before: str = ""
    summary_after: str = ""
    changes: list[TailoredCVSection] = Field(default_factory=list)
    note: str = "Only reordered and reworded real facts from your CV. No skills or achievements were invented."


class ApplicationDraft(BaseModel):
    subject: str
    email_body: str
    cover_letter: str
    resume_tweaks: list[str] = Field(default_factory=list)
    interview_focus: list[str] = Field(default_factory=list)
    language: str = "en"
    tone: str = "professional"


class SkillGapItem(BaseModel):
    skill: str
    frequency: int
    priority: int
    reason: str
    project_idea: str


class SkillGapReport(BaseModel):
    total_jobs_analyzed: int = 0
    gaps: list[SkillGapItem] = Field(default_factory=list)


class InterviewQuestion(BaseModel):
    question: str
    category: str  # technical | behavioral | role_specific
    why_asked: str


class InterviewFeedback(BaseModel):
    score: int
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    sample_better_points: list[str] = Field(default_factory=list)


class TrackedApplication(BaseModel):
    id: str
    job_id: str
    title: str
    company: str = ""
    portal: str = ""
    url: str = ""
    status: AppStatus = "saved"
    notes: str = ""
    applied_date: str = ""
    follow_up_date: str = ""
    updated_at: str = ""


class CVBuilderInput(BaseModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    field: str = ""
    experience_level: str = "entry"
    years_experience: float = 0.0
    target_roles: str = ""
    headline: str = ""
    education: str = ""
    experience: str = ""
    projects: str = ""
    skills: str = ""
    frameworks: str = ""
