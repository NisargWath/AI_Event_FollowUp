from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify

health_bp = Blueprint("health", __name__)


@health_bp.get("/api/health")
def health():
    cfg = current_app.config
    return jsonify(
        status="ok",
        service=cfg["APP_NAME"],
        version=cfg["APP_VERSION"],
        environment=cfg["ENVIRONMENT"],
        gemini_api_key_configured=bool(cfg["GEMINI_API_KEY"]),
        timestamp=datetime.now(timezone.utc).isoformat(),
    )