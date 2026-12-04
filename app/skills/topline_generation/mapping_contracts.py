"""Read-only mapping claims. Structural checks are not proof of equivalence.

No source selection, value conversion, approval or workbook writing occurs here.
Later mapping stages must independently verify every evidence reference.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
import re

from .contracts import Metric, ResponseKind, SourceLocation, ValidationState
from .destination_contracts import DestinationCatalog, DestinationRecord, SectionKind, ValueKind


class MappingStatus(StrEnum):
    MATCHED = 'MATCHED'
    UNMATCHED = 'UNMATCHED'
    AMBIGUOUS = 'AMBIGUOUS'
    CONFLICT = 'CONFLICT'


class SourceKind(StrEnum):
    BASE = 'BASE'
    STATISTIC = 'STATISTIC'
    SIGNIFICANCE = 'SIGNIFICANCE'


class MatchDimension(StrEnum):
    PROJECT = 'PROJECT'
    PANEL = 'PANEL'
    QUESTION = 'QUESTION'
    SUBJECT = 'SUBJECT'
    BANNER = 'BANNER'
    CONDITION = 'CONDITION'
    BASE = 'BASE'
    METRIC = 'METRIC'
    RESPONSE = 'RESPONSE'
    SCALE = 'SCALE'
    UNIT = 'UNIT'
    VALUE_STATE = 'VALUE_STATE'
    COMPARISON = 'COMPARISON'


def _text(value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Nonblank identifier required.')


def _sha(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('Expected SHA-256 fingerprint.')


def _texts(values: tuple[str, ...]) -> None:
    if not isinstance(values, tuple):
        raise ValueError('Expected immutable identifier tuple.')
    for v in values:
        _text(v)
    if len(set(values)) != len(values):
        raise ValueError('Duplicate identifiers.')


@dataclass(frozen=True, slots=True)
class SourceReference:
    """Fingerprint-bound pointer; marker key is its associated statistic ID.

    A marker's receiving subject is determined by that canonical statistic.
    Unobserved/absent markers have no physical reference and are not selectable
    through this contract; they belong in the subsequent omission audit.
    """
    workbook_sha256: str
    kind: SourceKind
    record_id: str
    locations: tuple[SourceLocation, ...]

    def __post_init__(self) -> None:
        _sha(self.workbook_sha256)
        _text(self.record_id)
        if not isinstance(self.kind, SourceKind):
            raise ValueError('Invalid source kind.')
        if (not isinstance(self.locations, tuple) or not self.locations
            or not all(isinstance(p, SourceLocation) and p.workbook_id == self.workbook_sha256 for p in self.locations)
            or len(set(self.locations)) != len(self.locations)):
            raise ValueError('Expected distinct same-workbook source locations.')

    @property
    def key(self) -> tuple[str, SourceKind, str]:
        return self.workbook_sha256, self.kind, self.record_id


@dataclass(frozen=True, slots=True)
class MatchCheck:
    """An asserted check result with references to evidence, not authorization."""
    dimension: MatchDimension
    status: ValidationState
    evidence_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.dimension, MatchDimension) or not isinstance(self.status, ValidationState):
            raise ValueError('Invalid match check.')
        _texts(self.evidence_ids)
        if self.status is ValidationState.PASS and not self.evidence_ids:
            raise ValueError('Passing check needs evidence references.')


def required_dimensions(destination: DestinationRecord) -> frozenset[MatchDimension]:
    dims = {MatchDimension.PROJECT, MatchDimension.PANEL, MatchDimension.QUESTION,
            MatchDimension.SUBJECT, MatchDimension.BANNER, MatchDimension.CONDITION,
            MatchDimension.BASE, MatchDimension.METRIC, MatchDimension.VALUE_STATE}
    if destination.response_kind is not ResponseKind.NONE:
        dims.add(MatchDimension.RESPONSE)
    if (destination.metric is not Metric.BASE and destination.section in
        (SectionKind.HEDONICS, SectionKind.JUST_RIGHT, SectionKind.OVERALL_LIKING, SectionKind.PURCHASE_INTENTION)):
        dims.add(MatchDimension.SCALE)
    dims.add(MatchDimension.COMPARISON if destination.value_kind is ValueKind.SIGNIFICANCE else MatchDimension.UNIT)
    return frozenset(dims)


@dataclass(frozen=True, slots=True)
class MappingRecord:
    destination: DestinationRecord
    status: MappingStatus
    sources: tuple[SourceReference, ...] = ()
    checks: tuple[MatchCheck, ...] = ()
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.destination, DestinationRecord) or not isinstance(self.status, MappingStatus):
            raise ValueError('Invalid mapping record.')
        if not isinstance(self.sources, tuple) or not all(isinstance(s, SourceReference) for s in self.sources):
            raise ValueError('Invalid source references.')
        if len({s.key for s in self.sources}) != len(self.sources):
            raise ValueError('Duplicate source reference.')
        if not isinstance(self.checks, tuple) or not all(isinstance(c, MatchCheck) for c in self.checks):
            raise ValueError('Invalid check evidence.')
        if len({c.dimension for c in self.checks}) != len(self.checks):
            raise ValueError('Duplicate check dimension.')
        _texts(self.diagnostics)
        if self.status is MappingStatus.AMBIGUOUS and len(self.sources) < 2:
            raise ValueError('Ambiguity requires multiple distinct candidates.')
        if self.status is not MappingStatus.MATCHED:
            if not self.diagnostics:
                raise ValueError('Unresolved mapping requires diagnostics.')
            return
        d = self.destination
        if d.metric is None or d.section is SectionKind.UNKNOWN:
            raise ValueError('Matched record requires known metric and section.')
        if len(self.sources) != 1 or self.diagnostics:
            raise ValueError('Direct match requires exactly one source and no unresolved diagnostics.')
        kind = SourceKind.SIGNIFICANCE if d.value_kind is ValueKind.SIGNIFICANCE else (SourceKind.BASE if d.metric is Metric.BASE else SourceKind.STATISTIC)
        if self.sources[0].kind is not kind:
            raise ValueError('Source kind conflicts with destination.')
        if d.value_kind is ValueKind.SIGNIFICANCE and (not d.associated_destination_id or d.metric not in (Metric.PERCENTAGE, Metric.MEAN)):
            raise ValueError('Marker requires a supported associated statistic.')
        if not required_dimensions(d).issubset({c.dimension for c in self.checks if c.status is ValidationState.PASS}) or any(c.status is not ValidationState.PASS for c in self.checks):
            raise ValueError('Match claims require passing evidence for every applicable dimension.')

    @property
    def write_authorized(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class MappingCatalog:
    """Complete physical destination coverage, bound to input fingerprints.

    The constructor validates the shape of claims only. It cannot establish
    source membership, truth of evidence checks or reporting approval.
    """
    destination_catalog: DestinationCatalog
    panel_sha256: tuple[str, ...]
    records: tuple[MappingRecord, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.destination_catalog, DestinationCatalog) or self.destination_catalog.status is ValidationState.FAILED:
            raise ValueError('Invalid destination catalog.')
        if not self.destination_catalog.records:
            raise ValueError('Destination catalog cannot be empty.')
        _texts(self.panel_sha256)
        if not self.panel_sha256:
            raise ValueError('At least one source workbook required.')
        for sha in self.panel_sha256:
            _sha(sha)
        if self.destination_catalog.workbook_sha256 in self.panel_sha256:
            raise ValueError('Source and destination fingerprints must be distinct.')
        if not isinstance(self.records, tuple) or not all(isinstance(r, MappingRecord) for r in self.records):
            raise ValueError('Invalid mapping catalog records.')
        expected = {d.destination_id:d for d in self.destination_catalog.records}
        if self.destination_catalog.workbook_id != self.destination_catalog.workbook_sha256:
            raise ValueError('Expected fingerprint-bound template identity.')
        actual = {r.destination.destination_id:r for r in self.records}
        if len(actual) != len(self.records) or set(actual) != set(expected):
            raise ValueError('Expected exactly one mapping outcome per physical destination.')
        for ident, r in actual.items():
            if r.destination != expected[ident]:
                raise ValueError('Destination evidence changed.')
            if any(s.workbook_sha256 not in self.panel_sha256 for s in r.sources):
                raise ValueError('Source workbook not in bound input set.')
            if r.status is MappingStatus.MATCHED and r.destination.value_kind is ValueKind.SIGNIFICANCE:
                parent = actual.get(r.destination.associated_destination_id or '')
                if parent is None or parent.status is not MappingStatus.MATCHED:
                    raise ValueError('Marker match requires matched numerical parent.')
                source, numeric = r.sources[0], parent.sources[0]
                if (numeric.kind is not SourceKind.STATISTIC or source.workbook_sha256 != numeric.workbook_sha256 or source.record_id != numeric.record_id):
                    raise ValueError('Marker source must correspond to numerical source.')

    @property
    def status(self) -> ValidationState:
        # These contracts do not independently validate any match claims.
        return ValidationState.REVIEW_REQUIRED

    @property
    def write_authorized(self) -> bool:
        return False
