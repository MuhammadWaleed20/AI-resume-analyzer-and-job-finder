"""Deterministic offline LLM provider for automated testing and zero-key local demos."""

from __future__ import annotations

import json
import re
from typing import Any

from src.llm.base import LLMProvider


class MockProvider(LLMProvider):
    provider_name = "mock"

    def __init__(self, model: str = "mock-deterministic-v1", db: Any | None = None, user_id: str = "") -> None:
        super().__init__(model=model, db=db, user_id=user_id)
        self.usage.input_cost_per_m = 0.0
        self.usage.output_cost_per_m = 0.0

    def _generate_raw(self, prompt: str, system_instruction: str = "", json_mode: bool = True) -> tuple[str, int, int]:
        low = prompt.lower()

        if '"search_queries"' in prompt and '"experience_level"' in prompt:
            # CV Analysis
            is_accounting = "account" in low or "ifrs" in low or "audit" in low
            is_marketing = "marketing" in low or "seo" in low or "google analytics" in low
            if is_accounting:
                out = {
                    "name": "Amina Tariq",
                    "email": "amina.sample@example.com",
                    "phone": "+92-300-0000001",
                    "field": "Accounting & Finance",
                    "location": "Lahore, Pakistan",
                    "target_locations": ["Lahore, Pakistan", "Remote"],
                    "years_experience": 2.0,
                    "experience_level": "associate",
                    "target_roles": ["Financial Accountant", "Audit Associate"],
                    "skills": ["IFRS", "Excel", "QuickBooks", "Financial Modeling", "Taxation"],
                    "search_queries": ["Financial Accountant", "Audit Associate"],
                    "summary": "Detail-oriented accounting graduate with 2 years of experience in IFRS reporting, reconciliations, and audit preparation.",
                }
            elif is_marketing:
                out = {
                    "name": "Bilal Hassan",
                    "email": "bilal.sample@example.com",
                    "phone": "+92-300-0000002",
                    "field": "Marketing",
                    "location": "Karachi, Pakistan",
                    "target_locations": ["Karachi, Pakistan", "Remote"],
                    "years_experience": 1.5,
                    "experience_level": "entry",
                    "target_roles": ["Digital Marketing Specialist", "SEO Analyst"],
                    "skills": ["SEO", "Google Analytics", "Meta Ads", "Content Strategy", "Copywriting"],
                    "search_queries": ["Digital Marketing", "SEO Specialist"],
                    "summary": "Digital marketer experienced in SEO growth, paid social campaigns, and GA4 performance analytics.",
                }
            else:
                out = {
                    "name": "Sara Ahmed",
                    "email": "sara.sample@example.com",
                    "phone": "+92-300-0000000",
                    "field": "Artificial Intelligence & Software",
                    "location": "Islamabad, Pakistan",
                    "target_locations": ["Islamabad, Pakistan", "Remote"],
                    "years_experience": 1.5,
                    "experience_level": "entry",
                    "target_roles": ["AI Engineer", "NLP Engineer", "Python Developer"],
                    "skills": ["Python", "C++", "NLP", "LLMs", "PyTorch", "FastAPI", "RAG", "SQL"],
                    "search_queries": ["AI Engineer", "NLP Engineer", "Python Developer"],
                    "summary": "BS Artificial Intelligence student with hands-on experience in Python, C++, NLP, and production LLM/RAG applications.",
                }
            return json.dumps(out), 250, 120

        if '"overall_score"' in prompt and '"issues"' in prompt:
            out = {
                "overall_score": 78,
                "strengths": [
                    "Clear technical and domain skills section",
                    "Relevant project experience aligned with target roles",
                ],
                "issues": [
                    {
                        "category": "no_metrics",
                        "severity": "medium",
                        "issue": "Some bullet points describe responsibilities without measurable outcomes.",
                        "suggestion": "Add concrete numbers (e.g., latency reduced by 30%, accuracy improved from 78% to 89%).",
                        "why_it_matters": "Recruiters scan CVs in 10 seconds and prioritize verifiable impact.",
                    }
                ],
            }
            return json.dumps(out), 200, 110

        if '"cover_letter"' in prompt and '"email_body"' in prompt:
            is_urdu = "language: ur" in low or "urdu" in low
            if is_urdu:
                out = {
                    "subject": "ملازمت کی درخواست — AI Engineer",
                    "email_body": "محترم ہائرنگ ٹیم،\n\nمیں اس پوزیشن کے لیے درخواست دے رہا ہوں۔ میرا سی وی منسلک ہے۔\n\nوالسلام",
                    "cover_letter": "محترم ہائرنگ ٹیم،\n\nمجھے اس عہدے میں گہری دلچسپی ہے اور میرا تجربہ آپ کی ضروریات سے مطابقت رکھتا ہے۔",
                    "resume_tweaks": ["نمایاں پروجیکٹس کو اوپر رکھیں۔"],
                    "interview_focus": ["بنیادی مہارتوں اور عملی پروجیکٹس پر تیاری کریں۔"],
                    "language": "ur",
                    "tone": "professional",
                }
            else:
                out = {
                    "subject": "Application for Role - Candidate",
                    "email_body": "Hello Hiring Team,\n\nI am applying for this position based on my relevant skills and project experience.\n\nMy CV is attached for your review. I would welcome a brief conversation.\n\nBest regards,\nCandidate",
                    "cover_letter": "Dear Hiring Team,\n\nI am writing to apply for this role. My background aligns with your key requirements, and I have delivered measurable results in similar projects.\n\nThank you for your time and consideration.\n\nSincerely,\nCandidate",
                    "resume_tweaks": [
                        "Move your most relevant project to the top of the Projects section.",
                        "Mirror the exact skill names listed in the job description where you genuinely have them.",
                    ],
                    "interview_focus": [
                        "Walk through a real project from your CV end-to-end.",
                        "Expect practical questions on core requirements from the job description.",
                    ],
                    "language": "en",
                    "tone": "professional",
                }
            return json.dumps(out), 200, 140

        if '"summary_before"' in prompt and '"changes"' in prompt:
            out = {
                "summary_before": "Original summary from CV.",
                "summary_after": "Reworded summary highlighting existing relevant skills from your CV.",
                "changes": [
                    {
                        "section": "Projects",
                        "before": "Built a job search project using Python.",
                        "after": "Built a Python job search assistant with FastAPI and structured evaluation.",
                        "reason": "Highlights real stack details already in your CV that match the role.",
                    }
                ],
                "note": "Only reordered and reworded real facts from your CV. No skills or achievements were invented.",
            }
            return json.dumps(out), 220, 120

        if '"questions"' in prompt:
            out = {
                "questions": [
                    {
                        "question": "Walk me through the architecture of the most relevant project on your CV.",
                        "category": "technical",
                        "why_asked": "Verifies hands-on ownership and system design thinking.",
                    },
                    {
                        "question": "Tell me about a time a technical or project assumption failed and how you fixed it.",
                        "category": "behavioral",
                        "why_asked": "Assesses debugging discipline and communication.",
                    },
                ]
            }
            return json.dumps(out), 180, 90

        if '"sample_better_points"' in prompt:
            out = {
                "score": 82,
                "strengths": ["Clear structure and directly addressed the question."],
                "improvements": ["Add one measurable outcome or metric from your real experience."],
                "sample_better_points": ["State the problem, your specific action, and the measured result."],
            }
            return json.dumps(out), 160, 80

        if '"results"' in prompt and '"skills_score"' in prompt:
            # Batch scoring response — extract job_ids from prompt
            jids = re.findall(r'"job_id":\s*"([^"]+)"', prompt)
            results = []
            for jid in jids:
                results.append(
                    {
                        "job_id": jid,
                        "skills_score": 82,
                        "experience_score": 78,
                        "level_score": 85,
                        "location_score": 80,
                        "matched_skills": ["Python", "NLP"],
                        "missing_skills": ["Kubernetes"],
                        "evidence": [
                            {"skill": "Python", "status": "matched", "quote": "Python"},
                        ],
                        "verdict": "Strong alignment on core skills and experience level.",
                        "resume_tweaks": ["Highlight your most relevant project first."],
                        "interview_focus": ["Core fundamentals and system design."],
                    }
                )
            return json.dumps({"results": results}), 300, 180

        return json.dumps({}), 50, 10
