"""One domain: "/" marketing site, "/app" staff portal, "/api" API (used by the portal and the kiosks)."""


def test_marketing_site_is_at_root(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "EduSafe" in r.text and 'href="/app/login"' in r.text


def test_portal_is_under_app(client):
    r = client.get("/app/login")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert '<div id="root">' in r.text
    assert client.get("/app/classrooms/some-id").status_code == 200  # client-side routes


def test_api_is_unchanged(client):
    assert client.get("/api/health").json()["status"] == "ok"
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404 and "text/html" not in r.headers.get("content-type", "")


def test_unknown_root_files_are_not_served(client):
    assert client.get("/etc-passwd").status_code == 404
    assert client.get("/../backend/.env").status_code in (404, 400)
