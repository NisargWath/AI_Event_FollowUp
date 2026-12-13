
"""Shared-password authentication for the public demo."""

import hmac
import secrets

from flask import (
    Blueprint,
    current_app,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)

auth_bp = Blueprint("auth", __name__)

LOGIN_PAGE = """
<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Kaboom AI Demo Login</title>
</head>
<body>
    <main>
        <h1>Kaboom AI Demo</h1>
        <p>Enter the demo password to continue.</p>
        {% if error %}<p style="color:red">{{ error }}</p>{% endif %}
        <form method="post" action="{{ url_for('auth.login') }}">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            <label for="password">Demo password</label>
            <input id="password" name="password" type="password"
                   required autocomplete="current-password">
            <button type="submit">Continue</button>
        </form>
    </main>
</body>
</html>
"""


def _new_csrf_token():
    token = secrets.token_urlsafe(32)
    session["csrf_token"] = token
    return token


def _valid_csrf_token():
    supplied = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    return bool(expected) and hmac.compare_digest(supplied, expected)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if not current_app.config.get("DEMO_AUTH_ENABLED"):
        return redirect(url_for("frontend.dashboard"))

    if request.method == "POST":
        if not _valid_csrf_token():
            return "Invalid CSRF token.", 400

        supplied = request.form.get("password", "")
        expected = current_app.config.get("DEMO_PASSWORD", "")

        if expected and hmac.compare_digest(supplied, expected):
            session.clear()
            session["demo_authenticated"] = True
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            return redirect(url_for("frontend.dashboard"))

        return render_template_string(
            LOGIN_PAGE,
            error="Incorrect password.",
            csrf_token=_new_csrf_token(),
        ), 401

    return render_template_string(
        LOGIN_PAGE,
        error=None,
        csrf_token=_new_csrf_token(),
    )


@auth_bp.post("/logout")
def logout():
    if not _valid_csrf_token():
        return "Invalid CSRF token.", 400

    session.clear()
    return redirect(url_for("auth.login"))


def register_authentication(app):
    """Protect application routes when demo authentication is enabled."""

    @app.before_request
    def require_demo_login():
        if not app.config.get("DEMO_AUTH_ENABLED"):
            return None

        if request.endpoint in ("auth.login", "static"):
            return None

        if request.path == "/api/health":
            return None

        if session.get("demo_authenticated"):
            return None

        if request.path.startswith("/api/"):
            return {"error": {"message": "Authentication required."}}, 401

        return redirect(url_for("auth.login"))
