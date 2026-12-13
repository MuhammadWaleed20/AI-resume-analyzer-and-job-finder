"""Skill normalization (tech & non-tech) and structured JD section extraction."""

from __future__ import annotations

import re

SKILL_ALIASES: dict[str, str] = {
    # Programming & Web
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ecmascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "py": "Python",
    "python3": "Python",
    "python": "Python",
    "c++": "C++",
    "cpp": "C++",
    "c#": "C#",
    "csharp": "C#",
    "golang": "Go",
    "reactjs": "React",
    "react.js": "React",
    "nextjs": "Next.js",
    "next.js": "Next.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "fastapi": "FastAPI",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud",
    "google cloud platform": "Google Cloud",
    # AI / NLP / Data
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "dl": "Deep Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "natural language processing": "NLP",
    "llm": "LLMs",
    "llms": "LLMs",
    "large language models": "LLMs",
    "rag": "RAG",
    "retrieval augmented generation": "RAG",
    "pytorch": "PyTorch",
    "tf": "TensorFlow",
    "tensorflow": "TensorFlow",
    "sklearn": "scikit-learn",
    "scikit learn": "scikit-learn",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    # Accounting, Finance, Business, Marketing, Design, Healthcare, Engineering
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "excel": "Excel",
    "quickbooks": "QuickBooks",
    "ifrs": "IFRS",
    "gaap": "GAAP",
    "financial modeling": "Financial Modeling",
    "seo": "SEO",
    "search engine optimization": "SEO",
    "sem": "SEM",
    "ga4": "Google Analytics",
    "google analytics": "Google Analytics",
    "meta ads": "Meta Ads",
    "facebook ads": "Meta Ads",
    "figma": "Figma",
    "adobe photoshop": "Photoshop",
    "photoshop": "Photoshop",
    "autocad": "AutoCAD",
    "solidworks": "SolidWorks",
    "matlab": "MATLAB",
    "curriculum design": "Curriculum Design",
    "lesson planning": "Lesson Planning",
    "patient care": "Patient Care",
    "ehr": "EHR",
    "electronic health records": "EHR",
}

SECTION_HEADING_RE = re.compile(
    r"(responsibilities|what you['’]ll do|requirements|qualifications|what we['’]re looking for|"
    r"skills|must have|nice to have|experience|about the role|role overview)",
    re.I,
)


def normalize_skill(skill: str) -> str:
    raw = re.sub(r"\s+", " ", (skill or "").strip())
    if not raw:
        return ""
    key = raw.lower().strip(" .,-")
    return SKILL_ALIASES.get(key, raw)


def normalize_skill_list(skills: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for s in skills:
        norm = normalize_skill(s)
        low = norm.lower()
        if norm and low not in seen:
            seen.add(low)
            out.append(norm)
    return out


def extract_key_jd_sections(description: str, max_chars: int = 2400) -> str:
    """Extract Responsibilities, Requirements, Qualifications, and Skills from a full JD within a token budget."""
    text = re.sub(r"\s+", " ", (description or "")).strip()
    if len(text) <= max_chars:
        return text

    # Split into sentences/chunks and prioritize chunks around key section headings
    matches = list(SECTION_HEADING_RE.finditer(text))
    if not matches:
        # Take beginning + middle-end (where requirements usually sit)
        head = text[: int(max_chars * 0.55)]
        tail = text[int(len(text) * 0.45) : int(len(text) * 0.45) + int(max_chars * 0.45)]
        return f"{head} ... {tail}"[:max_chars]

    segments: list[str] = [text[:350]]
    used = len(segments[0])
    for m in matches:
        if used >= max_chars:
            break
        start = max(0, m.start() - 40)
        end = min(len(text), m.start() + 650)
        chunk = text[start:end].strip()
        if chunk and chunk not in segments:
            remaining = max_chars - used
            segments.append(chunk[:remaining])
            used += len(segments[-1])

    return "\n".join(segments)[:max_chars]
