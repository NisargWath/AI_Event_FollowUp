
import re


def enable_demo_auth(app):
    app.config.update(
        DEMO_AUTH_ENABLED=True,
        DEMO_PASSWORD="test-demo-password",
        SECRET_KEY="test-secret-key",
    )


def get_csrf_token(response):
    match = re.search(
        r'name="csrf_token"\s+value="([^"]+)"',
        response.get_data(as_text=True),
    )
    assert match, "CSRF token not found in response"
    return match.group(1)


def test_unauthenticated_dashboard_redirects_to_login(app, client):
    enable_demo_auth(app)

    response = client.get("/")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_unauthenticated_api_returns_401(app, client):
    enable_demo_auth(app)

    response = client.get("/api/events")

    assert response.status_code == 401


def test_login_page_is_accessible(app, client):
    enable_demo_auth(app)

    response = client.get("/login")

    assert response.status_code == 200
    assert b"Kaboom AI Demo" in response.data
    assert b"csrf_token" in response.data


def test_login_rejects_incorrect_password(app, client):
    enable_demo_auth(app)

    page = client.get("/login")
    token = get_csrf_token(page)

    response = client.post(
        "/login",
        data={
            "password": "wrong-password",
            "csrf_token": token,
        },
    )

    assert response.status_code == 401
    assert b"Incorrect password" in response.data


def test_login_rejects_missing_csrf_token(app, client):
    enable_demo_auth(app)

    response = client.post(
        "/login",
        data={"password": "test-demo-password"},
    )

    assert response.status_code == 400


def test_correct_password_grants_access(app, client):
    enable_demo_auth(app)

    page = client.get("/login")
    token = get_csrf_token(page)

    response = client.post(
        "/login",
        data={
            "password": "test-demo-password",
            "csrf_token": token,
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Kaboom AI Demo" not in response.data


def test_logout_clears_authenticated_session(app, client):
    enable_demo_auth(app)

    with client.session_transaction() as session:
        session["demo_authenticated"] = True
        session["csrf_token"] = "test-csrf-token"

    response = client.post(
        "/logout",
        data={"csrf_token": "test-csrf-token"},
    )

    assert response.status_code == 302

    dashboard = client.get("/")
    assert dashboard.status_code == 302
    assert dashboard.headers["Location"].endswith("/login")


def test_logout_rejects_invalid_csrf_token(app, client):
    enable_demo_auth(app)

    with client.session_transaction() as session:
        session["demo_authenticated"] = True
        session["csrf_token"] = "expected-token"

    response = client.post(
        "/logout",
        data={"csrf_token": "wrong-token"},
    )

    assert response.status_code == 400
