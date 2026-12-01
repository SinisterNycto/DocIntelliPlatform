"""Request bodies. Unknown fields are rejected so clients can't smuggle e.g. `user_id`."""

from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    UrlConstraints,
    field_validator,
)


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


class SitemapSourceCreate(BaseModel):
    """Every page a site lists in its sitemap, crawled politely and kept in sync."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["sitemap"]
    url: Annotated[AnyHttpUrl, UrlConstraints(max_length=2048)]
    max_pages: int = Field(200, ge=1, le=1000)
    path_prefix: str | None = Field(None, pattern=r"^/[^\s?#]*$", max_length=200)
    schedule: Schedule = "weekly"


class GitSourceCreate(BaseModel):
    """The documentation files of a public GitHub or GitLab repository, kept in sync."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["git"]
    url: Annotated[AnyHttpUrl, UrlConstraints(max_length=2048)]
    ref: str = Field("HEAD", pattern=r"^[A-Za-z0-9._/-]{1,200}$")
    paths: list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(
        [], max_length=20
    )
    max_files: int = Field(200, ge=1, le=1000)
    schedule: Schedule = "weekly"

    @field_validator("paths")
    @classmethod
    def _no_parent_parts(cls, paths: list[str]) -> list[str]:
        if any(".." in path.replace("\\", "/").split("/") for path in paths):
            raise ValueError("paths must not contain '..'")
        return paths


# Each type has its own fields, discriminated on `type`.
SourceCreate = Annotated[
    UrlSourceCreate | SitemapSourceCreate | GitSourceCreate, Field(discriminator="type")
]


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


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    expires_in_days: Literal[30, 90, 365] = 90


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000)
