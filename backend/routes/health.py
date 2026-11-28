from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify

from ..db import get_db

health_bp = Blueprint("health", __name__)


def _database_status() -> str:
    try:
        get_db().execute("SELECT 1").fetchone()
        return "ok"
    except Exception:
        current_app.logger.exception("Database health check failed")
        return "error"


@health_bp.get("/api/health")
def health():
    cfg = current_app.config
    db_status = _database_status()
    body = dict(
        status="ok" if db_status == "ok" else "degraded",
        service=cfg["APP_NAME"],
        version=cfg["APP_VERSION"],
        environment=cfg["ENVIRONMENT"],
        database=db_status,
        gemini_api_key_configured=bool(cfg["GEMINI_API_KEY"]),
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    return jsonify(body), (200 if db_status == "ok" else 503)