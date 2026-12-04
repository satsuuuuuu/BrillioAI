"""Read-only protection policy; never grants write permission or evaluates formulas."""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
import re
from .contracts import SourceLocation, ValidationState
from .destination_contracts import CellState, Eligibility
from .destination_identification import DestinationIdentification, identify_destinations
from .template_inspection import CellEvidence, CellRange, _coordinate, _range


class ProcessingMode(StrEnum):
    VALIDATE_ONLY = 'VALIDATE_ONLY'
    FILL_BLANKS = 'FILL_BLANKS'
    REFRESH_VALUES = 'REFRESH_VALUES'


class ProtectionPolicy(StrEnum):
    INSPECT_ONLY = 'INSPECT_ONLY'
    CONDITIONAL_FILL = 'CONDITIONAL_FILL'
    PRESERVE = 'PRESERVE'
    REPLACEMENT_APPROVAL_REQUIRED = 'REPLACEMENT_APPROVAL_REQUIRED'
    BLOCKED = 'BLOCKED'


@dataclass(frozen=True, slots=True)
class ProtectionIssue:
    code: str
    worksheet: str | None
    location: SourceLocation | None = None


@dataclass(frozen=True, slots=True)
class FormulaEvidence:
    physical: CellEvidence
    kind: str
    declared_range: CellRange | None
    shared_id: str | None


@dataclass(frozen=True, slots=True)
class DestinationProtection:
    destination_id: str
    physical: CellEvidence
    reasons: tuple[str, ...]
    formula_anchors: tuple[SourceLocation, ...]
    fill_policy: ProtectionPolicy
    refresh_policy: ProtectionPolicy

    def policy(self, mode: ProcessingMode = ProcessingMode.VALIDATE_ONLY):
        if not isinstance(mode, ProcessingMode):
            raise ValueError('Explicit processing mode required')
        return {ProcessingMode.VALIDATE_ONLY: ProtectionPolicy.INSPECT_ONLY,
                ProcessingMode.FILL_BLANKS: self.fill_policy,
                ProcessingMode.REFRESH_VALUES: self.refresh_policy}[mode]

    @property
    def write_authorized(self):
        return False


@dataclass(frozen=True, slots=True)
class ProtectionCatalog:
    workbook_id: str
    status: ValidationState
    semantic_status: ValidationState
    preservation_status: ValidationState
    coverage_status: ValidationState
    assessments: tuple[DestinationProtection, ...]
    formulas: tuple[FormulaEvidence, ...]
    issues: tuple[ProtectionIssue, ...]
    source: DestinationIdentification


# Only a narrow, scalar constant grammar is accepted without spill review.
# No evaluation or dependency inference is attempted.
_SCALAR = re.compile(r'[0-9+*/().\- \t]+')
_MAX_COMPARISONS = 2_000_000


def _overlap(a,b):
    return (a.min_row <= b.max_row and b.min_row <= a.max_row
            and a.min_col <= b.max_col and b.min_col <= a.max_col)


def _inventory(sheet):
    formulas, issues, ranges = [], [], []
    groups = defaultdict(list)
    def issue(code, loc=None):
        issues.append(ProtectionIssue(code,sheet.name,loc))
    for p in sheet.cells.values():
        s=p.snapshot
        if s.state is not CellState.FORMULA:
            continue
        attrs=dict(p.formula_attributes); kind=attrs.get('t','normal'); ref=attrs.get('ref'); si=attrs.get('si')
        bounds=None
        if ref is not None:
            try:
                bounds=_range(ref,sheet.limits)
                if not bounds.contains(*_coordinate(s.location.coordinate)):
                    raise ValueError('Anchor outside range')
            except ValueError:
                issue('INVALID_FORMULA_RANGE',s.location); bounds=None
        f=FormulaEvidence(p,kind,bounds,si); formulas.append(f)
        if kind=='shared':
            if si is None or not re.fullmatch(r'[0-9]{1,10}',si):
                issue('INVALID_SHARED_FORMULA_ID',s.location)
            else:
                groups[int(si)].append(f)
        elif kind in ('array','dataTable'):
            if bounds is None or (bounds.min_row,bounds.min_col)!=_coordinate(s.location.coordinate):
                issue('FORMULA_RANGE_ANCHOR_UNRESOLVED',s.location)
            elif kind=='array' and s.raw=='=':
                issue('EMPTY_ARRAY_FORMULA',s.location)
            if bounds is not None: ranges.append(f)
        elif kind=='normal':
            if ref is not None or si is not None or not _SCALAR.fullmatch(s.raw[1:]) or not re.search(r'[0-9]',s.raw):
                issue('ORDINARY_FORMULA_EXTENT_REVIEW',s.location)
            if bounds is not None: ranges.append(f)
        else:
            issue('UNSUPPORTED_FORMULA_TYPE',s.location)
            if bounds is not None: ranges.append(f)
    for group in groups.values():
        masters=[f for f in group if f.declared_range is not None and f.physical.snapshot.raw!='=']
        if len(masters)!=1:
            issue('SHARED_FORMULA_MASTER_UNRESOLVED',group[0].physical.snapshot.location)
            continue
        master=masters[0]; b=master.declared_range; ranges.append(master)
        if (b.min_row,b.min_col)!=_coordinate(master.physical.snapshot.location.coordinate):
            issue('FORMULA_RANGE_ANCHOR_UNRESOLVED',master.physical.snapshot.location)
        for f in group:
            loc=f.physical.snapshot.location
            if not b.contains(*_coordinate(loc.coordinate)) or (f is not master and (f.declared_range is not None or f.physical.snapshot.raw!='=')):
                issue('SHARED_FORMULA_MEMBER_CONFLICT',loc)
        # Shared ranges may have holes: protect the entire declared range.
    # Check range overlaps and formula anchors belonging to another range.
    if len(ranges)*len(formulas)>_MAX_COMPARISONS:
        issue('FORMULA_COMPLEXITY_REVIEW')
    else:
        for i,a in enumerate(ranges):
            if any(_overlap(a.declared_range,b.declared_range) for b in ranges[i+1:]):
                issue('OVERLAPPING_FORMULA_RANGES',a.physical.snapshot.location)
            for f in formulas:
                if f is a: continue
                loc=f.physical.snapshot.location
                if a.declared_range.contains(*_coordinate(loc.coordinate)) and not (a.kind=='shared' and f.kind=='shared' and f.shared_id is not None and a.shared_id is not None and f.shared_id.lstrip('0')==a.shared_id.lstrip('0')):
                    issue('FORMULA_ANCHOR_RANGE_CONFLICT',loc)
    return tuple(formulas),tuple(ranges),tuple(issues)


def assess_destination_protection(result: DestinationIdentification) -> ProtectionCatalog:
    if not isinstance(result,DestinationIdentification) or result.status is not ValidationState.PASS:
        raise ValueError('Accepted destination identification required')
    if result != identify_destinations(result.source):
        raise ValueError('Destination catalog differs from inspected evidence')
    inspection=result.source.source.source.source.inspection
    if not inspection.fingerprint_verified or inspection.manifest.file_id!=result.workbook_id:
        raise ValueError('Fingerprint-bound inspection required')
    formulas, issues, assessments=[],[],[]
    by_sheet={}; blocked=set(); counts=defaultdict(int)
    for d in result.destinations: counts[d.physical.snapshot.location.worksheet]+=1
    metadata=any('metadata' in name.lower() or 'richdata/' in name.lower() for name,_ in inspection.package_parts)
    if metadata: issues.append(ProtectionIssue('WORKBOOK_FORMULA_METADATA_REVIEW',None))
    for sheet in inspection.sheets:
        fs,rs,diags=_inventory(sheet); formulas.extend(fs); issues.extend(diags); by_sheet[sheet.name]=rs
        if diags: blocked.add(sheet.name)
        if len(rs)*counts[sheet.name]>_MAX_COMPARISONS:
            issues.append(ProtectionIssue('DESTINATION_RANGE_COMPLEXITY_REVIEW',sheet.name)); blocked.add(sheet.name)
    for d in result.destinations:
        p=d.physical; s=p.snapshot; loc=s.location; reasons=[]; anchors=[]
        if d.record.eligibility in (Eligibility.PROTECTED,Eligibility.EXCLUDED): reasons.append('UPSTREAM_RESTRICTION')
        if not p.explicit: reasons.append('IMPLICIT_CELL')
        if s.state is CellState.FORMULA: reasons.append('FORMULA_CELL'); anchors.append(loc)
        elif s.state not in (CellState.BLANK,CellState.NUMBER): reasons.append('UNSUPPORTED_NUMERICAL_CONTENT')
        if s.merged is not False: reasons.append('MERGED_OR_UNKNOWN')
        if s.hidden is not False: reasons.append('HIDDEN_OR_UNKNOWN')
        if s.sheet_protected is not False: reasons.append('SHEET_PROTECTED_OR_UNKNOWN')
        if s.locked is None or s.style_id is None or s.number_format is None: reasons.append('CELL_PROTECTION_EVIDENCE_UNRESOLVED')
        if metadata: reasons.append('WORKBOOK_FORMULA_METADATA_REVIEW')
        if loc.worksheet in blocked: reasons.append('SHEET_FORMULA_EXTENT_REVIEW')
        rs=by_sheet[loc.worksheet]
        if len(rs)*counts[loc.worksheet]<=_MAX_COMPARISONS:
            for f in rs:
                if f.declared_range.contains(*_coordinate(loc.coordinate)):
                    anchors.append(f.physical.snapshot.location)
            if anchors and any(a!=loc for a in anchors): reasons.append('FORMULA_CONTROLLED_RANGE')
        if reasons:
            fill=refresh=ProtectionPolicy.BLOCKED
        elif s.state is CellState.BLANK:
            fill=refresh=ProtectionPolicy.CONDITIONAL_FILL
        else:
            fill=ProtectionPolicy.PRESERVE; refresh=ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED
        assessments.append(DestinationProtection(d.record.destination_id,p,tuple(reasons),tuple(dict.fromkeys(anchors)),fill,refresh))
    status=ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS
    return ProtectionCatalog(result.workbook_id,status,result.semantic_status,result.preservation_status,result.coverage_status,tuple(assessments),tuple(formulas),tuple(issues),result)
