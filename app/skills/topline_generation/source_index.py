"""Exact source membership and candidate indexing for trusted in-process results.

Fingerprint checks bind inputs; reconsolidation detects inconsistent derived
catalogs, not arbitrary forgery of all upstream evidence. No lookup establishes
statistical equivalence or write authorization.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping
import re
from .contracts import (MarkerState, Metric, RespondentBase, SignificanceRecord,
    SourceStatisticalRecord, StatisticalScope, ValidationState)
from .identity_extraction import question_identifier, validate_panel_set
from .input_validation import (DEFAULT_LIMITS, InputLimits, InputRole, WorkbookInput,
    verify_fingerprint)
from .mapping_contracts import SourceKind, SourceReference
from .panel_parser import PanelBatchResult, PanelParseResult
from .record_deduplication import consolidate_records

SourceKey = tuple[str, SourceKind, str]
CandidateKey = tuple[str, str, str, SourceKind, Metric]
ScopeKey = tuple[SourceKind, StatisticalScope, Metric]
CanonicalSource = RespondentBase | SourceStatisticalRecord | SignificanceRecord

class SourceIndexError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

@dataclass(frozen=True, slots=True)
class IndexedSource:
    key: SourceKey
    scope: StatisticalScope
    metric: Metric
    record: CanonicalSource

    @property
    def reference(self) -> SourceReference | None:
        if not self.record.provenance:
            return None
        if isinstance(self.record, SignificanceRecord) and self.record.state is MarkerState.ABSENT:
            return None
        return SourceReference(*self.key, self.record.provenance)

    @property
    def candidate_key(self) -> CandidateKey:
        s = self.scope
        return s.project_id, s.panel_id, s.question_id, self.key[1], self.metric

    @property
    def scope_key(self) -> ScopeKey:
        return self.key[1], self.scope, self.metric

@dataclass(frozen=True, slots=True)
class SourceIndex:
    entries: Mapping[SourceKey, IndexedSource]
    by_question: Mapping[CandidateKey, tuple[SourceKey, ...]]
    by_scope: Mapping[ScopeKey, tuple[SourceKey, ...]]
    panels: tuple[PanelParseResult, ...]

    @property
    def status(self) -> ValidationState:
        return ValidationState.REVIEW_REQUIRED

    @property
    def write_authorized(self) -> bool:
        return False

    def candidates(self, key: CandidateKey) -> tuple[IndexedSource, ...]:
        """Exact bucket lookup only; retain unresolved value states."""
        return tuple(self.entries[k] for k in self.by_question.get(key, ()))

    def scope_candidates(self, key: ScopeKey) -> tuple[IndexedSource, ...]:
        """Retain all categories, nets and distinct canonical records."""
        return tuple(self.entries[k] for k in self.by_scope.get(key, ()))

    def resolve(self, reference: SourceReference) -> IndexedSource:
        """Require exact canonical key and complete, ordered provenance."""
        if not isinstance(reference, SourceReference):
            raise SourceIndexError('INVALID_REFERENCE')
        entry = self.entries.get(reference.key)
        if entry is None:
            raise SourceIndexError('SOURCE_NOT_FOUND')
        if entry.reference is None:
            raise SourceIndexError('SOURCE_NOT_OBSERVED')
        if entry.reference != reference:
            raise SourceIndexError('SOURCE_EVIDENCE_MISMATCH')
        return entry


def build_source_index(items: tuple[WorkbookInput, ...], batch: PanelBatchResult,
                       limits: InputLimits = DEFAULT_LIMITS) -> SourceIndex:
    """Verify accepted batch at entry and exit; return no partial index.

    Items follow batch panel order. Sorted keys make bucket order independent
    of input permutation. Retain original catalogs and diagnostics.
    """
    if (not isinstance(batch, PanelBatchResult) or batch.extraction_status is not ValidationState.PASS
            or batch.issues or not items or len(items) != len(batch.panels)
            or len(items) > limits.max_inputs):
        raise SourceIndexError('BATCH_NOT_ACCEPTED')
    entries: dict[SourceKey, IndexedSource] = {}
    seen: set[str] = set()
    identities = []
    bindings = []
    for item, panel in zip(items, batch.panels):
        manifest, ident, catalog = panel.manifest, panel.identities, panel.catalog
        if (item.role is not InputRole.PANEL or manifest is None or manifest.role is not InputRole.PANEL
                or ident is None or ident.panel is None or catalog is None
                or panel.extraction_status is not ValidationState.PASS or not panel.fingerprint_verified
                or ident.status is not ValidationState.PASS or ident.issues
                or catalog.extraction_status is not ValidationState.PASS or catalog.issues):
            raise SourceIndexError('PANEL_NOT_ACCEPTED')
        wid = manifest.sha256
        if not re.fullmatch(r'[0-9a-f]{64}', wid) or manifest.file_id != wid or ident.workbook_id != wid or catalog.workbook_id != wid:
            raise SourceIndexError('WORKBOOK_ID_MISMATCH')
        if wid in seen:
            raise SourceIndexError('DUPLICATE_WORKBOOK')
        seen.add(wid)
        verify_fingerprint(item, manifest, limits)
        bindings.append((item, manifest))
        identities.append(ident)
        if consolidate_records(catalog.source_bases, catalog.source_statistics,
                               catalog.source_significance) != catalog:
            raise SourceIndexError('CANONICAL_EVIDENCE_MISMATCH')
        table_questions = {}
        for table in ident.tables:
            q = table.question_id
            if (q is None or question_identifier(table.boundary.variable_title) != q
                    or table.question_location.workbook_id != wid):
                raise SourceIndexError('INVALID_QUESTION_ID')
            key = str(table.boundary.table_number)
            if key in table_questions and table_questions[key] != q:
                raise SourceIndexError('QUESTION_TABLE_CONFLICT')
            table_questions[key] = q
        panel_identity = ident.panel
        sheet_names = manifest.sheet_names

        def add(kind: SourceKind, rid: str, scope: StatisticalScope, metric: Metric,
                record: CanonicalSource) -> None:
            if ((scope.project_id, scope.panel_id) != (panel_identity.project_id, panel_identity.panel_id)
                    or table_questions.get(scope.table_id) != scope.question_id):
                raise SourceIndexError('SOURCE_SCOPE_MISMATCH')
            if not rid or any(p.workbook_id != wid or p.worksheet not in sheet_names for p in record.provenance):
                raise SourceIndexError('FOREIGN_SOURCE_EVIDENCE')
            if len(set(record.provenance)) != len(record.provenance):
                raise SourceIndexError('DUPLICATE_SOURCE_EVIDENCE')
            key = (wid, kind, rid)
            if key in entries:
                raise SourceIndexError('DUPLICATE_SOURCE_ID')
            entries[key] = IndexedSource(key, scope, metric, record)

        for row in catalog.bases:
            b = row.canonical
            add(SourceKind.BASE, b.base_id, b.scope, Metric.BASE, b)
        for row in catalog.statistics:
            s = row.canonical
            if question_identifier(s.question_label) != s.identity.scope.question_id:
                raise SourceIndexError('STATISTIC_QUESTION_MISMATCH')
            if s.base is None:
                raise SourceIndexError('BASE_LINK_MISSING')
            base = entries.get((wid, SourceKind.BASE, s.base.base_id))
            if base is None or base.record != s.base:
                raise SourceIndexError('BASE_LINK_MISMATCH')
            add(SourceKind.STATISTIC, s.record_id, s.identity.scope, s.identity.metric, s)
        for row in catalog.significance:
            m = row.canonical
            parent = entries.get((wid, SourceKind.STATISTIC, m.statistical_record_id))
            if parent is None or parent.scope.subject_id != m.receiving_subject_id:
                raise SourceIndexError('SIGNIFICANCE_PARENT_MISMATCH')
            add(SourceKind.SIGNIFICANCE, m.statistical_record_id, parent.scope, parent.metric, m)
    if validate_panel_set(tuple(identities)):
        raise SourceIndexError('PANEL_SET_CONFLICT')
    if not entries:
        raise SourceIndexError('EMPTY_SOURCE_INDEX')
    ordered = dict(sorted(entries.items()))
    questions = defaultdict(list)
    scopes = defaultdict(list)
    for key, entry in ordered.items():
        questions[entry.candidate_key].append(key)
        scopes[entry.scope_key].append(key)
    for item, manifest in bindings:
        verify_fingerprint(item, manifest, limits)
    return SourceIndex(MappingProxyType(ordered),
        MappingProxyType({k: tuple(v) for k, v in questions.items()}),
        MappingProxyType({k: tuple(v) for k, v in scopes.items()}),
        tuple(sorted(batch.panels, key=lambda p: p.manifest.sha256 if p.manifest is not None else '')))
