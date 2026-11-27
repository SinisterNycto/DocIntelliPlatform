"""Print the OpenAPI schema: `make openapi` writes it to `backend/openapi.json`."""

import json

from app.core.config import Settings
from app.main import create_app


def render() -> str:
    # Request schemas hold no settings values (D30), so a local .env cannot change the output.
    return (
        json.dumps(create_app(Settings(ENV="development")).openapi(), indent=2, sort_keys=True)
        + "\n"
    )


if __name__ == "__main__":
    print(render(), end="")
