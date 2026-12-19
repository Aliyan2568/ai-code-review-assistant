import pytest

from scripts.create_db import split_database_url


def test_split_points_admin_url_at_postgres_db():
    admin_url, name = split_database_url(
        "postgresql+psycopg://postgres:secret@localhost:5432/code_review"
    )
    assert name == "code_review"
    assert admin_url.database == "postgres"
    assert admin_url.host == "localhost"
    assert admin_url.port == 5432
    assert admin_url.username == "postgres"
    assert admin_url.password == "secret"


def test_split_keeps_encoded_password():
    admin_url, _ = split_database_url("postgresql+psycopg://postgres:p%40ss@localhost/db")
    assert admin_url.password == "p@ss"


def test_split_requires_database_name():
    with pytest.raises(ValueError):
        split_database_url("postgresql+psycopg://postgres:secret@localhost:5432")
