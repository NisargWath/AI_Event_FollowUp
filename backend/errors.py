from http import HTTPStatus

from flask import jsonify
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    """Raised by services and routes to return a clean JSON error."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def register_error_handlers(app):
    @app.errorhandler(ApiError)
    def handle_api_error(err):
        return jsonify(
            error={
                "code": err.status_code,
                "name": HTTPStatus(err.status_code).phrase,
                "message": err.message,
            }
        ), err.status_code

    @app.errorhandler(HTTPException)
    def handle_http_error(err):
        return jsonify(
            error={"code": err.code, "name": err.name, "message": err.description}
        ), err.code

    @app.errorhandler(Exception)
    def handle_unexpected_error(err):
        # Log full details server-side; never leak internals to the client.
        app.logger.exception("Unhandled exception")
        return jsonify(
            error={
                "code": 500,
                "name": "Internal Server Error",
                "message": "An unexpected error occurred.",
            }
        ), 500