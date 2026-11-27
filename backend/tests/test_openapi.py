"""The API contract: typed routes, stable operation ids, one error shape, a current snapshot."""

import json
import re
from pathlib import Path

from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.sse import EventSourceResponse

from app.core.config import Settings
from app.main import create_app

SNAPSHOT = Path(__file__).resolve().parents[1] / "openapi.json"
ERROR_REF = "#/components/schemas/ErrorResponse"


def _app():
    return create_app(Settings(ENV="development"))


def _response_class(route):
    """FastAPI wraps the default response class in a placeholder until a route sets its own."""
    return getattr(route.response_class, "value", route.response_class)


def _routes(app) -> list:
    """Route contexts of every API route in the schema (FastAPI nests included routers)."""
    contexts = [
        c
        for c in iter_route_contexts(app.routes)
        if isinstance(c.original_route, APIRoute) and c.include_in_schema
    ]
    assert contexts
    return contexts


def _walk(node):
    """Every dict nested anywhere in a JSON document."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def test_schema_generates():
    schema = _app().openapi()

    assert schema["openapi"]
    assert schema["paths"]
    assert "ErrorResponse" in schema["components"]["schemas"]


def test_every_route_is_typed():
    for route in _routes(_app()):
        label = f"{sorted(route.methods)} {route.path}"
        assert (
            route.response_model is not None
            or route.status_code == 204
            or issubclass(_response_class(route), EventSourceResponse)
        ), f"{label} has no response model"
        assert route.tags, f"{label} has no tags"
        assert re.fullmatch(r"[a-z][a-z0-9_]*", route.name), label


def test_operation_ids_unique():
    schema = _app().openapi()
    ids = [
        op["operationId"]
        for path_item in schema["paths"].values()
        for op in path_item.values()
        if isinstance(op, dict)
    ]

    assert ids
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", i) for i in ids)


def test_operation_id_is_the_handler_name():
    app = _app()
    names = {r.name for r in _routes(app)}
    ids = {
        op["operationId"]
        for path_item in app.openapi()["paths"].values()
        for op in path_item.values()
        if isinstance(op, dict)
    }

    assert ids == names


def test_declared_errors_use_error_response():
    schema = _app().openapi()
    checked = 0
    for path, path_item in schema["paths"].items():
        for method, op in path_item.items():
            for code, response in op.get("responses", {}).items():
                if code == "422" or not (code.startswith("4") or code.startswith("5")):
                    continue
                checked += 1
                ref = response["content"]["application/json"]["schema"]["$ref"]
                assert ref == ERROR_REF, f"{method} {path} {code}"
    assert checked


def test_422_is_fastapi_validation_only():
    schema = _app().openapi()
    checked = 0
    for path, path_item in schema["paths"].items():
        for method, op in path_item.items():
            response = op.get("responses", {}).get("422")
            if response:
                checked += 1
                ref = response["content"]["application/json"]["schema"]["$ref"]
                assert ref == "#/components/schemas/HTTPValidationError", f"{method} {path}"
    assert checked


def test_no_underscore_id_in_responses():
    schema = _app().openapi()
    for name, model in schema["components"]["schemas"].items():
        assert "_id" not in model.get("properties", {}), name


def test_snapshot_is_current():
    current = json.dumps(_app().openapi(), indent=2, sort_keys=True) + "\n"

    assert SNAPSHOT.exists(), "run make openapi"
    assert SNAPSHOT.read_text() == current, "openapi.json is stale: run make openapi"
