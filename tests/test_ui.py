def test_ui_page_is_served(client):
    response = client.get("/ui")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "AI Code Review Assistant" in response.text


def test_root_points_to_ui(client):
    assert "/ui" in client.get("/").json()["message"]
