"""Read-only destination evidence contracts; never authorize workbook writes."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
import re
from .contracts import (SourceLocation, Metric, Unit, SubjectKind, ResponseKind,
                        ValidationState)

class SectionKind(StrEnum):
    HEDONICS = 'HEDONICS'
    JUST_RIGHT = 'JUST_RIGHT'
    PREFERENCE = 'PREFERENCE'
    OVERALL_LIKING = 'OVERALL_LIKING'
    PURCHASE_INTENTION = 'PURCHASE_INTENTION'
    UNKNOWN = 'UNKNOWN'

class CellState(StrEnum):
    BLANK = 'BLANK'
    NUMBER = 'NUMBER'
    TEXT = 'TEXT'
    FORMULA = 'FORMULA'
    BOOLEAN = 'BOOLEAN'
    ERROR = 'ERROR'
    OTHER = 'OTHER'

class ValueKind(StrEnum):
    NUMERIC = 'NUMERIC'
    SIGNIFICANCE = 'SIGNIFICANCE'

class Eligibility(StrEnum):
    UNRESOLVED = 'UNRESOLVED'
    CANDIDATE = 'CANDIDATE'
    PROTECTED = 'PROTECTED'
    EXCLUDED = 'EXCLUDED'


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{name} requires nonblank text')


def _optional(value, name):
    if value is not None:
        _text(value, name)


def _locations(values, workbook_id):
    if not isinstance(values, tuple) or not all(isinstance(x, SourceLocation) and x.workbook_id == workbook_id for x in values):
        raise ValueError('Expected same-workbook cell evidence')


@dataclass(frozen=True, slots=True)
class DestinationScope:
    project_id: str | None = None
    panel_id: str | None = None
    question_id: str | None = None
    subject_kind: SubjectKind | None = None
    subject_id: str | None = None
    banner_path: tuple[str, ...] = ()
    condition_id: str | None = None
    base_definition_id: str | None = None
    scale_id: str | None = None

    def __post_init__(self):
        for name in ('project_id', 'panel_id', 'question_id', 'subject_id', 'condition_id', 'base_definition_id', 'scale_id'):
            _optional(getattr(self, name), name)
        if self.question_id is not None and not re.fullmatch(r'[QP][0-9]+(?:\.[0-9]+)*', self.question_id):
            raise ValueError('Expected complete canonical Q/P identifier')
        if self.subject_kind is not None and not isinstance(self.subject_kind, SubjectKind):
            raise ValueError('Invalid subject kind')
        if (self.subject_kind is None) != (self.subject_id is None):
            raise ValueError('Subject kind and identity must be supplied together')
        if not isinstance(self.banner_path, tuple):
            raise ValueError('Banner path must be a tuple')
        for part in self.banner_path:
            _text(part, 'banner component')

    @property
    def complete(self):
        return all(x is not None for x in (self.project_id, self.panel_id, self.question_id,
                   self.subject_kind, self.subject_id, self.condition_id, self.base_definition_id)) and bool(self.banner_path)


@dataclass(frozen=True, slots=True)
class CellSnapshot:
    location: SourceLocation
    state: CellState
    raw: str | bool | None = None
    number: Decimal | None = None
    style_id: int | None = None
    number_format: str | None = None
    merged: bool | None = None
    sheet_protected: bool | None = None
    locked: bool | None = None
    hidden: bool | None = None
    formatting_inventory_complete: bool = False

    def __post_init__(self):
        if not isinstance(self.location, SourceLocation) or not isinstance(self.state, CellState):
            raise ValueError('Invalid cell location or state')
        if self.state == CellState.NUMBER:
            if not isinstance(self.raw, str) or not isinstance(self.number, Decimal) or not self.number.is_finite():
                raise ValueError('Number requires finite Decimal and original token')
            try:
                original = Decimal(self.raw)
            except InvalidOperation as exc:
                raise ValueError('Invalid numerical token') from exc
            if not original.is_finite() or original != self.number:
                raise ValueError('Numerical token differs from Decimal')
        elif self.number is not None:
            raise ValueError('Only numerical cells may carry a number')
        if self.state == CellState.BLANK and self.raw is not None:
            raise ValueError('Blank cells cannot contain evidence of a value')
        if self.state == CellState.BOOLEAN and type(self.raw) is not bool:
            raise ValueError('Boolean requires bool evidence')
        if self.state not in (CellState.BLANK, CellState.BOOLEAN) and not isinstance(self.raw, str):
            raise ValueError('Raw cell evidence must be text')
        if self.state == CellState.FORMULA and not self.raw.startswith('='):
            raise ValueError('Formula must preserve expression')
        if self.style_id is not None and (type(self.style_id) is not int or self.style_id < 0):
            raise ValueError('Invalid style identity')
        _optional(self.number_format, 'number format')
        for name in ('merged', 'sheet_protected', 'locked', 'hidden'):
            if getattr(self, name) is not None and type(getattr(self, name)) is not bool:
                raise ValueError('Protection flags must be boolean or unresolved')
        if type(self.formatting_inventory_complete) is not bool:
            raise ValueError('Invalid formatting inventory state')

    @property
    def protection_clear(self):
        # Locked cells on an unprotected sheet are not inherently protected.
        return (self.state in (CellState.BLANK, CellState.NUMBER, CellState.TEXT)
                and self.merged is False and self.hidden is False
                and self.sheet_protected is False and self.locked is not None
                and self.formatting_inventory_complete and self.style_id is not None
                and self.number_format is not None)


@dataclass(frozen=True, slots=True)
class DestinationRecord:
    destination_id: str
    workbook_sha256: str
    section: SectionKind
    scope: DestinationScope
    cell: CellSnapshot
    value_kind: ValueKind
    metric: Metric | None = None
    unit: Unit = Unit.UNKNOWN
    response_kind: ResponseKind = ResponseKind.NONE
    response_id: str | None = None
    metric_label: str | None = None
    question_label: str | None = None
    response_label: str | None = None
    evidence: tuple[SourceLocation, ...] = ()
    eligibility: Eligibility = Eligibility.UNRESOLVED
    validation: ValidationState = ValidationState.NOT_VALIDATED
    associated_destination_id: str | None = None
    comparison_group_id: str | None = None
    comparison_label: str | None = None

    def __post_init__(self):
        _text(self.destination_id, 'destination id')
        if not isinstance(self.workbook_sha256, str) or not re.fullmatch('[0-9a-f]{64}', self.workbook_sha256):
            raise ValueError('Expected SHA-256 fingerprint')
        for value, cls in ((self.section, SectionKind), (self.scope, DestinationScope), (self.cell, CellSnapshot), (self.value_kind, ValueKind), (self.unit, Unit), (self.response_kind, ResponseKind), (self.eligibility, Eligibility), (self.validation, ValidationState)):
            if not isinstance(value, cls):
                raise ValueError('Invalid destination contract field')
        if self.metric is not None and not isinstance(self.metric, Metric):
            raise ValueError('Invalid metric')
        for name in ('response_id','metric_label','question_label','response_label','associated_destination_id','comparison_group_id','comparison_label'):
            _optional(getattr(self, name), name)
        if (self.response_kind == ResponseKind.NONE) != (self.response_id is None):
            raise ValueError('Response identity and kind must agree')
        _locations(self.evidence, self.cell.location.workbook_id)
        allowed = {Metric.BASE: (Unit.COUNT, Unit.WEIGHTED_COUNT), Metric.FREQUENCY: (Unit.COUNT, Unit.WEIGHTED_COUNT), Metric.PERCENTAGE: (Unit.PERCENT, Unit.PROPORTION), Metric.MEAN: (Unit.SCALE_POINT,), Metric.STANDARD_DEVIATION: (Unit.SCALE_POINT,), Metric.STANDARD_ERROR: (Unit.SCALE_POINT,)}
        if self.value_kind == ValueKind.SIGNIFICANCE:
            if self.unit != Unit.UNKNOWN or self.associated_destination_id == self.destination_id:
                raise ValueError('Invalid significance destination')
        elif any(x is not None for x in (self.associated_destination_id, self.comparison_group_id, self.comparison_label)):
            raise ValueError('Comparison fields belong to significance destinations')
        elif self.metric is not None and self.unit not in (*allowed[self.metric], Unit.UNKNOWN):
            raise ValueError('Metric and destination unit conflict')
        if self.eligibility == Eligibility.CANDIDATE:
            if not (self.cell.protection_clear and self.scope.complete and self.evidence
                    and self.metric is not None and self.section != SectionKind.UNKNOWN
                    and self.validation == ValidationState.PASS):
                raise ValueError('Candidate requires resolved evidence and clear protection')
            if (self.section in (SectionKind.HEDONICS, SectionKind.JUST_RIGHT, SectionKind.OVERALL_LIKING, SectionKind.PURCHASE_INTENTION) and self.metric != Metric.BASE and self.scope.scale_id is None):
                raise ValueError('Scale definition required for score or scale response candidate')
            if self.value_kind == ValueKind.NUMERIC:
                if self.unit == Unit.UNKNOWN or self.cell.state not in (CellState.BLANK, CellState.NUMBER):
                    raise ValueError('Numeric candidate requires known unit and numeric/blank cell')
                if self.metric in (Metric.FREQUENCY, Metric.PERCENTAGE) and self.response_kind == ResponseKind.NONE:
                    raise ValueError('Distribution candidate requires response identity')
            elif not (self.associated_destination_id and self.comparison_group_id and self.cell.state in (CellState.BLANK, CellState.TEXT)):
                raise ValueError('Marker candidate requires linked statistic and comparison group')

    @property
    def requires_replacement_approval(self):
        return self.cell.state != CellState.BLANK


@dataclass(frozen=True, slots=True)
class DestinationIssue:
    code: str
    message: str
    location: SourceLocation | None = None

    def __post_init__(self):
        _text(self.code, 'diagnostic code')
        _text(self.message, 'diagnostic message')
        if self.location is not None and not isinstance(self.location, SourceLocation):
            raise ValueError('Invalid issue location')


@dataclass(frozen=True, slots=True)
class DestinationCatalog:
    workbook_id: str
    workbook_sha256: str
    records: tuple[DestinationRecord, ...]
    issues: tuple[DestinationIssue, ...] = ()
    status: ValidationState = ValidationState.NOT_VALIDATED

    def __post_init__(self):
        _text(self.workbook_id, 'workbook id')
        if not re.fullmatch('[0-9a-f]{64}', self.workbook_sha256):
            raise ValueError('Invalid fingerprint')
        if not isinstance(self.status, ValidationState) or not isinstance(self.records, tuple) or not isinstance(self.issues, tuple):
            raise ValueError('Invalid catalog fields')
        ids, locations = {}, set()
        for record in self.records:
            if not isinstance(record, DestinationRecord) or record.cell.location.workbook_id != self.workbook_id or record.workbook_sha256 != self.workbook_sha256:
                raise ValueError('Foreign destination record')
            if record.destination_id in ids or record.cell.location in locations:
                raise ValueError('Duplicate destination identity or cell')
            ids[record.destination_id] = record
            locations.add(record.cell.location)
        for issue in self.issues:
            if not isinstance(issue, DestinationIssue) or (issue.location is not None and issue.location.workbook_id != self.workbook_id):
                raise ValueError('Foreign or invalid diagnostic')
        for record in self.records:
            if record.associated_destination_id is not None:
                target = ids.get(record.associated_destination_id)
                if target is None or target.value_kind != ValueKind.NUMERIC or target.cell.location.worksheet != record.cell.location.worksheet or target.scope != record.scope or target.metric != record.metric or target.response_kind != record.response_kind or target.response_id != record.response_id:
                    raise ValueError('Marker link must identify matching numeric destination')
        if self.status == ValidationState.PASS and (self.issues or not self.records or any(r.eligibility == Eligibility.UNRESOLVED or r.validation != ValidationState.PASS for r in self.records)):
            raise ValueError('Unresolved or empty catalog cannot pass')
