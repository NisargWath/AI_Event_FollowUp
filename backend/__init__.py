from pathlib import Path

from flask import Flask

from . import db
from .config import BASE_DIR, Config
from .errors import register_error_handlers
from .logging_config import configure_logging
from .routes.conversations import conversations_bp
from .routes.drafts import drafts_bp
from .routes.extraction import extraction_bp
from .routes.health import health_bp
from .routes.matching import matching_bp
from .routes.notes import notes_bp
from .services.gemini_client import GeminiClient


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    configure_logging(app.config["LOG_LEVEL"])
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    # The SDK client is built lazily on first use, so the app starts without a key.
    app.extensions["gemini"] = GeminiClient(
        api_key=app.config["GEMINI_API_KEY"],
        model=app.config["GEMINI_MODEL"],
        timeout_seconds=app.config["GEMINI_TIMEOUT_SECONDS"],
        max_attempts=app.config["GEMINI_MAX_ATTEMPTS"],
        temperature=app.config["GEMINI_TEMPERATURE"],
        min_interval_seconds=app.config["GEMINI_MIN_INTERVAL_SECONDS"],
        max_retry_wait_seconds=app.config["GEMINI_MAX_RETRY_WAIT_SECONDS"],
    )

    register_error_handlers(app)
    app.register_blueprint(health_bp)
    app.register_blueprint(notes_bp)
    app.register_blueprint(extraction_bp)
    app.register_blueprint(matching_bp)
    app.register_blueprint(conversations_bp)
    app.register_blueprint(drafts_bp)

    app.logger.info("%s v%s started", app.config["APP_NAME"], app.config["APP_VERSION"])
    return app