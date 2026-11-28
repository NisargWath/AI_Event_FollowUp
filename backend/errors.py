from flask import jsonify
from werkzeug.exceptions import HTTPException


def register_error_handlers(app):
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