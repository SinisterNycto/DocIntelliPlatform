"""Parse a `text/event-stream` body into `[(event, data)]` (data decoded from JSON)."""

import json


def parse_sse(body: str) -> list[tuple[str, object]]:
    events = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        name, data = None, []
        for line in block.split("\n"):
            if line.startswith(":") or not line:
                continue  # keepalive comment
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)
        if name is not None or data:
            events.append((name, json.loads("\n".join(data)) if data else None))
    return events
