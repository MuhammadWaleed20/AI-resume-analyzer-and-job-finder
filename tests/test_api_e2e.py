from unittest.mock import patch

from fastapi.testclient import TestClient

from server import create_app
from src.models import JobItem, SourceStatus


def test_end_to_end_flow_and_public_mode_smtp_block(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("PUBLIC_MODE", "true")
    monkeypatch.setenv("APP_SECRET", "test-public-mode-secret-key-123456")
    db_file = str(tmp_path / "test.db")
    app = create_app(db_path=db_file)
    client = TestClient(app)

    # 1. Health check
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["public_mode"] is True

    # 2. Register user
    r = client.post("/api/auth/register", json={"email": "student@example.com", "password": "password123", "display_name": "Waleed"})
    assert r.status_code == 200

    # 3. Analyze sample CV (no upload needed)
    r = client.post("/api/analyze-cv", data={"sample_id": "ai_student"})
    assert r.status_code == 200
    body = r.json()
    run_id = body["run_id"]
    profile = body["profile"]
    assert body["health"]["overall_score"] > 0

    # 4. Run search with mocked source registry
    fake_job = JobItem(
        job_id="mock_1",
        portal="greenhouse",
        title="=AI Engineer",  # Tests CSV formula injection protection too!
        company="DemoCo",
        location="Remote",
        url="https://boards.greenhouse.io/democo/jobs/1",
        description="Looking for Python and NLP skills.",
    )
    fake_status = SourceStatus(source="greenhouse", status="success", jobs_found=1, duration_ms=10)
    with patch("src.pipeline.run_sources", return_value=([fake_job], [fake_status])):
        r = client.post(
            "/api/search",
            json={"run_id": run_id, "profile": profile, "sources": ["greenhouse"], "min_match": 65},
        )
        assert r.status_code == 200
        # Drain SSE stream so background worker finishes
        with client.stream("GET", f"/api/stream/{run_id}") as stream:
            events = list(stream.iter_lines())
        assert any("event: done" in line for line in events)

    # 5. CSV export escapes formula injection
    csv_resp = client.get(f"/api/export/{run_id}")
    assert csv_resp.status_code == 200
    assert "'=AI Engineer" in csv_resp.text

    # 6. Public mode blocks server-side SMTP
    smtp_resp = client.post(
        "/api/test-smtp",
        json={"smtp_host": "smtp.gmail.com", "smtp_port": 587, "smtp_user": "a@b.com", "smtp_password": "pw"},
    )
    assert smtp_resp.status_code == 403

    # 7. Tracker CRUD + Delete All Data
    tr = client.post("/api/tracker", json={"job_id": "mock_1", "title": "AI Engineer", "status": "applied"})
    assert tr.status_code == 200
    assert len(client.get("/api/tracker").json()["items"]) == 1

    del_resp = client.delete("/api/auth/delete-all-data")
    assert del_resp.status_code == 200
    assert del_resp.json()["runs_deleted"] >= 1
    assert len(client.get("/api/tracker").json()["items"]) == 0


def test_build_cv_from_skills_and_frameworks(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    app = create_app(db_path=str(tmp_path / "builder.db"))
    client = TestClient(app)

    res = client.post(
        "/api/build-cv",
        json={
            "full_name": "Ali Raza",
            "field": "Artificial Intelligence",
            "experience_level": "entry",
            "years_experience": 1.0,
            "location": "Islamabad, Pakistan",
            "skills": "Python, C++, NLP",
            "frameworks": "PyTorch, FastAPI, Docker",
            "experience": "Built an NLP document search project and interned for 3 months.",
            "target_roles": "AI Engineer, Python Developer",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert "PyTorch" in data["resume_text"]
    assert "FastAPI" in data["resume_text"]
    assert data["profile"]["skills"]

    dl = client.get(f"/api/runs/{data['run_id']}/download-cv")
    assert dl.status_code == 200
    assert "SKILLS & FRAMEWORKS" in dl.text
