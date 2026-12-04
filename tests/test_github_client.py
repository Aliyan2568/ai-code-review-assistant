import httpx
import pytest

from app.services import github_client
from app.services.github_client import GitHubError, GitHubNotFound, fetch_pull_request, parse_pr_url

PR_URL = "https://github.com/octo/demo/pull/7"

DIFF = """\
diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1 +1,2 @@
 x = 1
+y = eval("2")
diff --git a/new.py b/new.py
--- /dev/null
+++ b/new.py
@@ -0,0 +1 @@
+print("hi")
diff --git a/notes.md b/notes.md
--- a/notes.md
+++ b/notes.md
@@ -1 +1 @@
-a
+b
"""


def fake_github(status=200, info=None, seen=None):
    info = info or {"title": "Add y", "head": {"sha": "abc123", "repo": {"full_name": "fork/demo"}}}

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if status != 200:
            return httpx.Response(status)
        path = request.url.path
        accept = request.headers["Accept"]
        if path == "/repos/octo/demo/pulls/7" and accept.endswith("diff"):
            return httpx.Response(200, text=DIFF)
        if path == "/repos/octo/demo/pulls/7":
            return httpx.Response(200, json=info)
        if path == "/repos/fork/demo/contents/app.py" and request.url.params["ref"] == "abc123":
            return httpx.Response(200, text='x = 1\ny = eval("2")\n')
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parse_pr_url():
    assert parse_pr_url("https://github.com/octo/demo/pull/7") == ("octo", "demo", 7)
    assert parse_pr_url("https://github.com/my-org/my.repo/pull/12/files") == ("my-org", "my.repo", 12)
    assert parse_pr_url(" https://www.github.com/a/b/pull/3/ ") == ("a", "b", 3)
    assert parse_pr_url("https://github.com/a/b/pull/3#discussion") == ("a", "b", 3)


@pytest.mark.parametrize("url", ["", "https://gitlab.com/a/b/pull/1", "https://github.com/a/b/issues/1", "github.com/a/b"])
def test_parse_pr_url_rejects_other_urls(url):
    with pytest.raises(ValueError):
        parse_pr_url(url)


def test_fetches_diff_and_modified_python_files_from_head_repo():
    changes = fetch_pull_request(PR_URL, client=fake_github())
    assert changes.title == "Add y"
    assert changes.diff == DIFF
    # new.py is rebuilt from the diff and notes.md is not Python, so only app.py is fetched
    assert changes.files == {"app.py": 'x = 1\ny = eval("2")\n'}


def test_token_is_sent_when_configured(monkeypatch):
    monkeypatch.setattr(github_client.get_settings(), "github_token", "secret")
    seen = []
    fetch_pull_request(PR_URL, client=fake_github(seen=seen))
    assert all(r.headers["Authorization"] == "Bearer secret" for r in seen)


def test_no_auth_header_without_token(monkeypatch):
    monkeypatch.setattr(github_client.get_settings(), "github_token", "")
    seen = []
    fetch_pull_request(PR_URL, client=fake_github(seen=seen))
    assert all("Authorization" not in r.headers for r in seen)


def test_missing_pr_raises_not_found():
    with pytest.raises(GitHubNotFound):
        fetch_pull_request(PR_URL, client=fake_github(status=404))


@pytest.mark.parametrize("status", [403, 429, 500])
def test_other_errors_raise_github_error(status):
    with pytest.raises(GitHubError):
        fetch_pull_request(PR_URL, client=fake_github(status=status))


def test_network_failure_raises_github_error():
    def boom(request):
        raise httpx.ConnectError("down")

    with pytest.raises(GitHubError):
        fetch_pull_request(PR_URL, client=httpx.Client(transport=httpx.MockTransport(boom)))
