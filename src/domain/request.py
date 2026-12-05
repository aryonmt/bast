"""Run input: the business document submitted for one run."""

from pydantic import BaseModel, ConfigDict


class DocumentInput(BaseModel):
    """The business analysis document of a run (Markdown text, UTF-8)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str
    version: str
    markdown: str


class RunRequest(BaseModel):
    """Input of one run. Target, accounts and gate policy join it with their tasks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    document: DocumentInput
