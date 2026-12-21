"""Skill normalization (tech, non-tech, Urdu/Roman Urdu), whole-term matching, semantic groups, and JD extraction."""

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
    "c": "C",
    "c++": "C++",
    "cpp": "C++",
    "c#": "C#",
    "csharp": "C#",
    "r": "R",
    "r-lang": "R",
    "go": "Go",
    "golang": "Go",
    ".net": ".NET",
    "dotnet": ".NET",
    "asp.net": ".NET",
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
    # Multilingual / Roman Urdu & Urdu aliases
    "masnooi zahanat": "Artificial Intelligence",
    "مصنوعی ذہانت": "Artificial Intelligence",
    "data science": "Data Science",
    "ڈیٹا سائنس": "Data Science",
    "web development": "Web Development",
    "ویب ڈویلپمنٹ": "Web Development",
    "hisab kitab": "Accounting",
    "حساب کتاب": "Accounting",
    "tadrees": "Teaching",
    "تدریس": "Teaching",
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

# Related skill clusters for semantic/partial skill matching
SEMANTIC_SKILL_GROUPS: dict[str, set[str]] = {
    "deep_learning_frameworks": {"PyTorch", "TensorFlow", "Keras", "JAX"},
    "python_web_frameworks": {"FastAPI", "Django", "Flask"},
    "js_frontend_frameworks": {"React", "Next.js", "Vue", "Angular"},
    "relational_databases": {"PostgreSQL", "MySQL", "SQLite", "SQL Server"},
    "cloud_platforms": {"AWS", "Google Cloud", "Azure"},
    "containers_orchestration": {"Docker", "Kubernetes"},
    "bi_tools": {"Power BI", "Tableau", "Looker", "Excel"},
    "nlp_llm_stack": {"NLP", "LLMs", "RAG", "Hugging Face", "LangChain"},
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
    low = raw.lower()
    # Preserve leading dot for .NET before stripping punctuation
    key = low if low in SKILL_ALIASES else low.strip(" ,-")
    if key.endswith(".") and key not in SKILL_ALIASES:
        key = key.rstrip(".")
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


def compile_skill_pattern(skill: str) -> re.Pattern[str]:
    """Build a whole-term regex that handles C, C++, C#, R, Go, .NET without substring false positives."""
    norm = normalize_skill(skill)
    low = norm.lower()
    escaped = re.escape(low)

    # Special cases for single-letter or symbol-bearing tech terms:
    # - "c" must NOT match "c++", "c#", or letters inside words like "react"
    if low == "c":
        return re.compile(r"(?<![a-z0-9_+#.])c(?![a-z0-9_+#])", re.I)
    if low == "c++":
        return re.compile(r"(?<![a-z0-9_])c\+\+(?![a-z0-9_+])", re.I)
    if low == "c#":
        return re.compile(r"(?<![a-z0-9_])c#(?![a-z0-9_#])", re.I)
    if low == "r":
        # Avoid matching "R&D" or letters inside words; match standalone R (optionally R/Python, R, R.)
        return re.compile(r"(?<![a-z0-9_+#.])r(?![a-z0-9_+#&])", re.I)
    if low == "go":
        # Match "Go" / "Golang" as a standalone word (avoid "google", "mongo", "good", "going")
        return re.compile(r"(?<![a-z0-9_])(?:go|golang)(?![a-z0-9_])", re.I)
    if low == ".net":
        return re.compile(r"(?<![a-z0-9_])(?:\.net|dotnet)(?![a-z0-9_])", re.I)

    return re.compile(rf"(?<![a-z0-9_+#]){escaped}(?![a-z0-9_+#])", re.I)


def skill_matches_text(skill: str, text: str) -> bool:
    """Return True only when `skill` appears as a whole term in `text`."""
    if not skill or not text:
        return False
    return bool(compile_skill_pattern(skill).search(text))


def find_semantic_skill_matches(candidate_skills: list[str], job_text: str) -> list[tuple[str, str]]:
    """Find related skills in the same semantic cluster when an exact skill isn't present.

    Returns list of (candidate_skill, related_job_skill) tuples.
    """
    norm_cand = normalize_skill_list(candidate_skills)
    related_hits: list[tuple[str, str]] = []
    for cand in norm_cand:
        if skill_matches_text(cand, job_text):
            continue
        for group in SEMANTIC_SKILL_GROUPS.values():
            if cand in group:
                for peer in sorted(group):
                    if peer != cand and skill_matches_text(peer, job_text):
                        related_hits.append((cand, peer))
                        break
    return related_hits


def extract_key_jd_sections(description: str, max_chars: int = 2400) -> str:
    """Extract Responsibilities, Requirements, Qualifications, and Skills from a full JD within a token budget."""
    text = re.sub(r"\s+", " ", (description or "")).strip()
    if len(text) <= max_chars:
        return text

    matches = list(SECTION_HEADING_RE.finditer(text))
    if not matches:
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
