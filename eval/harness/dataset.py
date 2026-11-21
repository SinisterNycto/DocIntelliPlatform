"""Question set and corpus manifest models."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ItemType = Literal["single_hop", "multi_hop", "unanswerable", "multi_turn"]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str
    quote: str = Field(min_length=1)


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    corpus: str
    type: ItemType
    turns: list[str] = Field(min_length=1)
    standalone: str
    answer: str | None
    evidence: list[Evidence]
    absent_terms: list[str] = []

    @model_validator(mode="after")
    def _check_shape(self):
        if self.type == "unanswerable":
            if self.answer is not None or self.evidence:
                raise ValueError("unanswerable items have no answer and no evidence")
        elif self.answer is None or not self.evidence:
            raise ValueError("answerable items need an answer and evidence")
        if self.type == "multi_turn":
            if len(self.turns) < 2:
                raise ValueError("multi_turn items need at least two turns")
        elif len(self.turns) != 1 or self.standalone != self.turns[0]:
            raise ValueError("single-turn items have one turn equal to standalone")
        if self.type == "multi_hop" and len(self.evidence) < 2:
            raise ValueError("multi_hop items need at least two evidence quotes")
        return self


def load_items(path: Path) -> list[Item]:
    items = [Item(**json.loads(line)) for line in path.read_text().splitlines() if line.strip()]
    seen: set[str] = set()
    for item in items:
        if item.id in seen:
            raise ValueError(f"duplicate item id {item.id}")
        seen.add(item.id)
    return items


class CorpusDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str
    kind: Literal["url", "pdf"]
    location: str
    filename: str | None = None
    snapshot: str
    sha256: str | None = None


class Corpus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    docs: list[CorpusDoc]


def load_manifest(path: Path) -> list[Corpus]:
    return [Corpus(**corpus) for corpus in json.loads(path.read_text())["corpora"]]
