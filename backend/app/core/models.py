from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from bson import ObjectId
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema

from app.core.workspace import Principal


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


# For every datetime a response returns: PyMongo reads back naive UTC, and JSON without an offset
# is read by a browser as local time.
UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class PyObjectId(ObjectId):
    @classmethod
    def __get_pydantic_core_schema__(
        cls, _source_type: Any, _handler: Any
    ) -> core_schema.CoreSchema:
        return core_schema.union_schema(
            [
                core_schema.is_instance_schema(ObjectId),
                core_schema.chain_schema(
                    [
                        core_schema.str_schema(),
                        core_schema.no_info_plain_validator_function(cls.validate),
                    ]
                ),
            ],
            # ObjectIds stay ObjectIds for Mongo (python mode) and become strings in JSON.
            serialization=core_schema.plain_serializer_function_ser_schema(str, when_used="json"),
        )

    @classmethod
    def validate(cls, v):
        if not ObjectId.is_valid(v):
            raise ValueError("Invalid objectid")
        return ObjectId(v)

    @classmethod
    def __get_pydantic_json_schema__(
        cls, _core_schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return {"type": "string"}


class ProjectModel(BaseModel):
    id: PyObjectId | None = Field(alias="_id", default=None)
    user_id: str  # who created it
    org_id: str | None = None  # the Clerk organization it belongs to; none means personal
    name: str
    description: str | None = ""
    status: str = "active"  # active | deleting (hidden while the worker removes its data)
    embedder_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)


class ProjectOut(BaseModel):
    """A project as the API returns it (`id`, never `_id`). Built from the Mongo row."""

    id: str
    name: str
    description: str
    status: Literal["active", "deleting"]
    embedder_id: str | None = None
    created_at: UtcDatetime
    org_id: str | None
    can_manage: bool

    @classmethod
    def from_mongo(cls, doc: dict, who: Principal) -> "ProjectOut":
        return cls(
            id=str(doc["_id"]),
            name=doc["name"],
            description=doc.get("description") or "",
            status=doc.get("status") or "active",
            embedder_id=doc.get("embedder_id"),
            created_at=doc["created_at"],
            org_id=doc.get("org_id"),
            can_manage=who.can_manage,
        )
