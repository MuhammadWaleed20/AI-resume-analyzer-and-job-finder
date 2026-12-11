"""Analyze resume text to extract skills, roles, experience level, and location."""

from __future__ import annotations

import datetime as dt
import json
import os
import re

from src.models import ResumeProfile

SKILL_TAXONOMY: dict[str, list[str]] = {
    # Languages
    "Python": [r"\bpython\b"],
    "JavaScript": [r"\bjavascript\b", r"\bjs\b"],
    "TypeScript": [r"\btypescript\b", r"\bts\b"],
    "Java": [r"\bjava\b"],
    "C++": [r"\bc\+\+\b", r"\bcpp\b"],
    "C#": [r"\bc#", r"\bcsharp\b"],
    "Go": [r"\bgolang\b", r"\bgo\s+lang\b"],
    "Rust": [r"\brust\b"],
    "PHP": [r"\bphp\b"],
    "Ruby": [r"\bruby\b"],
    "SQL": [r"\bsql\b"],
    "R": [r"\br\s+programming\b", r"\brstudio\b"],
    "Bash": [r"\bbash\b", r"\bshell\s+scripting\b"],
    "Swift": [r"\bswift\b"],
    "Kotlin": [r"\bkotlin\b"],
    "Dart": [r"\bdart\b"],
    # Web & Backend
    "FastAPI": [r"\bfastapi\b"],
    "Django": [r"\bdjango\b"],
    "Flask": [r"\bflask\b"],
    "Node.js": [r"\bnode\.?js\b"],
    "Express": [r"\bexpress\.?js\b"],
    "React": [r"\breact\.?js\b", r"\breact\b"],
    "Next.js": [r"\bnext\.?js\b"],
    "Vue": [r"\bvue\.?js\b"],
    "Angular": [r"\bangular\b"],
    "Tailwind CSS": [r"\btailwind\b"],
    "HTML/CSS": [r"\bhtml5?\b", r"\bcss3?\b"],
    "REST API": [r"\brest(?:ful)?\s*api\b"],
    "GraphQL": [r"\bgraphql\b"],
    "Spring Boot": [r"\bspring\s*boot\b"],
    "Laravel": [r"\blaravel\b"],
    "Flutter": [r"\bflutter\b"],
    "React Native": [r"\breact\s+native\b"],
    "Streamlit": [r"\bstreamlit\b"],
    # Data, AI & Scraping
    "Machine Learning": [r"\bmachine\s+learning\b"],
    "Deep Learning": [r"\bdeep\s+learning\b"],
    "NLP": [r"\bnlp\b", r"\bnatural\s+language\s+processing\b"],
    "LLMs": [r"\bllms?\b", r"\blarge\s+language\s+models?\b"],
    "RAG": [r"\brag\b", r"\bretrieval[- ]augmented\b"],
    "LangChain": [r"\blangchain\b"],
    "PyTorch": [r"\bpytorch\b"],
    "TensorFlow": [r"\btensorflow\b"],
    "Scikit-Learn": [r"\bscikit[- ]learn\b", r"\bsklearn\b"],
    "Pandas": [r"\bpandas\b"],
    "NumPy": [r"\bnumpy\b"],
    "Power BI": [r"\bpower\s*bi\b"],
    "Tableau": [r"\btableau\b"],
    "Apache Spark": [r"\bpyspark\b", r"\bapache\s+spark\b"],
    "Apache Airflow": [r"\bairflow\b"],
    "dbt": [r"\bdbt\b"],
    "Web Scraping": [r"\bweb\s+scrap(?:ing|er)\b", r"\bcrawling\b"],
    "Playwright": [r"\bplaywright\b"],
    "Selenium": [r"\bselenium\b"],
    "Scrapy": [r"\bscrapy\b"],
    "BeautifulSoup": [r"\bbeautifulsoup\b", r"\bbs4\b"],
    # Databases
    "PostgreSQL": [r"\bpostgres(?:ql)?\b"],
    "MySQL": [r"\bmysql\b"],
    "SQLite": [r"\bsqlite3?\b"],
    "MongoDB": [r"\bmongodb\b"],
    "Redis": [r"\bredis\b"],
    "Elasticsearch": [r"\belasticsearch\b"],
    "Firebase": [r"\bfirebase\b"],
    "Supabase": [r"\bsupabase\b"],
    # DevOps & Cloud
    "Docker": [r"\bdocker\b"],
    "Kubernetes": [r"\bkubernetes\b", r"\bk8s\b"],
    "AWS": [r"\baws\b", r"\bamazon\s+web\s+services\b"],
    "Azure": [r"\bazure\b"],
    "GCP": [r"\bgcp\b", r"\bgoogle\s+cloud\b"],
    "Terraform": [r"\bterraform\b"],
    "CI/CD": [r"\bci/cd\b", r"\bgithub\s+actions\b", r"\bjenkins\b"],
    "Linux": [r"\blinux\b", r"\bubuntu\b"],
    "Git": [r"\bgit\b", r"\bgithub\b"],
    # QA / Product / Design
    "Pytest": [r"\bpytest\b"],
    "Cypress": [r"\bcypress\b"],
    "Figma": [r"\bfigma\b"],
    "Agile/Scrum": [r"\bagile\b", r"\bscrum\b"],
    "Jira": [r"\bjira\b"],
    "Excel": [r"\bexcel\b"],
}

ROLE_PATTERNS: list[tuple[str, list[str]]] = [
    ("AI / ML Engineer", [r"\bai\s+engineer\b", r"\bmachine\s+learning\s+engineer\b", r"\bml\s+engineer\b", r"\bllm\b", r"\brag\b"]),
    ("Data Engineer", [r"\bdata\s+engineer\b", r"\betl\b", r"\bairflow\b", r"\bpyspark\b"]),
    ("Data Scientist", [r"\bdata\s+scientist\b", r"\bpredictive\s+modeling\b"]),
    ("Data Analyst", [r"\bdata\s+analyst\b", r"\bbusiness\s+analyst\b", r"\bpower\s*bi\b", r"\btableau\b"]),
    ("Python Developer", [r"\bpython\s+developer\b", r"\bpython\s+engineer\b", r"\bfastapi\b", r"\bdjango\b"]),
    ("Backend Engineer", [r"\bbackend\s+(?:developer|engineer)\b", r"\bback[- ]end\b"]),
    ("Frontend Developer", [r"\bfrontend\s+(?:developer|engineer)\b", r"\bfront[- ]end\b", r"\breact\b", r"\bnext\.?js\b"]),
    ("Full Stack Developer", [r"\bfull[- ]?stack\b"]),
    ("Web Scraping Engineer", [r"\bweb\s+scrap(?:ing|er)\b", r"\bscrapy\b", r"\bplaywright\b", r"\bautomation\s+engineer\b"]),
    ("DevOps Engineer", [r"\bdevops\b", r"\bsite\s+reliability\b", r"\bsre\b", r"\bcloud\s+engineer\b"]),
    ("Mobile App Developer", [r"\bflutter\b", r"\breact\s+native\b", r"\bandroid\s+developer\b", r"\bios\s+developer\b"]),
    ("QA Automation Engineer", [r"\bqa\s+(?:engineer|automation)\b", r"\btest\s+automation\b", r"\bcypress\b"]),
    ("Software Engineer", [r"\bsoftware\s+engineer\b", r"\bsoftware\s+developer\b"]),
]

KNOWN_LOCATIONS = [
    "Islamabad", "Rawalpindi", "Lahore", "Karachi", "Faisalabad", "Peshawar", "Multan", "Pakistan",
    "Dubai", "Abu Dhabi", "UAE", "Riyadh", "Saudi Arabia", "Doha", "Qatar",
    "London", "Manchester", "United Kingdom", "UK",
    "Berlin", "Munich", "Germany", "Amsterdam", "Netherlands", "Dublin", "Ireland",
    "Toronto", "Vancouver", "Canada",
    "New York", "San Francisco", "Austin", "Seattle", "United States", "USA",
    "Bengaluru", "Bangalore", "Mumbai", "Delhi", "Hyderabad", "India",
    "Singapore", "Sydney", "Melbourne", "Australia",
]


def extract_skills(text: str) -> list[str]:
    lowered = text.lower()
    found: list[str] = []
    for skill, patterns in SKILL_TAXONOMY.items():
        if any(re.search(pat, lowered) for pat in patterns):
            found.append(skill)
    return found


def extract_email(text: str) -> str:
    match = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    return match.group(0) if match else ""


def extract_name(text: str) -> str:
    for line in text.splitlines()[:6]:
        cleaned = line.strip()
        if not cleaned or "@" in cleaned or "http" in cleaned.lower():
            continue
        if any(ch.isdigit() for ch in cleaned):
            continue
        words = cleaned.split()
        if 2 <= len(words) <= 4 and all(w[0].isalpha() for w in words):
            return cleaned
    return ""


def extract_location(text: str) -> str:
    header = "\n".join(text.splitlines()[:15])
    for loc in KNOWN_LOCATIONS:
        if re.search(rf"\b{re.escape(loc)}\b", header, re.IGNORECASE):
            return loc
    for loc in KNOWN_LOCATIONS:
        if re.search(rf"\b{re.escape(loc)}\b", text, re.IGNORECASE):
            return loc
    return ""


def estimate_years_experience(text: str) -> float:
    lowered = text.lower()
    explicit = re.findall(
        r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[a-z]+\s+){0,2}experience",
        lowered,
    )
    if explicit:
        vals = [float(x) for x in explicit if float(x) <= 35]
        if vals:
            return max(vals)

    current_year = dt.date.today().year
    ranges = re.findall(r"(20\d{2}|19\d{2})\s*[-–—to]+\s*(20\d{2}|present|current|now)", lowered)
    total_years = 0.0
    for start_s, end_s in ranges:
        start_y = int(start_s)
        end_y = current_year if end_s in {"present", "current", "now"} else int(end_s)
        if 1990 <= start_y <= end_y <= current_year + 1:
            span = end_y - start_y
            if 0 < span <= 15:
                total_years += span
    if total_years > 0:
        return min(round(total_years, 1), 20.0)
    return 0.0


def classify_experience_level(text: str, years: float) -> str:
    lowered = text.lower()
    if years == 0 and any(k in lowered for k in ("intern", "internship", "undergraduate", "fresh graduate", "student")):
        return "internship" if "intern" in lowered else "entry"
    if years < 1.5:
        return "entry"
    if years < 3.5:
        return "associate"
    if years < 8.0:
        return "mid"
    if years < 12.0:
        return "director"
    return "executive"


def infer_target_roles(text: str, skills: list[str]) -> list[str]:
    lowered = text.lower()
    scored: list[tuple[int, str]] = []
    for role, patterns in ROLE_PATTERNS:
        hits = sum(1 for pat in patterns if re.search(pat, lowered))
        if hits:
            scored.append((hits, role))
    scored.sort(key=lambda x: x[0], reverse=True)
    roles = [role for _, role in scored[:3]]

    if not roles:
        skill_set = set(skills)
        if "Python" in skill_set:
            roles.append("Python Developer")
        elif {"React", "JavaScript", "TypeScript"} & skill_set:
            roles.append("Frontend Developer")
        else:
            roles.append("Software Engineer")
    return roles


def build_search_queries(roles: list[str], skills: list[str], level: str) -> list[str]:
    queries: list[str] = []
    prefix = "Junior " if level in {"internship", "entry"} else ("Senior " if level in {"director", "executive"} else "")

    for role in roles[:2]:
        q = f"{prefix}{role}".strip()
        if q not in queries:
            queries.append(q)

    if skills:
        top_skills = " ".join(skills[:2])
        q_skill = f"{top_skills} Developer"
        if q_skill not in queries:
            queries.append(q_skill)

    return queries[:3]


def _try_llm_refinement(text: str, base_profile: ResumeProfile) -> ResumeProfile:
    """Optional Gemini or OpenAI enrichment if API key is set in .env."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not gemini_key and not openai_key:
        return base_profile

    prompt = (
        "Extract structured job-search metadata from this resume. Return ONLY valid JSON with keys: "
        "candidate_name (str), location (str), years_experience (float), "
        "experience_level (one of: internship, entry, associate, mid, director, executive), "
        "target_roles (list of 2-3 concise job titles), skills (list of technical skills), "
        "search_queries (list of 2-3 LinkedIn search queries).\n\nRESUME:\n" + text[:6000]
    )

    try:
        import requests

        if gemini_key:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={gemini_key}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=20,
            )
            resp.raise_for_status()
            raw_json = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            mode = "gemini"
        else:
            resp = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {openai_key}"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [{"role": "user", "content": prompt}],
                    "response_format": {"type": "json_object"},
                },
                timeout=20,
            )
            resp.raise_for_status()
            raw_json = resp.json()["choices"][0]["message"]["content"]
            mode = "openai"

        cleaned = re.sub(r"^```(?:json)?|```$", "", raw_json.strip(), flags=re.MULTILINE).strip()
        data = json.loads(cleaned)

        merged_skills = list(dict.fromkeys(base_profile.skills + [str(s) for s in data.get("skills", [])]))
        return ResumeProfile(
            raw_text=base_profile.raw_text,
            candidate_name=data.get("candidate_name") or base_profile.candidate_name,
            email=base_profile.email,
            location=data.get("location") or base_profile.location,
            remote_preferred=base_profile.remote_preferred,
            years_experience=float(data.get("years_experience", base_profile.years_experience)),
            experience_level=data.get("experience_level") or base_profile.experience_level,
            target_roles=data.get("target_roles") or base_profile.target_roles,
            skills=merged_skills,
            search_queries=data.get("search_queries") or base_profile.search_queries,
            analysis_mode=mode,
        )
    except Exception:
        return base_profile


def analyze_resume(text: str, use_llm: bool = True) -> ResumeProfile:
    """Analyze resume text offline, optionally enriched with an LLM if configured."""
    skills = extract_skills(text)
    years = estimate_years_experience(text)
    level = classify_experience_level(text, years)
    roles = infer_target_roles(text, skills)
    location = extract_location(text)
    queries = build_search_queries(roles, skills, level)

    profile = ResumeProfile(
        raw_text=text,
        candidate_name=extract_name(text),
        email=extract_email(text),
        location=location,
        remote_preferred="remote" in text.lower() or not location,
        years_experience=years,
        experience_level=level,
        target_roles=roles,
        skills=skills,
        search_queries=queries,
        analysis_mode="offline",
    )
    return _try_llm_refinement(text, profile) if use_llm else profile
