from unittest.mock import patch
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from app.models import Review, ReviewIssue
from app.schemas.review import Issue

AI_ISSUE = Issue(line=2, severity="low", category="style", rule="naming", message="Use snake_case.", source="ai")


def post_review(client, code="x = eval('1')\n", filename="demo.py", ai=("Needs work.", [AI_ISSUE])):
    with patch("app.routes.review.ai_reviewer.review_with_ai", return_value=ai):
        return client.post("/review", json={"code": code, "filename": filename})


def test_review_is_saved_with_issues(client, db_session):
    response = post_review(client)
    body = response.json()
    assert body["id"] is not None

    saved = db_session.get(Review, body["id"])
    assert saved.filename == "demo.py"
    assert saved.ai_summary == "Needs work."
    assert (saved.total_issues, saved.high_count, saved.low_count) == (2, 1, 1)
    assert {i.source for i in saved.issues} == {"static", "ai"}


def test_list_reviews_newest_first(client):
    first = post_review(client, filename="a.py").json()["id"]
    second = post_review(client, filename="b.py").json()["id"]

    rows = client.get("/reviews").json()
    assert [r["id"] for r in rows] == [second, first]
    assert rows[0]["summary"] == {"total": 2, "high": 1, "medium": 0, "low": 1}
    assert "code" not in rows[0]


def test_list_reviews_pagination(client):
    ids = [post_review(client).json()["id"] for _ in range(3)]
    rows = client.get("/reviews", params={"limit": 1, "offset": 1}).json()
    assert [r["id"] for r in rows] == [ids[1]]


def test_list_reviews_rejects_bad_limit(client):
    assert client.get("/reviews", params={"limit": 0}).status_code == 422


def test_get_review_detail(client):
    review_id = post_review(client).json()["id"]
    body = client.get(f"/reviews/{review_id}").json()
    assert body["code"] == "x = eval('1')\n"
    assert body["ai_status"] == "ok"
    assert [i["rule"] for i in body["issues"]] == ["eval-usage", "naming"]


def test_get_missing_review_returns_404(client):
    assert client.get("/reviews/999").status_code == 404


def test_deleting_review_deletes_issues(client, db_session):
    review_id = post_review(client).json()["id"]
    db_session.delete(db_session.get(Review, review_id))
    db_session.commit()
    assert db_session.scalars(select(ReviewIssue)).all() == []


def test_review_still_returned_when_save_fails(client):
    error = OperationalError("INSERT", {}, Exception("db down"))
    with patch("app.routes.review.review_store.save_review", side_effect=error):
        response = post_review(client)
    assert response.status_code == 200
    assert response.json()["id"] is None
    assert response.json()["summary"]["total"] == 2


def test_delete_review_endpoint(client, db_session):
    review_id = post_review(client).json()["id"]
    assert client.delete(f"/reviews/{review_id}").status_code == 204
    assert client.get(f"/reviews/{review_id}").status_code == 404
    assert db_session.scalars(select(ReviewIssue)).all() == []


def test_delete_missing_review_returns_404(client):
    assert client.delete("/reviews/999").status_code == 404


def test_stats_with_no_reviews(client):
    body = client.get("/reviews/stats").json()
    assert body == {"total_reviews": 0, "issues": {"total": 0, "high": 0, "medium": 0, "low": 0}, "top_rules": []}


def test_stats_aggregates_reviews(client):
    post_review(client)
    post_review(client, ai=("Fine.", []))
    body = client.get("/reviews/stats").json()
    assert body["total_reviews"] == 2
    assert body["issues"] == {"total": 3, "high": 2, "medium": 0, "low": 1}
    assert body["top_rules"] == [{"rule": "eval-usage", "count": 2}, {"rule": "naming", "count": 1}]


def test_list_reviews_filter_by_filename(client):
    post_review(client, filename="utils/Helpers.py")
    post_review(client, filename="main.py")
    rows = client.get("/reviews", params={"filename": "helpers"}).json()
    assert [r["filename"] for r in rows] == ["utils/Helpers.py"]


def test_list_reviews_filter_by_min_severity(client):
    high = post_review(client).json()["id"]
    medium = post_review(client, code="def f(x=[]):\n    pass\n", ai=("", [])).json()["id"]
    clean = post_review(client, code="x = 1\n", ai=("", [])).json()["id"]

    def ids(severity):
        return {r["id"] for r in client.get("/reviews", params={"min_severity": severity}).json()}

    assert ids("high") == {high}
    assert ids("medium") == {high, medium}
    assert ids("low") == {high, medium}
    assert clean not in ids("low")


def test_list_reviews_rejects_bad_severity(client):
    assert client.get("/reviews", params={"min_severity": "critical"}).status_code == 422


def test_export_review_as_markdown(client):
    review_id = post_review(client).json()["id"]
    response = client.get(f"/reviews/{review_id}/export")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert f'filename="review-{review_id}.md"' in response.headers["content-disposition"]
    text = response.text
    assert text.startswith(f"# Code review #{review_id} — demo.py")
    assert "Needs work." in text
    assert "`eval-usage`" in text and "`naming`" in text
    assert "```python\nx = eval('1')\n```" in text


def test_export_missing_review_returns_404(client):
    assert client.get("/reviews/999/export").status_code == 404
