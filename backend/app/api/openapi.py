"""OpenAPI helpers: operation ids equal handler names, and extra models can join the schema."""

from collections.abc import Sequence

from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

_REF_TEMPLATE = "#/components/schemas/{model}"


def operation_id(route: APIRoute) -> str:
    """Generated clients name their methods after this, so it is the handler's function name."""
    return route.name


def install_openapi(app: FastAPI, extra_models: Sequence[type[BaseModel]] = ()) -> None:
    """Make `app.openapi()` also list `extra_models` (e.g. SSE payloads no route returns)."""
    default_openapi = app.openapi

    def openapi() -> dict:
        schema = default_openapi()
        if extra_models:
            _, definitions = models_json_schema(
                [(model, "serialization") for model in extra_models], ref_template=_REF_TEMPLATE
            )
            components = schema.setdefault("components", {}).setdefault("schemas", {})
            for name, definition in definitions.get("$defs", {}).items():
                components.setdefault(name, definition)
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
