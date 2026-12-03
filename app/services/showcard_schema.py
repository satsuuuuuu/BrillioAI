from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class ShowcardProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    number: str | None = None
    round: str | None = None
    language: str = Field(min_length=1)


class ShowcardVariant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["BUMO", "PRODUCT_SEQUENCE", "OTHER"]
    values: list[str] = Field(min_length=1)


class ShowcardResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: int | str
    english: str = Field(min_length=1)
    translation: str | None = None


class ShowcardEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    showcard_id: str = Field(min_length=1)
    question_ids: list[str] = Field(min_length=1)
    scale_type: Literal["HEDONICS", "JAR", "OTHER_RATING", "BUMO", "PRODUCT_PREFERENCE", "OTHER"]
    orientation: Literal["POSITIVE", "NEGATIVE", "PROJECT_SPECIFIC"]
    language: str = Field(min_length=1)
    variant: ShowcardVariant | None = None
    source_locations: list[str] = Field(min_length=1)
    display_conditions: list[str] = Field(default_factory=list)
    responses: list[ShowcardResponse] = Field(min_length=1)


class ShowcardIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class ShowcardPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: ShowcardProject
    source_questionnaire: str = Field(min_length=1)
    scope: str = Field(default="main evaluation", min_length=1)
    orientation: Literal["POSITIVE", "NEGATIVE", "PROJECT_SPECIFIC"] = "POSITIVE"
    cards: list[ShowcardEntry] = Field(default_factory=list)
    excluded: list[ShowcardIssue] = Field(default_factory=list)
    issues: list[ShowcardIssue] = Field(default_factory=list)


class DocxTextEdit(BaseModel):
    find_text: str
    replace_text: str
    occurrence: int = Field(default=0, ge=0)


class DocxEditRequest(BaseModel):
    target_filename: str
    edits: list[DocxTextEdit] = Field(default_factory=list)
    convert_to_pdf: bool = True


class ShowcardRunResult(BaseModel):
    mode: Literal["generate_showcards", "edit_docx"]
    answer: str
    report_text: str
    artifact_file: str | None = None
    output_path: str | None = None
    pdf_file: str | None = None
    pdf_path: str | None = None
    qa_report_file: str | None = None
    qa_report_path: str | None = None
    json_file: str | None = None
    json_path: str | None = None
    card_count: int = 0
    edits_applied: int = 0
    qa: dict[str, object] = Field(default_factory=dict)
