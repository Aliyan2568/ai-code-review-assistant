from unittest.mock import patch

from app.models import Review

NEW_FILE_DIFF = """\
diff --git a/new.py b/new.py
new file mode 100644
--- /dev/null
+++ b/new.py
@@ -0,0 +1,2 @@
+import pickle
+data = pickle.loads(b"")
"""

MODIFIED_DIFF = """\
diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,2 +1,3 @@
 x = eval("1")
+y = eval("2")
 z = 3
"""

MODIFIED_CONTENT = 'x = eval("1")\ny = eval("2")\nz = 3\n'


def post_diff(client, diff, files=None):
    with patch("app.routes.review.ai_reviewer.review_with_ai", return_value=("ok", [])):
        return client.post("/review/diff", json={"diff": diff, "files": files or {}})


def test_new_file_is_rebuilt_and_reviewed(client, db_session):
    response = post_diff(client, NEW_FILE_DIFF)
    assert response.status_code == 200
    [file_review] = response.json()["files"]
    assert file_review["filename"] == "new.py"
    assert file_review["changed_lines"] == [1, 2]
    assert any(i["rule"] == "unsafe-deserialization" for i in file_review["review"]["issues"])

    saved = db_session.get(Review, file_review["review"]["id"])
    assert saved.filename == "new.py"


def test_only_issues_on_added_lines_are_reported(client):
    body = post_diff(client, MODIFIED_DIFF, files={"app.py": MODIFIED_CONTENT}).json()
    [file_review] = body["files"]
    eval_lines = [i["line"] for i in file_review["review"]["issues"] if i["rule"] == "eval-usage"]
    assert eval_lines == [2]  # line 1 also uses eval but was not changed
    assert file_review["review"]["summary"]["total"] == len(file_review["review"]["issues"])


def test_modified_file_without_content_is_skipped(client):
    body = post_diff(client, MODIFIED_DIFF).json()
    assert body["files"] == []
    assert body["skipped"] == ["app.py"]


def test_non_python_and_deleted_files_are_ignored(client):
    diff = (
        "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-a\n+b\n"
        "--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x = 1\n"
    )
    body = post_diff(client, diff).json()
    assert body == {"files": [], "skipped": []}


def test_diff_without_changes_is_rejected(client):
    response = post_diff(client, "this is not a diff")
    assert response.status_code == 400


def test_empty_diff_is_rejected(client):
    assert post_diff(client, "").status_code == 422
