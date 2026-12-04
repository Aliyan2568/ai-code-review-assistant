from unittest.mock import patch

from app.services.github_client import GitHubError, GitHubNotFound, PullRequestChanges

URL = "https://github.com/octo/demo/pull/7"

DIFF = """\
diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1 +1,2 @@
 x = eval("1")
+y = eval("2")
diff --git a/big.py b/big.py
--- a/big.py
+++ b/big.py
@@ -1 +1 @@
-a = 1
+a = 2
"""


def post_pr(client, fetch):
    with patch("app.routes.review.github_client.fetch_pull_request", fetch), \
         patch("app.routes.review.ai_reviewer.review_with_ai", return_value=("ok", [])):
        return client.post("/review/pr", json={"url": URL})


def test_pr_changed_lines_are_reviewed(client):
    changes = PullRequestChanges("octo", "demo", 7, "Add y", DIFF, files={"app.py": 'x = eval("1")\ny = eval("2")\n'})
    response = post_pr(client, lambda url: changes)
    assert response.status_code == 200
    body = response.json()
    assert body["url"] == URL
    assert body["title"] == "Add y"
    [file_review] = body["files"]
    assert file_review["filename"] == "app.py"
    assert [i["line"] for i in file_review["review"]["issues"] if i["rule"] == "eval-usage"] == [2]
    assert body["skipped"] == ["big.py"]  # content was not fetched


def raising(exc):
    def fetch(url):
        raise exc
    return fetch


def test_bad_url_is_400(client):
    assert post_pr(client, raising(ValueError("bad url"))).status_code == 400


def test_missing_pr_is_404(client):
    assert post_pr(client, raising(GitHubNotFound("nope"))).status_code == 404


def test_github_failure_is_502(client):
    response = post_pr(client, raising(GitHubError("rate limited")))
    assert response.status_code == 502
    assert "rate limited" in response.json()["detail"]


def test_invalid_url_without_mock_is_400(client):
    response = client.post("/review/pr", json={"url": "https://example.com/not-a-pr"})
    assert response.status_code == 400
