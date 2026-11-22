from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema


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
    user_id: str
    name: str
    description: str | None = ""
    status: str = "active"  # active | deleting (hidden while the worker removes its data)
    embedder_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)


class DocumentModel(BaseModel):
    id: PyObjectId | None = Field(alias="_id", default=None)
    project_id: str
    filename: str
    url: str | None = None
    status: str = "pending"  # pending, processing, completed, failed
    error_message: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)


class DocumentOut(BaseModel):
    """A document as the API returns it. Built from the Mongo row with `from_mongo`."""

    id: str
    project_id: str
    filename: str
    url: str | None = None
    title: str | None = None
    status: str
    progress: dict[str, int] = Field(default_factory=lambda: {"done": 0, "total": 0})
    error_message: str | None = None
    chunk_count: int = 0
    created_at: datetime

    @classmethod
    def from_mongo(cls, doc: dict) -> "DocumentOut":
        error = doc.get("error") or {}
        return cls(
            id=str(doc["_id"]),
            project_id=doc["project_id"],
            filename=doc.get("filename") or doc.get("uri", ""),
            url=doc.get("uri") if doc.get("kind") == "url" else None,
            title=doc.get("title"),
            status=doc["status"],
            progress=doc.get("progress") or {"done": 0, "total": 0},
            error_message=error.get("message"),
            chunk_count=doc.get("chunk_count") or 0,
            created_at=doc["created_at"],
        )


class ChatMessageModel(BaseModel):
    id: PyObjectId | None = Field(alias="_id", default=None)
    project_id: str
    role: str  # user, assistant
    content: str
    sources: list[dict[str, Any]] | None = []
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)


class ContextChunk(BaseModel):
    text: str
    source: dict[str, Any]


class ChatReply(ChatMessageModel):
    """An assistant message plus the chunks that were in its prompt (returned, never stored)."""

    contexts: list[ContextChunk] = []
