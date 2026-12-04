import json
from functools import partial

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import github
from app.main import app


def test_github_app_installation_token(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", pem.decode())
    monkeypatch.setenv("GITHUB_CLIENT_ID", "artifact-viewer")
    requests = []

    def github_api(request):
        requests.append((request.method, request.url.path))
        signed = request.headers["authorization"].removeprefix("Bearer ")
        jwt.decode(
            signed, key.public_key(), algorithms=["RS256"], issuer="artifact-viewer"
        )
        if request.method == "GET":
            return httpx2.Response(200, json={"id": 123})
        assert json.loads(request.content) == {
            "permissions": {"actions": "read"},
            "repositories": ["typer"],
        }
        return httpx2.Response(201, json={"token": "installation-token"})

    with httpx2.Client(
        base_url="https://api.github.com", transport=httpx2.MockTransport(github_api)
    ) as client:
        assert (
            github.installation_token(client, "fastapi/typer") == "installation-token"
        )
    assert requests == [
        ("GET", "/repos/fastapi/typer/installation"),
        ("POST", "/app/installations/123/access_tokens"),
    ]


@pytest.fixture
def upstream(monkeypatch):
    artifact = {
        "name": "coverage-html",
        "size_in_bytes": 3,
        "expired": False,
        "workflow_run": {"id": 12},
    }
    run = {"path": ".github/workflows/test.yml"}
    responses = {
        "/repos/tiangolo/example": httpx2.Response(
            200, json={"visibility": "public", "default_branch": "release/stable"}
        ),
        "/tiangolo/example/refs/heads/release/stable/.github/artifact-viewer.yml": httpx2.Response(
            200,
            text="workflows:\n  .github/workflows/test.yml: [coverage-html]\n  .github/workflows/docs.yml: [site]",
        ),
        "/repos/tiangolo/example/actions/artifacts/42": httpx2.Response(
            200, json=artifact
        ),
        "/repos/tiangolo/example/actions/runs/12": httpx2.Response(200, json=run),
        "/repos/tiangolo/example/actions/artifacts/42/zip": httpx2.Response(
            302, headers={"Location": "https://storage.example/file"}
        ),
        "/file": httpx2.Response(200, content=b"zip"),
    }

    def handle(request):
        if request.url.host in {"storage.example", "raw.githubusercontent.com"}:
            assert "authorization" not in request.headers
        else:
            assert request.url.host == "api.github.com"
            assert request.headers["authorization"] == "Bearer test-token"
        return responses[request.url.path]

    monkeypatch.setenv("ARTIFACT_VIEWER_TOKEN", "test-token")
    monkeypatch.setattr(
        httpx2, "Client", partial(httpx2.Client, transport=httpx2.MockTransport(handle))
    )
    return responses


def download_example():
    return github.download_artifact(
        "tiangolo/example", 42, github.DownloadSettings().max_zip_bytes
    )


@pytest.mark.parametrize(
    ("field", "value", "status"),
    [
        ("name", "build", 404),
        ("expired", True, 410),
        ("size_in_bytes", 4, 413),
    ],
)
def test_artifact_metadata(upstream, monkeypatch, field, value, status):
    monkeypatch.setenv("MAX_ZIP_BYTES", "3")
    path = "/repos/tiangolo/example/actions/artifacts/42"
    upstream[path] = httpx2.Response(200, json={**upstream[path].json(), field: value})
    with pytest.raises(HTTPException) as exc:
        download_example()
    assert exc.value.status_code == status


@pytest.mark.parametrize(
    ("path", "response", "status"),
    [
        ("runs/12", httpx2.Response(200, json={"path": "other"}), 404),
        ("artifacts/42/zip", httpx2.Response(410), 410),
        ("artifacts/42/zip", httpx2.Response(302), 502),
    ],
)
def test_unavailable_artifact(upstream, path, response, status):
    upstream[f"/repos/tiangolo/example/actions/{path}"] = response
    with pytest.raises(HTTPException) as exc:
        download_example()
    assert exc.value.status_code == status


def test_download_size_limit(upstream, monkeypatch):
    monkeypatch.setenv("MAX_ZIP_BYTES", "3")
    assert download_example().getvalue() == b"zip"
    upstream["/file"] = httpx2.Response(200, content=b"too large")
    with pytest.raises(HTTPException) as exc:
        download_example()
    assert exc.value.status_code == 413


@pytest.mark.parametrize("visibility", ["private", "internal"])
def test_only_public_repositories(upstream, visibility):
    upstream.clear()
    upstream["/repos/tiangolo/example"] = httpx2.Response(
        200, json={"visibility": visibility}
    )
    with pytest.raises(HTTPException) as exc:
        download_example()
    assert exc.value.status_code == 404


def test_second_workflow_and_artifact(upstream):
    path = "/repos/tiangolo/example/actions"
    metadata = upstream[f"{path}/artifacts/42"].json()
    upstream[f"{path}/artifacts/42"] = httpx2.Response(
        200, json={**metadata, "name": "site"}
    )
    with pytest.raises(HTTPException) as exc:
        download_example()
    assert exc.value.status_code == 404
    upstream[f"{path}/runs/12"] = httpx2.Response(
        200, json={"path": ".github/workflows/docs.yml"}
    )
    assert download_example().getvalue() == b"zip"


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (httpx2.Response(404), 404),
        (httpx2.Response(200, text="workflows: ["), 422),
        (httpx2.Response(200, text="workflows: {test: not-a-list}"), 422),
        (
            httpx2.Response(
                200, content=b"x" * (github.MAX_PUBLICATION_FILE_BYTES + 1)
            ),
            422,
        ),
        (httpx2.Response(200, text="workflows: {}"), 404),
    ],
)
def test_config_errors(upstream, config, expected):
    upstream[
        "/tiangolo/example/refs/heads/release/stable/.github/artifact-viewer.yml"
    ] = config
    response = TestClient(app).get("/artifacts/tiangolo/example/42/")
    assert response.status_code == expected
