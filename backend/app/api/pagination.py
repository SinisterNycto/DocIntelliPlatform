"""Keyset pagination: an opaque cursor naming the last row a client saw."""

import base64
from datetime import UTC, datetime

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException


def encode_cursor(at: datetime, oid: ObjectId) -> str:
    """Urlsafe base64 of `"{iso timestamp}|{object id}"`."""
    if at.tzinfo is None:  # PyMongo returns naive UTC datetimes
        at = at.replace(tzinfo=UTC)
    return base64.urlsafe_b64encode(f"{at.isoformat()}|{oid}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, ObjectId]:
    try:
        text = base64.urlsafe_b64decode(cursor.encode()).decode()
        iso, oid = text.split("|")
        at = datetime.fromisoformat(iso)
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        return at, ObjectId(oid)
    except (ValueError, TypeError, InvalidId) as exc:  # binascii.Error is a ValueError
        raise HTTPException(status_code=400, detail="invalid cursor") from exc


def before(field: str, cursor: str | None) -> dict:
    """Filter for rows strictly older than the cursor under a `(field desc, _id desc)` sort."""
    if cursor is None:
        return {}
    at, oid = decode_cursor(cursor)
    return {"$or": [{field: {"$lt": at}}, {field: at, "_id": {"$lt": oid}}]}
