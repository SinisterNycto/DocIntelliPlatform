from datetime import UTC, datetime

import pytest
from bson import ObjectId
from fastapi import HTTPException

from app.api.pagination import before, decode_cursor, encode_cursor

T = datetime(2026, 5, 1, 12, 30, 15, 123000, tzinfo=UTC)


def test_cursor_round_trip():
    oid = ObjectId()

    cursor = encode_cursor(T, oid)

    assert decode_cursor(cursor) == (T, oid)


@pytest.mark.parametrize("cursor", ["", "!!!", "bm90LWEtY3Vyc29y", "MjAyNnxub3Qtb2lk"])
def test_bad_cursor_is_400(cursor):
    with pytest.raises(HTTPException) as caught:
        decode_cursor(cursor)

    assert caught.value.status_code == 400
    assert caught.value.detail == "invalid cursor"


def test_no_cursor_is_no_filter():
    assert before("created_at", None) == {}


async def test_keyset_breaks_ties_by_id(db):
    ids = [(await db.items.insert_one({"at": T})).inserted_id for _ in range(3)]
    seen, cursor = [], None
    for _ in range(5):
        rows = [
            row
            async for row in db.items.find(before("at", cursor))
            .sort([("at", -1), ("_id", -1)])
            .limit(1)
        ]
        if not rows:
            break
        seen.append(rows[0]["_id"])
        cursor = encode_cursor(rows[0]["at"], rows[0]["_id"])

    assert seen == sorted(ids, reverse=True)
