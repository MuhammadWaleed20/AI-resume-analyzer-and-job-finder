"""Pydantic schemas for the JobHunt AI Agent Pro."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CandidateProfile(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    years_experience: float = 0.0
    experience_level: str = "entry"  # internship | entry | associate | mid | director | executive
    target_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
    summary: str = ""


class JobItem(BaseModel):
    job_id: str
    portal: str  # linkedin | indeed | remoteok | remotive | himalayas | wwr | greenhouse | rozee
    title: str
    company: str = ""
    location: str = ""
    posted_date: str = ""
    work_type: str = ""
    seniority: str = ""
    salary: str = ""
    contact_email: str = ""
    url: str = ""
    description: str = ""
    search_query: str = ""


class RankedJob(BaseModel):
    match_score: int
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    ai_verdict: str = ""
    job: JobItem
