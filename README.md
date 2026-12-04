# Artifact Viewer

A GitHub App for browsing coverage reports, documentation previews, and other GitHub Actions artifacts from public repositories.

## Publish an artifact

Install the app on your repository. On the default branch, list the workflow path and artifact name in `.github/artifact-viewer.yml`.

```yaml
workflows:
  .github/workflows/test.yml:
    - coverage-html
```

Anyone can open a matching artifact, including one from a pull request. Use the `artifact-id` output from `actions/upload-artifact` to build its viewer URL.

```text
https://<viewer-host>/artifacts/<owner>/<repo>/<artifact-id>/
```

The URL opens `index.html`. Append a file path to open a specific file.

## Self-host

Create a GitHub App with read-only Actions access and webhooks disabled. Set `GITHUB_CLIENT_ID` to its client ID and store the full PEM private key in the `GITHUB_APP_PRIVATE_KEY` secret.

Deploy to FastAPI Cloud with `uv run fastapi deploy`. Use a dedicated hostname without login cookies because artifacts can run JavaScript from forks.

For local development, sign in with the GitHub CLI and run the viewer.

```sh
ARTIFACT_VIEWER_TOKEN="$(gh auth token)" uv run fastapi dev
```
