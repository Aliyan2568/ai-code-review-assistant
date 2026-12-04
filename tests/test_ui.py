def test_ui_page_is_served(client):
    response = client.get("/ui")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "AI Code Review Assistant" in response.text


def test_root_points_to_ui(client):
    assert "/ui" in client.get("/").json()["message"]


def test_ui_has_diff_and_pr_modes_and_api_key(client):
    html = client.get("/ui").text
    for marker in ['data-mode="diff"', 'data-mode="pr"', "/review/diff", "/review/pr", "X-API-Key"]:
        assert marker in html


def test_ui_has_history_filters_stats_and_actions(client):
    html = client.get("/ui").text
    for marker in ['id="history-filename"', 'id="history-severity"', "/reviews/stats", "/export", '"DELETE"']:
        assert marker in html
