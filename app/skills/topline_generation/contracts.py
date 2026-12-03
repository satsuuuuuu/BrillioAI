from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
import re
import math


class ValueState(StrEnum):
    PRESENT = "PRESENT"
    MISSING = "MISSING"
    SUPPRESSED = "SUPPRESSED"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID = "INVALID"


class Unit(StrEnum):
    COUNT = "COUNT"
    WEIGHTED_COUNT = "WEIGHTED_COUNT"
    PERCENT = "PERCENT"
    PROPORTION = "PROPORTION"
    SCALE_POINT = "SCALE_POINT"
    UNKNOWN = "UNKNOWN"


class Metric(StrEnum):
    BASE = "BASE"
    FREQUENCY = "FREQUENCY"
    PERCENTAGE = "PERCENTAGE"
    MEAN = "MEAN"
    STANDARD_DEVIATION = "STANDARD_DEVIATION"
    STANDARD_ERROR = "STANDARD_ERROR"


class SubjectKind(StrEnum):
    PRODUCT = "PRODUCT"
    SHARED_GROUP = "SHARED_GROUP"


class ResponseKind(StrEnum):
    NONE = "NONE"
    CATEGORY = "CATEGORY"
    NET = "NET"


class BaseKind(StrEnum):
    UNWEIGHTED_RESPONDENTS = "UNWEIGHTED_RESPONDENTS"
    WEIGHTED_RESPONDENTS = "WEIGHTED_RESPONDENTS"
    PRODUCT_EVALUATIONS = "PRODUCT_EVALUATIONS"
    UNKNOWN = "UNKNOWN"


class MarkerState(StrEnum):
    PRESENT = "PRESENT"
    VERIFIED_BLANK = "VERIFIED_BLANK"
    ABSENT = "ABSENT"
    SUPPRESSED = "SUPPRESSED"
    UNAVAILABLE = "UNAVAILABLE"
    UNRESOLVED = "UNRESOLVED"


class ValidationState(StrEnum):
    NOT_VALIDATED = "NOT_VALIDATED"
    PASS = "PASS"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    FAILED = "FAILED"


def _require_text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonblank text")


@dataclass(frozen=True, slots=True)
class SourceLocation:
    workbook_id: str
    worksheet: str
    coordinate: str

    def __post_init__(self) -> None:
        _require_text(self.workbook_id, "workbook_id")
        _require_text(self.worksheet, "worksheet")
        match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", self.coordinate)
        if not match:
            raise ValueError("Expected an A1-style cell coordinate")
        column = 0
        for letter in match[1]:
            column = column * 26 + ord(letter) - ord("A") + 1
        if column > 16384 or int(match[2]) > 1048576:
            raise ValueError("Cell coordinate exceeds XLSX limits")


def _require_provenance(locations: tuple[SourceLocation, ...], *, allow_empty=False) -> None:
    if (not isinstance(locations, tuple)
        or (not allow_empty and not locations)
        or not all(isinstance(location, SourceLocation) for location in locations)):
        raise ValueError("Expected source cell provenance")


@dataclass(frozen=True, slots=True)
class StatisticalScope:
    project_id: str
    panel_id: str
    question_id: str
    table_id: str
    subject_kind: SubjectKind
    subject_id: str
    banner_path: tuple[str, ...]
    condition_id: str

    def __post_init__(self) -> None:
        for name in ("project_id", "panel_id", "question_id", "table_id",
                     "subject_id", "condition_id"):
            _require_text(getattr(self, name), name)
        if not isinstance(self.subject_kind, SubjectKind):
            raise ValueError("Invalid subject kind")
        if not isinstance(self.banner_path, tuple) or not self.banner_path:
            raise ValueError("A resolved banner path is required")
        for part in self.banner_path:
            _require_text(part, "banner path component")


@dataclass(frozen=True, slots=True)
class StatisticalIdentity:
    scope: StatisticalScope
    metric: Metric
    response_kind: ResponseKind = ResponseKind.NONE
    response_id: str | None = None
    scale_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.scope, StatisticalScope):
            raise ValueError("Invalid statistical scope")
        if not isinstance(self.metric, Metric) or not isinstance(self.response_kind, ResponseKind):
            raise ValueError("Invalid metric or response kind")
        if self.scale_id is not None:
            _require_text(self.scale_id, "scale_id")
        if self.response_kind == ResponseKind.NONE:
            if self.response_id is not None:
                raise ValueError("Response ID requires a response kind")
        else:
            _require_text(self.response_id, "response_id")


@dataclass(frozen=True, slots=True)
class NumericValue:
    raw: str | int | float | Decimal | None
    normalized: Decimal | None
    unit: Unit
    state: ValueState

    def __post_init__(self) -> None:
        if not isinstance(self.state, ValueState) or not isinstance(self.unit, Unit):
            raise ValueError("Invalid value state or unit")
        if self.state == ValueState.PRESENT:
            if (self.raw is None or isinstance(self.raw, bool)
                or not isinstance(self.raw, (str, int, float, Decimal))
                or isinstance(self.raw, str) and not self.raw.strip()
                or isinstance(self.raw, float) and not math.isfinite(self.raw)
                or isinstance(self.raw, Decimal) and not self.raw.is_finite()):
                raise ValueError("Present value requires numeric source evidence")
            if not isinstance(self.normalized, Decimal):
                raise ValueError("Present value requires a Decimal")
            if not self.normalized.is_finite():
                raise ValueError("Nonfinite numerical value")
            if self.unit == Unit.COUNT and (
                self.normalized < 0 or
                self.normalized != self.normalized.to_integral_value()
            ):
                raise ValueError("Unweighted counts must be nonnegative integers")
        elif self.normalized is not None:
            raise ValueError("Unavailable values cannot carry a normalized number")


@dataclass(frozen=True, slots=True)
class RespondentBase:
    base_id: str
    scope: StatisticalScope
    kind: BaseKind
    value: NumericValue
    provenance: tuple[SourceLocation, ...]
    weighting_id: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.base_id, "base_id")
        if not isinstance(self.kind, BaseKind):
            raise ValueError("Invalid base kind")
        _require_provenance(self.provenance)
        if self.weighting_id is not None:
            _require_text(self.weighting_id, "weighting_id")
        if self.value.normalized is not None and self.value.normalized < 0:
            raise ValueError("Respondent base cannot be negative")
        expected = {
            BaseKind.UNWEIGHTED_RESPONDENTS: Unit.COUNT,
            BaseKind.WEIGHTED_RESPONDENTS: Unit.WEIGHTED_COUNT,
        }.get(self.kind)
        if expected is not None and self.value.unit not in (expected, Unit.UNKNOWN):
            raise ValueError("Base kind and numerical unit conflict")
        if self.value.unit not in (Unit.COUNT, Unit.WEIGHTED_COUNT, Unit.UNKNOWN):
            raise ValueError("Invalid base unit")


@dataclass(frozen=True, slots=True)
class SourceStatisticalRecord:
    record_id: str
    identity: StatisticalIdentity
    question_label: str
    value: NumericValue
    provenance: tuple[SourceLocation, ...]
    response_label: str | None = None
    base: RespondentBase | None = None
    validation: ValidationState = ValidationState.NOT_VALIDATED

    def __post_init__(self) -> None:
        _require_text(self.record_id, "record_id")
        _require_provenance(self.provenance)
        expected_units = {
            Metric.BASE: (Unit.COUNT, Unit.WEIGHTED_COUNT),
            Metric.FREQUENCY: (Unit.COUNT, Unit.WEIGHTED_COUNT),
            Metric.PERCENTAGE: (Unit.PERCENT, Unit.PROPORTION),
            Metric.MEAN: (Unit.SCALE_POINT,),
            Metric.STANDARD_DEVIATION: (Unit.SCALE_POINT,),
            Metric.STANDARD_ERROR: (Unit.SCALE_POINT,),
        }
        if self.value.unit not in (*expected_units[self.identity.metric], Unit.UNKNOWN):
            raise ValueError("Statistical metric and numerical unit conflict")


@dataclass(frozen=True, slots=True)
class SignificanceRecord:
    statistical_record_id: str
    receiving_subject_id: str
    state: MarkerState
    raw_marker: str | None
    provenance: tuple[SourceLocation, ...] = ()
    comparison_group_id: str | None = None
    referenced_subject_ids: tuple[str, ...] = ()
    confidence_legend: str | None = None
    validation: ValidationState = ValidationState.NOT_VALIDATED

    def __post_init__(self) -> None:
        _require_text(self.statistical_record_id, "statistical_record_id")
        _require_text(self.receiving_subject_id, "receiving_subject_id")
        if not isinstance(self.state, MarkerState):
            raise ValueError("Invalid marker state")
        _require_provenance(self.provenance, allow_empty=True)
        if not isinstance(self.referenced_subject_ids, tuple):
            raise ValueError("Comparison subject IDs must be a tuple")
        for subject_id in self.referenced_subject_ids:
            _require_text(subject_id, "referenced_subject_id")
        if self.comparison_group_id is not None:
            _require_text(self.comparison_group_id, "comparison_group_id")
        if self.state == MarkerState.PRESENT:
            _require_text(self.raw_marker, "raw_marker")
        if self.state in (MarkerState.PRESENT, MarkerState.VERIFIED_BLANK):
            if not self.provenance:
                raise ValueError("Observed marker state requires provenance")
        if self.state == MarkerState.ABSENT and (self.raw_marker is not None or self.provenance):
            raise ValueError("Absent marker cannot have invented cell evidence")
        if self.state == MarkerState.VERIFIED_BLANK and self.raw_marker not in (None, ""):
            raise ValueError("Verified blank marker cannot contain notation")
