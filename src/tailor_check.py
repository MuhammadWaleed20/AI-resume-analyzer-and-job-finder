"""Grounding check for tailored CVs: flags skills, metrics, or employers absent from the original CV."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from src.skills_normalizer import SKILL_ALIASES, normalize_skill, skill_matches_text

METRIC_RE = re.compile(r"\b\d+(?:[.,]\d+)?(?:%|\s*[kKmMbB+])?")
EMPLOYER_RE = re.compile(
    r"\b(?:at|@)\s+([A-Z][A-Za-z0-9&.\-]*(?:\s+[A-Z][A-Za-z0-9&.\-]*){0,3})\b"
)


@dataclass
class CVGroundingReport:
    is_grounded: bool
    unverified_skills: list[str] = field(default_factory=list)
    unverified_numbers: list[str] = field(default_factory=list)
    unverified_employers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "is_grounded": self.is_grounded,
            "unverified_skills": self.unverified_skills,
            "unverified_numbers": self.unverified_numbers,
            "unverified_employers": self.unverified_employers,
        }


def verify_tailored_cv(original_cv: str, tailored_cv: str) -> CVGroundingReport:
    """Compare tailored_cv against original_cv and flag ungrounded skills, numbers, and employers."""
    orig = original_cv or ""
    tailored = tailored_cv or ""

    canonical_skills = sorted(set(SKILL_ALIASES.values()))
    unverified_skills: list[str] = []
    for skill in canonical_skills:
        if skill_matches_text(skill, tailored) and not skill_matches_text(skill, orig):
            norm = normalize_skill(skill)
            if norm not in unverified_skills:
                unverified_skills.append(norm)

    orig_nums = {m.group(0).lower().strip() for m in METRIC_RE.finditer(orig)}
    unverified_numbers: list[str] = []
    for m in METRIC_RE.finditer(tailored):
        val = m.group(0).strip()
        if val.lower() not in orig_nums and val not in unverified_numbers:
            unverified_numbers.append(val)

    orig_low = orig.lower()
    unverified_employers: list[str] = []
    for m in EMPLOYER_RE.finditer(tailored):
        emp = m.group(1).strip()
        if emp.lower() not in orig_low and emp not in unverified_employers:
            unverified_employers.append(emp)

    is_grounded = not (unverified_skills or unverified_numbers or unverified_employers)
    return CVGroundingReport(
        is_grounded=is_grounded,
        unverified_skills=unverified_skills,
        unverified_numbers=unverified_numbers,
        unverified_employers=unverified_employers,
    )
