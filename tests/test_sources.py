from unittest.mock import patch

from src.sources.ashby import AshbyAdapter
from src.sources.base import SearchRequest
from src.sources.greenhouse import GreenhouseAdapter
from src.sources.http_client import HttpResponse
from src.sources.lever import LeverAdapter
from src.sources.linkedin import LinkedInAdapter


def test_greenhouse_adapter_parses_sample_json():
    sample = {
        "jobs": [
            {
                "id": 101,
                "title": "NLP Engineer",
                "location": {"name": "Remote"},
                "updated_at": "2026-12-01T10:00:00Z",
                "absolute_url": "https://boards.greenhouse.io/demo/jobs/101",
                "content": "<p>Requirements: Python and PyTorch. Apply at jobs@demo.com</p>",
            }
        ]
    }
    with patch("src.sources.greenhouse.http_get", return_value=HttpResponse(True, 200, "ok", json_data=sample)):
        res = GreenhouseAdapter().search(SearchRequest(queries=["NLP"], custom_boards={"greenhouse": ["demo"]}))
    assert res.status.status == "success"
    assert len(res.jobs) == 1
    assert res.jobs[0].contact_email == "jobs@demo.com"


def test_lever_adapter_parses_sample_json():
    sample = [
        {
            "id": "abc",
            "text": "Financial Accountant",
            "categories": {"location": "Remote"},
            "workplaceType": "remote",
            "hostedUrl": "https://jobs.lever.co/demo/abc",
            "description": "<p>IFRS and Excel reporting</p>",
            "additional": "",
        }
    ]
    with patch("src.sources.lever.http_get", return_value=HttpResponse(True, 200, "ok", json_data=sample)):
        res = LeverAdapter().search(SearchRequest(queries=["Accountant"], custom_boards={"lever": ["demo"]}))
    assert res.status.status == "success"
    assert res.jobs[0].title == "Financial Accountant"


def test_ashby_adapter_parses_sample_json():
    sample = {
        "jobs": [
            {
                "id": "ash1",
                "title": "AI Product Engineer",
                "location": "New York",
                "workplaceType": "Hybrid",
                "publishedAt": "2026-12-10T00:00:00Z",
                "jobUrl": "https://jobs.ashbyhq.com/demo/ash1",
                "descriptionPlain": "Build LLM features with Python.",
                "compensation": {"compensationTierSummary": "$140k - $170k"},
            }
        ]
    }
    with patch("src.sources.ashby.http_get", return_value=HttpResponse(True, 200, "ok", json_data=sample)):
        res = AshbyAdapter().search(SearchRequest(queries=["AI"], custom_boards={"ashby": ["demo"]}))
    assert res.status.status == "success"
    assert res.jobs[0].salary == "$140k - $170k"


def test_linkedin_never_widens_filters_silently():
    empty_html = "<html><body><ul></ul></body></html>"
    with patch("src.sources.linkedin.http_get", return_value=HttpResponse(True, 200, "ok", text=empty_html)) as mock_get:
        res = LinkedInAdapter().search(SearchRequest(queries=["Rare Role"], locations=["Islamabad"], date_posted="24h"))
    assert res.status.status == "empty"
    assert res.status.widened_suggestion != ""
    # Only 1 request made for the exact query+location — did NOT silently retry with broader location/month
    assert mock_get.call_count == 1
