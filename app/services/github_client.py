"""Fetch a GitHub pull request's diff and the new versions of its changed files.

Public repositories work without a token (60 requests/hour). Set GITHUB_TOKEN
for private repositories or a higher rate limit.
"""

import re
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx

from app.config import get_settings
from app.services.diff_parser import parse_diff

API_URL = "https://api.github.com"
TIMEOUT = 15.0
MAX_FILES = 20  # changed .py files fetched per PR

PR_URL = re.compile(r"^https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)(?:[/?#].*)?$")


class GitHubError(Exception):
    """GitHub could not be reached or refused the request."""


class GitHubNotFound(GitHubError):
    """The repository or pull request does not exist (or is private)."""


@dataclass
class PullRequestChanges:
    owner: str
    repo: str
    number: int
    title: str
    diff: str
    files: dict[str, str] = field(default_factory=dict)  # path -> new content


def parse_pr_url(url: str) -> tuple[str, str, int]:
    """'https://github.com/owner/repo/pull/12' -> ('owner', 'repo', 12)."""
    match = PR_URL.match(url.strip())
    if not match:
        raise ValueError("Expected a URL like https://github.com/owner/repo/pull/123")
    owner, repo, number = match.groups()
    return owner, repo, int(number)


def _headers(accept: str) -> dict[str, str]:
    headers = {"Accept": accept, "User-Agent": "ai-code-review-assistant", "X-GitHub-Api-Version": "2022-11-28"}
    token = get_settings().github_token
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get(client: httpx.Client, path: str, accept: str) -> httpx.Response:
    try:
        response = client.get(f"{API_URL}{path}", headers=_headers(accept), timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise GitHubError(f"Could not reach GitHub: {exc}") from exc
    if response.status_code == 404:
        raise GitHubNotFound("Pull request not found (or the repository is private)")
    if response.status_code in (401, 403, 429):
        raise GitHubError(f"GitHub refused the request ({response.status_code}); check GITHUB_TOKEN or the rate limit")
    if response.status_code >= 400:
        raise GitHubError(f"GitHub returned {response.status_code}")
    return response


def fetch_pull_request(url: str, client: httpx.Client | None = None) -> PullRequestChanges:
    """Download a PR's diff plus the head version of each changed .py file."""
    owner, repo, number = parse_pr_url(url)
    own_client = client is None
    client = client or httpx.Client()
    try:
        pr_path = f"/repos/{owner}/{repo}/pulls/{number}"
        info = _get(client, pr_path, "application/vnd.github+json").json()
        diff = _get(client, pr_path, "application/vnd.github.diff").text

        head_repo = (info.get("head") or {}).get("repo") or {}
        head_name = head_repo.get("full_name") or f"{owner}/{repo}"
        head_sha = info["head"]["sha"]

        changes = PullRequestChanges(owner=owner, repo=repo, number=number, title=info.get("title", ""), diff=diff)
        wanted = [
            f.path for f in parse_diff(diff)
            if f.path.endswith(".py") and not f.is_deleted and not f.is_new and f.added_lines
        ]
        for path in wanted[:MAX_FILES]:
            response = _get(client, f"/repos/{head_name}/contents/{quote(path)}?ref={head_sha}", "application/vnd.github.raw")
            changes.files[path] = response.text
        return changes
    finally:
        if own_client:
            client.close()
