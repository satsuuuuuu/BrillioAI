"""Consolidate physical numerical destinations, retaining unresolved semantics.
No matching, computation, approval or workbook writes are performed here.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from openpyxl.utils.cell import get_column_letter
from .contracts import Metric, ResponseKind, SubjectKind, Unit, ValidationState
from .destination_contracts import (CellState, DestinationCatalog, DestinationIssue,
    DestinationRecord, DestinationScope, Eligibility, ValueKind, SectionKind)
from .template_inspection import CellEvidence, _coordinate
from .template_metric_extraction import MetricRequest, TemplateMetricCatalog, extract_template_metrics
from .template_header_extraction import TemplateColumn


@dataclass(frozen=True, slots=True)
class NumericalDestination:
    section_id: str
    request: MetricRequest
    header: TemplateColumn
    physical: CellEvidence
    record: DestinationRecord


@dataclass(frozen=True, slots=True)
class UnassignedCell:
    section_id: str | None
    physical: CellEvidence
    reason: str


@dataclass(frozen=True, slots=True)
class DestinationIdentification:
    workbook_id: str
    status: ValidationState
    semantic_status: ValidationState
    preservation_status: ValidationState
    coverage_status: ValidationState
    destinations: tuple[NumericalDestination, ...]
    unassigned: tuple[UnassignedCell, ...]
    canonical: DestinationCatalog
    source: TemplateMetricCatalog

    @property
    def records(self):
        return self.canonical.records


def _id(prefix, *parts):
    return prefix + ':' + sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def _eligibility(physical):
    snap = physical.snapshot
    if (snap.state not in (CellState.BLANK, CellState.NUMBER)
            or snap.merged is True or snap.hidden is True or snap.sheet_protected is True):
        return Eligibility.PROTECTED
    # No project/scale/base/storage/protection completion here, even for blanks.
    return Eligibility.UNRESOLVED


def identify_destinations(catalog: TemplateMetricCatalog) -> DestinationIdentification:
    """Build physical records only from a structurally accepted metric catalog.

    Response IDs, when present, are local template-label IDs, not source category
    IDs. Product columns are not evidence of shared vs evaluated populations.
    Numerical units stay UNKNOWN until the storage definition is validated.
    """
    if not isinstance(catalog, TemplateMetricCatalog) or catalog.status is not ValidationState.PASS:
        raise ValueError('Accepted metric catalog required')
    if catalog != extract_template_metrics(catalog.source):
        raise ValueError('Metric catalog differs from inspected evidence')
    headers = catalog.source
    questions = headers.source
    sections = questions.source
    inspection = sections.inspection
    manifest = inspection.manifest
    if not inspection.fingerprint_verified or catalog.workbook_id != manifest.file_id:
        raise ValueError('Fingerprint-bound inspection required')
    sheets = {s.name: s for s in inspection.sheets}
    section_by_id = {s.section_id: s for s in sections.sections}
    question_by_id = {q.occurrence_id: q for q in questions.questions}
    header_by_key = {(c.section_id, c.column): c for c in headers.columns}
    destinations, unassigned = [], []
    issues = [DestinationIssue(i.code, 'Upstream metric review condition retained.', i.location)
              for i in catalog.issues]
    structural_issues = []
    occupied = set()
    semantic_keys = set()
    known_labels = set()
    bodies = defaultdict(list)
    for s in catalog.sections:
        section = section_by_id[s.section_id]
        if not s.requests:
            raise ValueError('Empty accepted metric section')
        bodies[section.worksheet].append((section, min(r.row for r in s.requests),
            {c.column for c in header_by_key.values() if c.section_id == s.section_id}))
        for r in s.requests:
            h = header_by_key[(r.section_id, r.column)]
            q = question_by_id.get(r.question_occurrence_id)
            if (r.section_id != s.section_id or not section.bounds.contains(r.row, r.column)
                    or (r.panel_id,r.product_code)!=(h.panel_id,h.product_code)
                    or (q is not None and (q.section_id,q.question_id)!=(s.section_id,r.question_id))
                    or (q is None and (r.question_id is not None or r.question_occurrence_id is not None))
                    or (r.metric is not Metric.BASE and q is None)):
                raise ValueError('Inconsistent metric identity or bounds')
            sheet = sheets[section.worksheet]
            physical = sheet.cell_at(f'{get_column_letter(r.column)}{r.row}')
            snap = physical.snapshot
            loc = snap.location
            if loc in occupied:
                raise ValueError('Duplicate physical destination')
            occupied.add(loc)
            # Base contexts intentionally have separate physical label identities.
            # Equal labels elsewhere are not proof of shared base equivalence.
            key = (s.section_id, r.question_occurrence_id, r.panel_id, r.product_code,
                   r.metric, r.requested_role, r.response_label,
                   (r.label_location, r.column) if r.metric is Metric.BASE else None)
            if key in semantic_keys:
                structural_issues.append(DestinationIssue('DUPLICATE_STATISTICAL_REQUEST', 'Repeated request within one section and scope.', loc))
            semantic_keys.add(key)
            evidence = tuple(dict.fromkeys(x for x in (
                section.table_location, section.heading.location if section.heading else None,
                q.location if q else None, r.label_location, r.metric_location,
                r.unit_header_location, *(e.location for e in h.evidence)) if x is not None))
            known_labels.update(evidence)
            if not physical.explicit:
                structural_issues.append(DestinationIssue('IMPLICIT_DESTINATION', 'Requested position is not explicitly serialized.', loc))
            if snap.number_format != r.number_format:
                structural_issues.append(DestinationIssue('DESTINATION_FORMAT_CONFLICT', 'Metric and physical format evidence differ.', loc))
            eligibility = _eligibility(physical)
            if eligibility is Eligibility.PROTECTED:
                issues.append(DestinationIssue('PROTECTED_NUMERICAL_DESTINATION', 'Cell content or protection prevents population.', loc))
            # Preference describes a shared comparison population; do not invent
            # a canonical product-evaluation or shared-group identity for it.
            subject = None if s.section_kind is SectionKind.PREFERENCE else SubjectKind.PRODUCT
            scope = DestinationScope(panel_id=r.panel_id, question_id=r.question_id,
                subject_kind=subject, subject_id=r.product_code if subject else None,
                banner_path=tuple(e.raw for e in h.evidence if e.role == 'BANNER'))
            kind = r.response_kind or ResponseKind.NONE
            response_id = (_id('template-label', s.section_id, r.question_occurrence_id,
                               r.requested_role, r.response_label)
                           if kind is not ResponseKind.NONE else None)
            record = DestinationRecord(_id('destination', manifest.sha256, loc.worksheet, loc.coordinate),
                manifest.sha256, s.section_kind, scope, snap, ValueKind.NUMERIC,
                metric=r.metric, unit=Unit.UNKNOWN, response_kind=kind, response_id=response_id,
                metric_label=r.raw_metric_label or r.raw_label,
                question_label=q.raw_label if q else None, response_label=r.response_label,
                evidence=evidence, eligibility=eligibility, validation=ValidationState.REVIEW_REQUIRED)
            destinations.append(NumericalDestination(s.section_id,r,h,physical,record))
    # Full sparse nonblank audit: numeric/formula/error/bool/other anywhere, and
    # unassigned text in recognized statistical body columns. No inference of markers.
    for sheet in inspection.sheets:
        for physical in sheet.cells.values():
            snap = physical.snapshot
            if snap.location in occupied or snap.state is CellState.BLANK:
                continue
            row,col = _coordinate(snap.location.coordinate)
            body = next((s for s,start,cols in bodies[sheet.name]
                         if row>=start and col in cols and s.bounds.contains(row,col)), None)
            if snap.state is CellState.TEXT:
                if body is None or snap.location in known_labels:
                    continue
                reason = 'UNASSIGNED_STATISTICAL_TEXT'
            else:
                reason = 'UNASSIGNED_NON_TEXT_VALUE'
            unassigned.append(UnassignedCell(body.section_id if body else None, physical, reason))
            issues.append(DestinationIssue(reason, 'Occupied cell has no accepted numerical destination; retain for review.', snap.location))
    issues.extend(structural_issues)
    status = ValidationState.REVIEW_REQUIRED if structural_issues or not destinations else ValidationState.PASS
    coverage = ValidationState.REVIEW_REQUIRED if unassigned or structural_issues or not destinations else ValidationState.PASS
    canonical = DestinationCatalog(manifest.file_id, manifest.sha256,
        tuple(d.record for d in destinations),tuple(issues),ValidationState.REVIEW_REQUIRED)
    return DestinationIdentification(manifest.file_id,status,catalog.semantic_status,
        catalog.preservation_status,coverage,tuple(destinations),tuple(unassigned),canonical,catalog)
