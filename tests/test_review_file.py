from unittest.mock import patch

from app.models import Review
from app.schemas.review import MAX_CODE_LENGTH


def upload(client, content: bytes, filename="script.py"):
    with patch("app.routes.review.ai_reviewer.review_with_ai", return_value=("Looks fine.", [])):
        return client.post("/review/file", files={"file": (filename, content, "text/x-python")})


def test_upload_is_reviewed_and_saved(client, db_session):
    response = upload(client, b"x = eval('1')\n")
    assert response.status_code == 200
    body = response.json()
    assert any(i["rule"] == "eval-usage" for i in body["issues"])
    assert body["ai_status"] == "ok"

    saved = db_session.get(Review, body["id"])
    assert saved.filename == "script.py"
    assert saved.code == "x = eval('1')\n"


def test_upload_strips_utf8_bom(client, db_session):
    body = upload(client, b"\xef\xbb\xbfprint('hi')\n").json()
    assert db_session.get(Review, body["id"]).code == "print('hi')\n"


def test_upload_rejects_non_python_file(client):
    response = upload(client, b"hello", filename="notes.txt")
    assert response.status_code == 400
    assert "py" in response.json()["detail"]


def test_upload_rejects_empty_file(client):
    assert upload(client, b"   \n").status_code == 400


def test_upload_rejects_binary_file(client):
    assert upload(client, b"\xff\xfe\x00\x81").status_code == 400


def test_upload_rejects_too_large_file(client):
    response = upload(client, b"#" * (MAX_CODE_LENGTH + 1))
    assert response.status_code == 413


def test_upload_requires_file(client):
    assert client.post("/review/file").status_code == 422
