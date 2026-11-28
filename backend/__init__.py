from pathlib import Path

from flask import Flask

from . import db
from .config import BASE_DIR, Config
from .errors import register_error_handlers
from .logging_config import configure_logging
from .routes.health import health_bp
from .routes.notes import notes_bp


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
    register_error_handlers(app)
    app.register_blueprint(health_bp)
    app.register_blueprint(notes_bp)

    app.logger.info("%s v%s started", app.config["APP_NAME"], app.config["APP_VERSION"])
    return app