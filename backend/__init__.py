import importlib
import pkgutil
from pathlib import Path

from flask import Blueprint, Flask
from .auth import auth_bp, register_authentication
from . import db
from . import routes as routes_package
from .config import BASE_DIR, Config
from .errors import register_error_handlers
from .logging_config import configure_logging
from .services.gemini_client import GeminiClient


def register_blueprints(app: Flask) -> None:
    """Register every Blueprint defined in backend/routes/*.py, so a new route file needs no edit here."""
    for info in sorted(pkgutil.iter_modules(routes_package.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{routes_package.__name__}.{info.name}")
        for value in vars(module).values():
            if isinstance(value, Blueprint) and value.name not in app.blueprints:
                app.register_blueprint(value)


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
    register_blueprints(app)

    app.register_blueprint(auth_bp)
    register_authentication(app)

    app.logger.info("%s v%s started", app.config["APP_NAME"], app.config["APP_VERSION"])
    return app
