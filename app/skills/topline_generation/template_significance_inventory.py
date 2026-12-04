"""Read-only marker-slot and formatting evidence, not significance interpretation."""
from __future__ import annotations
from dataclasses import dataclass, replace
from enum import StrEnum
from collections import defaultdict
import re
from openpyxl.utils.cell import get_column_letter
from .contracts import Metric, SourceLocation, ValidationState
from .destination_contracts import (CellState, DestinationCatalog, DestinationIssue,
    DestinationRecord, Eligibility, ValueKind)
from .destination_identification import _id, UnassignedCell
from .destination_protection import (ProtectionCatalog, assess_destination_protection,
    ProtectionPolicy, _inventory, _MAX_COMPARISONS)
from .template_inspection import CellEvidence, StyleEvidence, _coordinate, TemplateInspection
from .template_header_extraction import HeaderEvidence


class SlotState(StrEnum):
    EXPLICIT_BLANK = 'EXPLICIT_BLANK'
    PRESENT = 'PRESENT'
    ABSENT = 'ABSENT'
    AMBIGUOUS = 'AMBIGUOUS'


@dataclass(frozen=True, slots=True)
class MarkerSlot:
    numerical_destination_id: str
    state: SlotState
    physical: CellEvidence | None
    comparison_header: HeaderEvidence | None
    legend_location: SourceLocation | None
    raw_legend: str | None
    record: DestinationRecord | None
    protection_reasons: tuple[str, ...] = ()

    @property
    def write_authorized(self):
        return False


@dataclass(frozen=True, slots=True)
class DestinationFormatting:
    destination_id: str
    physical: CellEvidence
    style: StyleEvidence | None


@dataclass(frozen=True, slots=True)
class SignificanceInventory:
    workbook_id: str
    status: ValidationState
    semantic_status: ValidationState
    coverage_status: ValidationState
    preservation_status: ValidationState
    slots: tuple[MarkerSlot, ...]
    formatting: tuple[DestinationFormatting, ...]
    resolved_unassigned: tuple[UnassignedCell, ...]
    remaining_unassigned: tuple[UnassignedCell, ...]
    canonical: DestinationCatalog
    source: ProtectionCatalog
    inspection: TemplateInspection

    @property
    def marker_records(self):
        return tuple(s.record for s in self.slots if s.record is not None)


# Recognize syntax only, not statistical meaning or referenced subjects.
_MARKER = re.compile(r'(?:[A-Za-z]+(?:[ ,]+[A-Za-z]+)*|\+{1,2})')

def _marker_syntax(raw, alphabet):
    text = raw.strip()
    if not _MARKER.fullmatch(text): return False
    if text in ('+', '++'): return True
    tokens = [c.casefold() for c in text if c.isalpha()]
    return bool(tokens) and len(tokens) == len(set(tokens)) and set(tokens).issubset(alphabet)


def inventory_template_significance(protection: ProtectionCatalog) -> SignificanceInventory:
    if not isinstance(protection, ProtectionCatalog) or protection.source.status is not ValidationState.PASS:
        raise ValueError('Structurally accepted destination protection evidence required')
    if protection != assess_destination_protection(protection.source):
        raise ValueError('Protection catalog differs from inspected evidence')
    dcat = protection.source
    sections = dcat.source.source.source.source
    inspection = sections.inspection
    if not inspection.fingerprint_verified or inspection.manifest.file_id != protection.workbook_id:
        raise ValueError('Fingerprint-bound inspection required')
    sheets = {s.name:s for s in inspection.sheets}
    sects = {s.section_id:s for s in sections.sections}
    numerical = {d.record.cell.location for d in dcat.destinations}
    protections = {a.destination_id:a for a in protection.assessments}
    eligible = [d for d in dcat.destinations if d.record.metric in (Metric.PERCENTAGE, Metric.MEAN)]
    # A candidate row must be inside the section, immediately follow the
    # numerical row, have an empty label, and not be another numerical row.
    # Explicit styled cells and a recognized legend constitute slot evidence;
    # arbitrary blank worksheet cells do not. Missing slots remain explicit.
    slots, formatting, extra = [], [], []
    alphabets = defaultdict(set)
    for d in eligible:
        h = d.header.comparison_header
        if h:
            m = re.fullmatch(r"\(([A-Za-z])\)", h.raw.strip())
            if m: alphabets[(d.section_id,d.header.panel_id)].add(m[1].casefold())
    assigned = set(); absent_sections = set(); marker_sections = set()
    ambiguous = False; format_review = False
    metadata = any('metadata' in n.lower() or 'richdata/' in n.lower() for n,_ in inspection.package_parts)
    ranges = {}; bad_sheets = set(); counts = defaultdict(int)
    for d in eligible: counts[d.record.cell.location.worksheet] += 1
    for sheet in inspection.sheets:
        _, rs, issues = _inventory(sheet)
        ranges[sheet.name] = rs
        if issues or len(rs)*counts[sheet.name] > _MAX_COMPARISONS: bad_sheets.add(sheet.name)
    def add_format(record, physical):
        nonlocal format_review
        sid = physical.snapshot.style_id
        style = inspection.styles[sid] if sid is not None and 0 <= sid < len(inspection.styles) else None
        if style is None:
            format_review = True
            extra.append(DestinationIssue('DESTINATION_STYLE_UNRESOLVED','Original style identity unresolved.',physical.snapshot.location))
        formatting.append(DestinationFormatting(record.destination_id, physical, style))
    for d in dcat.destinations: add_format(d.record,d.physical)
    for d in eligible:
        n = d.record; section = sects[d.section_id]; sheet = sheets[section.worksheet]
        row, col = d.request.row+1, d.request.column
        _, label_col = _coordinate(section.table_location.coordinate)
        legend = next((e for e in section.evidence if e.role == 'FOOTER'),None)
        comparison = d.header.comparison_header
        legend_loc = legend.location if legend else None
        legend_raw = legend.raw if legend else None
        p = None; record = None; reasons = []
        state = SlotState.ABSENT
        if section.bounds.contains(row,col) and row < section.bounds.max_row:
            p = sheet.cell_at(f'{get_column_letter(col)}{row}')
            label = sheet.cell_at(f'{get_column_letter(label_col)}{row}').snapshot
            snap = p.snapshot
            if snap.location in numerical or label.state is not CellState.BLANK:
                p = None
            elif not p.explicit:
                p = None
            elif (legend is None or comparison is None or snap.style_id in (None,0)
                  or snap.state not in (CellState.BLANK,CellState.TEXT)
                  or (snap.state is CellState.TEXT and not _marker_syntax(snap.raw, alphabets[(d.section_id,d.header.panel_id)]))):
                state = SlotState.AMBIGUOUS
            else:
                state = SlotState.EXPLICIT_BLANK if snap.state is CellState.BLANK else SlotState.PRESENT
                if snap.location in assigned: raise ValueError('Marker position collision')
                assigned.add(snap.location); marker_sections.add(d.section_id)
                if snap.merged is not False: reasons.append('MERGED_OR_UNKNOWN')
                if snap.hidden is not False: reasons.append('HIDDEN_OR_UNKNOWN')
                if snap.sheet_protected is not False: reasons.append('SHEET_PROTECTED_OR_UNKNOWN')
                if snap.locked is None or snap.number_format is None: reasons.append('CELL_PROTECTION_EVIDENCE_UNRESOLVED')
                if protections[n.destination_id].refresh_policy is ProtectionPolicy.BLOCKED: reasons.append('ASSOCIATED_NUMERICAL_RESTRICTION')
                if metadata or sheet.name in bad_sheets: reasons.append('FORMULA_EXTENT_REVIEW')
                elif any(f.declared_range.contains(row,col) for f in ranges[sheet.name]): reasons.append('FORMULA_CONTROLLED_RANGE')
                evidence = tuple(dict.fromkeys((*n.evidence,n.cell.location,comparison.location,legend.location)))
                record = replace(n,destination_id=_id('destination',n.workbook_sha256,snap.location.worksheet,snap.location.coordinate),
                    cell=snap,value_kind=ValueKind.SIGNIFICANCE,evidence=evidence,
                    eligibility=Eligibility.PROTECTED if reasons else Eligibility.UNRESOLVED,
                    associated_destination_id=n.destination_id,comparison_group_id=None,comparison_label=comparison.raw)
                add_format(record,p)
        if state is SlotState.ABSENT: absent_sections.add(d.section_id)
        if state is SlotState.AMBIGUOUS:
            ambiguous = True
            extra.append(DestinationIssue('MARKER_SLOT_AMBIGUOUS','Marker position or content requires review.',p.snapshot.location))
        if reasons:
            extra.append(DestinationIssue('MARKER_PROTECTION_REVIEW','Marker position is restricted.',p.snapshot.location))
        slots.append(MarkerSlot(n.destination_id,state,p,comparison,legend_loc,legend_raw,record,tuple(reasons)))
    for sid in sorted(marker_sections):
        extra.append(DestinationIssue('MARKER_COMPARISON_DEFINITION_REQUIRED','Source comparison group and significance semantics require approval.',sects[sid].table_location))
    for sid in sorted(absent_sections):
        extra.append(DestinationIssue('MARKER_DESTINATION_ABSENCE_REVIEW','Absent marker positions require source reconciliation; no insertion.',sects[sid].table_location))
    resolved = tuple(u for u in dcat.unassigned if u.reason=='UNASSIGNED_STATISTICAL_TEXT' and u.physical.snapshot.location in assigned)
    resolved_locations = {u.physical.snapshot.location for u in resolved}
    remaining = tuple(u for u in dcat.unassigned if u.physical.snapshot.location not in resolved_locations)
    # Retain upstream catalog intact; only resolve specific covered text diagnostics
    # in the derived catalog. Do not remove any semantic or preservation condition.
    upstream = tuple(i for i in dcat.canonical.issues if not(i.code=='UNASSIGNED_STATISTICAL_TEXT' and i.location in resolved_locations))
    extra.extend(DestinationIssue(i.code,'Upstream protection review retained.',i.location) for i in protection.issues)
    records = (*dcat.records,*(s.record for s in slots if s.record is not None))
    canonical = DestinationCatalog(dcat.workbook_id,inspection.manifest.sha256,records,(*upstream,*extra),ValidationState.REVIEW_REQUIRED)
    status = ValidationState.REVIEW_REQUIRED if ambiguous or format_review or any(s.protection_reasons for s in slots) or protection.status is not ValidationState.PASS else ValidationState.PASS
    coverage = ValidationState.REVIEW_REQUIRED if remaining or absent_sections or ambiguous else ValidationState.PASS
    return SignificanceInventory(dcat.workbook_id,status,ValidationState.REVIEW_REQUIRED,coverage,
        protection.preservation_status,tuple(slots),tuple(formatting),resolved,remaining,canonical,protection,inspection)
