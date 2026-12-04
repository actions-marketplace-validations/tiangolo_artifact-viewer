import json
from functools import partial

import pytest
from httpx2 import Client, MockTransport, Response
from pydantic import ValidationError

from app import action


@pytest.fixture
def event(*, tmp_path, monkeypatch):
    path = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_run")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_API_URL", "https://api.github.test")
    monkeypatch.setenv("INPUT_TOKEN", "test-token")
    monkeypatch.setenv("INPUT_WORKFLOW", ".github/workflows/test.yml")
    monkeypatch.setenv("INPUT_COVERAGE_JOB", "coverage-combine")
    monkeypatch.setenv("INPUT_VIEWER_URL", "https://viewer.test/")
    run = {
        "id": 12,
        "run_attempt": 1,
        "html_url": "https://github.test/owner/repo/actions/runs/12",
        "head_sha": "abc",
        "path": ".github/workflows/test.yml",
        "event": "pull_request",
    }

    def write(**changes):
        path.write_text(
            json.dumps({"action": "completed", "workflow_run": run | changes})
        )

    write()
    return write


@pytest.fixture
def api(monkeypatch):
    job = {
        "name": "coverage-combine",
        "conclusion": "success",
        "started_at": "2026-12-01T10:00:00Z",
        "completed_at": "2026-12-01T10:02:00Z",
    }
    jobs = [job]
    statuses = []
    html = {
        "name": "coverage-html",
        "id": 3,
        "expired": False,
        "created_at": job["started_at"],
    }
    summary = {
        "name": "coverage-summary",
        "id": 4,
        "expired": False,
        "created_at": "2026-12-01T11:02:00+01:00",
    }
    artifacts = [
        html | {"id": 1, "created_at": "2026-11-30T10:01:00Z"},
        summary | {"id": 2, "expired": True},
        html,
        summary,
    ]

    def github(request):
        assert request.url.host == "api.github.test"
        assert request.headers["Authorization"] == "Bearer test-token"
        path = request.url.path.removeprefix("/repos/owner/repo/")
        if path == "statuses/abc":
            statuses.append(json.loads(request.content))
            return Response(201)
        if path == "actions/runs/12/artifacts":
            return Response(200, json={"artifacts": artifacts})
        assert path in (
            "actions/runs/12/attempts/1/jobs",
            "actions/runs/12/attempts/2/jobs",
        )
        if request.url.params["page"] == "1":
            return Response(
                200,
                json={"jobs": [{"name": "unrelated"}]},
                headers={"Link": '<https://api.github.test/jobs?page=2>; rel="next"'},
            )
        assert request.url.params["page"] == "2"
        return Response(200, json={"jobs": jobs})

    monkeypatch.setattr(
        action.httpx2, "Client", partial(Client, transport=MockTransport(github))
    )
    return jobs, statuses


def viewer(*, monkeypatch, content):
    def get(request):
        assert (
            str(request.url)
            == "https://viewer.test/artifacts/owner/repo/4/summary.json"
        )
        assert "Authorization" not in request.headers
        return Response(200, content=content)

    # Use a separate public client, as the action does on the runner.
    client = Client(transport=MockTransport(get))
    monkeypatch.setattr(action.httpx2, "stream", client.stream)
    return client


@pytest.mark.parametrize(
    ("conclusion", "value", "display"),
    [("success", 100.0, "100"), ("failure", 99.99999, "99.99999")],
)
def test_coverage_status(*, event, api, monkeypatch, conclusion, value, display):
    with viewer(monkeypatch=monkeypatch, content=json.dumps({"coverage": value})):
        jobs, statuses = api
        jobs[0]["conclusion"] = conclusion
        action.main()
    assert statuses == [
        {
            "context": "coverage",
            "state": conclusion,
            "description": f"Coverage {display}%",
            "target_url": "https://viewer.test/artifacts/owner/repo/3/",
        }
    ]


@pytest.mark.parametrize(
    "content",
    [
        b'{"coverage": true}',
        b'{"coverage": "98"}',
        b'{"coverage": 101}',
        pytest.param(
            b'{"coverage": 98}'.ljust(action.MAX_SUMMARY_BYTES + 1), id="oversized-json"
        ),
    ],
)
def test_bad_summary_posts_error(*, event, api, monkeypatch, content):
    with viewer(monkeypatch=monkeypatch, content=content):
        _, statuses = api
        with pytest.raises(ValueError):
            action.main()
    assert statuses[0]["state"] == "error"
    assert statuses[0]["target_url"] == "https://viewer.test/artifacts/owner/repo/3/"


def test_missing_job_posts_error(*, event, api):
    jobs, statuses = api
    jobs.clear()
    with pytest.raises(ValueError, match="Coverage job"):
        action.main()
    assert statuses[0]["state"] == "error"
    assert statuses[0]["target_url"] == "https://github.test/owner/repo/actions/runs/12"


def test_partial_rerun_preserves_status(*, event, api):
    jobs, statuses = api
    jobs.clear()
    event(run_attempt=2)
    action.main()
    assert statuses == []


def test_skipped_job_posts_no_status(*, event, api):
    jobs, statuses = api
    jobs[0]["conclusion"] = "skipped"
    action.main()
    assert statuses == []


def test_cancelled_job(*, event, api):
    jobs, statuses = api
    jobs[0]["conclusion"] = "cancelled"
    with pytest.raises(ValidationError, match="conclusion"):
        action.main()
    assert statuses[0]["state"] == "error"


def test_missing_setting_hides_token(*, event, monkeypatch):
    monkeypatch.delenv("INPUT_VIEWER_URL")
    with pytest.raises(ValidationError, match="input_viewer_url") as exc:
        action.main()
    assert "test-token" not in str(exc.value)


def test_other_workflow(*, event, monkeypatch):
    event(path=".github/workflows/other.yml")
    monkeypatch.delenv("INPUT_TOKEN")
    action.main()


def test_wrong_event_name(*, event, monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    with pytest.raises(ValueError, match="workflow_run"):
        action.main()
