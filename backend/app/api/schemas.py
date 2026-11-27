"""Request bodies. Unknown fields are rejected so clients can't smuggle e.g. `user_id`."""

from typing import Annotated, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, UrlConstraints


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)


Schedule = Literal["off", "daily", "weekly"]


class UrlSourceCreate(BaseModel):
    """A single web page (or Markdown/text file) fetched from a URL."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["url"]
    url: Annotated[AnyHttpUrl, UrlConstraints(max_length=2048)]
    schedule: Schedule = "off"


# Sitemap and Git sources join this union (each with its own fields, discriminated on `type`).
SourceCreate = Annotated[UrlSourceCreate, Field(discriminator="type")]


class SourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule: Schedule


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=10, ge=1, le=50)


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=4000)


class ThreadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=100)


class ThreadUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=100)


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000)
