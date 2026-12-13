# What I Learned Building AI Resume Analyzer & Job Finder v2.0

## 1. The Problem
Job seekers—especially students, fresh graduates, and non-tech professionals—waste hours checking scattered portals, guessing why they didn't get shortlisted, and rewriting applications. My v1 prototype worked for quick demos, but had real engineering flaws: silent `except: pass` failures, 450-character JD truncation, unvalidated LLM JSON, hardcoded company lists, in-memory state leaks, and no way to measure whether ranking was actually accurate.

## 2. Key Architecture & NLP Design Choices
- **Honest Pipeline Over Fake "Agent" Labels:** Instead of claiming an autonomous tool-calling loop when execution is deterministic, v2.0 uses a transparent, parallel multi-source pipeline (`src/pipeline.py`) with explicit per-source status (`success`, `empty`, `blocked`, `timeout`, `error`).
- **Two-Stage Retrieval + Verifiable Scoring:** All deduplicated jobs are shortlisted using embedding/TF-IDF cosine similarity (`src/llm/embeddings.py`), then the top candidates are scored across four explicit dimensions (`0.45*skills + 0.25*experience + 0.15*level + 0.15*location`). Every matched or missing skill requires a verbatim quote from the job description, which is programmatically verified (`verify_evidence_quotes`).
- **Prompt Injection & Data Safety:** CV and job descriptions are untrusted text. They are wrapped in explicit data delimiters, system prompts instruct the model to ignore embedded instructions, job URLs are restricted to `http`/`https`, CSV exports escape formula prefixes (`=`, `+`, `-`, `@`), and server-side SMTP is automatically disabled in `PUBLIC_MODE=true`.
- **Swappable LLM Providers & Caching:** Abstracting behind `LLMProvider` allows switching between Gemini (`google-genai`), local Ollama models, and a deterministic `MockProvider` for fast CI tests, with SQLite caching and token/cost tracking.

## 3. Evaluation & Limits
- Built a 50-pair cross-industry evaluation dataset (`eval/sample_dataset.jsonl`) and interactive labelling CLI (`eval/label_tool.py`) measuring **Precision@10** and **NDCG@10**.
- **Current Limits:** Public job boards frequently change markup or rate-limit requests; salary and visa sponsorship fields are only available when employers publish them; and LLM scores still depend on the quality of the scraped description.
