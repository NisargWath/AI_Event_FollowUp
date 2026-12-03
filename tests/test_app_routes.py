import importlib
import pkgutil

from flask import Blueprint

from backend import routes


def defined_blueprints():
    names = set()
    for info in pkgutil.iter_modules(routes.__path__):
        module = importlib.import_module(f"backend.routes.{info.name}")
        names |= {v.name for v in vars(module).values() if isinstance(v, Blueprint)}
    return names


def test_every_blueprint_defined_in_routes_is_registered(app):
    defined = defined_blueprints()
    assert defined and defined <= set(app.blueprints)


def test_the_known_blueprints_and_key_routes_exist(app):
    assert {"health", "notes", "extraction", "matching", "conversations", "drafts", "priority"} <= set(app.blueprints)
    rules = {str(r) for r in app.url_map.iter_rules()}
    assert "/api/events/<int:event_id>/queue" in rules
    assert "/api/conversations/<int:conversation_id>/draft" in rules