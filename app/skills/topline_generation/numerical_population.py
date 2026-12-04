"""TG-06.5 private in-memory numerical staging primitive.

Development/synthetic tests only. Trusted in-process plan and mapping objects
are required; no file output, grant reservation, signing or production permit.
Do not expose this primitive as an API. Final authorization and output gates
must be implemented before production use.
"""
from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import range_boundaries
from .contracts import ValidationState
from .destination_contracts import CellState, ValueKind
from .destination_protection import ProcessingMode, ProtectionPolicy
from .equivalence_resolution import _Evidence, _digest
from .execution_authorization import AuthorizationState
from .input_validation import DEFAULT_LIMITS, _archive_check
from .mapping_contracts import MappingStatus
from .mapping_engine import MappingExecution
from .numerical_resolution import FormatKind, classify_format, _precision_flags, _valid
from .population_plan import PopulationPlan, PlanAction

NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG='http://schemas.openxmlformats.org/package/2006/relationships'
Q=lambda tag: '{'+NS+'}'+tag

@dataclass(frozen=True, slots=True)
class NumericalStageRecord:
    destination_id: str
    worksheet: str
    coordinate: str
    before: str | None
    stored: str
    value: Decimal

@dataclass(frozen=True, slots=True)
class NumericalStage:
    source_sha256: str
    staged_sha256: str
    plan_digest: str
    records: tuple[NumericalStageRecord,...]
    unchanged_parts: int
    staged_bytes: bytes

    @property
    def write_authorized(self): return False


def _number_token(value: Decimal) -> str:
    if (type(value) is not Decimal or not value.is_finite() or _precision_flags(value)
            or (value.is_zero() and value.is_signed())):
        raise ValueError('NUMERIC_PRECISION_UNSUPPORTED')
    # Check the common IEEE-754 reader representation, not exact binary
    # equivalence or Microsoft Excel application behavior.
    if Decimal(str(float(value))) != value:
        raise ValueError('NUMERIC_READER_PRECISION_CONFLICT')
    token='0' if value.is_zero() else str(value)
    if len(token)>1024: raise ValueError('NUMERIC_TOKEN_LIMIT')
    return token


def _parts(data: bytes):
    if type(data) is not bytes or not data or len(data)>DEFAULT_LIMITS.max_file_bytes:
        raise ValueError('NUMERIC_SNAPSHOT_REQUIRED')
    _archive_check(data,DEFAULT_LIMITS)
    with ZipFile(BytesIO(data)) as z:
        return {i.filename:z.read(i) for i in z.infolist()}


def _sheet_paths(parts):
    book=ET.fromstring(parts['xl/workbook.xml']); rels=ET.fromstring(parts['xl/_rels/workbook.xml.rels'])
    targets={}
    for rel in rels:
        rid=rel.get('Id'); target=rel.get('Target'); kind=rel.get('Type')
        if not rid or rid in targets or not target: raise ValueError('NUMERIC_RELATIONSHIP_CONFLICT')
        targets[rid]=(target,kind,rel.get('TargetMode'))
    sheets=book.find(Q('sheets'))
    if sheets is None: raise ValueError('NUMERIC_SHEETS_REQUIRED')
    paths={}
    for s in sheets:
        name=s.get('name'); rid=s.get('{'+REL+'}id')
        if not name or name in paths or rid not in targets: raise ValueError('NUMERIC_SHEET_CONFLICT')
        target,kind,mode=targets[rid]
        path=posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/'+target)
        if mode not in (None,'Internal') or kind!=REL+'/worksheet' or not re.fullmatch(r'xl/worksheets/sheet[1-9][0-9]*\.xml',path) or path not in parts or path in paths.values():
            raise ValueError('NUMERIC_SHEET_PART_UNSUPPORTED')
        paths[name]=path
    return paths


def _cell(xml,coord):
    root=ET.fromstring(xml); sd=root.find(Q('sheetData'))
    if root.tag!=Q('worksheet') or sd is None: raise ValueError('NUMERIC_SHEET_XML_CONFLICT')
    cells=[c for row in sd.findall(Q('row')) for c in row.findall(Q('c')) if c.get('r')==coord]
    if len(cells)!=1: raise ValueError('NUMERIC_PHYSICAL_CELL_REQUIRED')
    return cells[0]


def _replace_cell(xml,coord,style,old,token):
    # Strict subset: existing unprefixed numeric cell, no formula, metadata,
    # inline string, extension or multiple value children. Never create cells.
    if not isinstance(token,str) or not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?(?:E[+-]?[0-9]+)?',token) or len(token)>1024:
        raise ValueError('NUMERIC_TOKEN_UNSUPPORTED')
    c=_cell(xml,coord)
    if (set(c.attrib)-{'r','s','t'} or c.get('t','n')!='n' or c.get('s','0')!=str(style)
            or any(ch.tag!=Q('v') or ch.attrib or len(ch) for ch in c) or len(c)>1):
        raise ValueError('NUMERIC_CELL_XML_PROTECTED')
    existing=c[0].text if len(c) else None
    if existing!=old: raise ValueError('NUMERIC_ORIGINAL_TOKEN_CONFLICT')
    # Match only the exact coordinate attribute. Validate parsed structure
    # before and after replacement; leave all other XML bytes untouched.
    pat=rb'<c\b(?=[^>]*\br="'+re.escape(coord.encode('ascii'))+rb'")(?P<attrs>[^<>]*?)(?:/>|>(?P<body>[^<]*(?:<v(?:/>|>[^<]*</v>))?[^<]*)</c>)'
    matches=list(re.finditer(pat,xml))
    if len(matches)!=1: raise ValueError('NUMERIC_CELL_SYNTAX_UNSUPPORTED')
    m=matches[0]; replacement=b'<c'+m['attrs']+b'><v>'+token.encode('ascii')+b'</v></c>'
    new=xml[:m.start()]+replacement+xml[m.end():]
    changed=_cell(new,coord)
    if changed.attrib!=c.attrib or len(changed)!=1 or changed[0].tag!=Q('v') or changed[0].text!=token:
        raise ValueError('NUMERIC_CELL_XML_VERIFICATION_FAILED')
    return new


def _audit_changes(before,after,paths,records):
    if set(before)!=set(after): raise ValueError('NUMERIC_PACKAGE_PART_CONFLICT')
    changes={}
    for r in records: changes.setdefault(paths[r.worksheet],{})[r.coordinate]=r
    for name,original in before.items():
        if name not in changes:
            if original!=after[name]: raise ValueError('NUMERIC_UNINTENDED_PART_CHANGE')
            continue
        a=ET.fromstring(original);b=ET.fromstring(after[name])
        for coord,r in changes[name].items():
            # Independent parsed-tree comparison: restore only the intended
            # target value children, then compare the entire worksheet tree.
            ac=a.findall('.//'+Q('c')+'[@r="'+coord+'"]')
            bc=b.findall('.//'+Q('c')+'[@r="'+coord+'"]')
            if len(ac)!=1 or len(bc)!=1: raise ValueError('NUMERIC_AUDIT_CELL_CONFLICT')
            x,y=ac[0],bc[0]
            if (x.attrib!=y.attrib or x.text!=y.text or len(y)!=1 or y[0].tag!=Q('v')
                    or y[0].text!=r.stored or y[0].attrib or len(y[0])):
                raise ValueError('NUMERIC_AUDIT_TARGET_CONFLICT')
            for child in list(y): y.remove(child)
            for child in x: y.append(deepcopy(child))
        if ET.tostring(a)!=ET.tostring(b): raise ValueError('NUMERIC_UNINTENDED_SHEET_CHANGE')


def _verify_cell(wb,entry,expected,*,after=False):
    c=entry.destination.cell; sheet=c.location.worksheet; coord=c.location.coordinate
    if sheet not in wb.sheetnames: raise ValueError('NUMERIC_SHEET_CONFLICT')
    ws=wb[sheet]; cell=ws[coord]
    hidden_col=any(dim.hidden and dim.min is not None and dim.max is not None and dim.min<=cell.column<=dim.max for dim in ws.column_dimensions.values())
    if (isinstance(cell,MergedCell) or coord in ws.merged_cells or ws.protection.sheet or ws.sheet_state!='visible'
            or ws.row_dimensions[cell.row].hidden or hidden_col or cell.data_type!='n'
            or cell.style_id!=c.style_id or cell.number_format!=c.number_format or cell.protection.locked!=c.locked):
        raise ValueError('NUMERIC_CELL_PROTECTED_OR_CHANGED')
    if expected is None:
        if cell.value is not None: raise ValueError('NUMERIC_ORIGINAL_VALUE_CONFLICT')
    elif type(cell.value) not in (int,float) or Decimal(str(cell.value))!=expected:
        raise ValueError('NUMERIC_ROUNDTRIP_CONFLICT' if after else 'NUMERIC_ORIGINAL_VALUE_CONFLICT')


def _validated_preview(source: bytes, execution: MappingExecution, plan: PopulationPlan, expected_plan_digest: str, *, allow_markers=False):
    """Shared trusted-preview checks; never a production authorization gate."""
    if (not isinstance(plan,PopulationPlan) or plan.authorization_state is not AuthorizationState.VERIFIED_SCOPE
            or plan.grant is None or plan.mode not in (ProcessingMode.FILL_BLANKS,ProcessingMode.REFRESH_VALUES)):
        raise ValueError('NUMERIC_VERIFIED_PREVIEW_REQUIRED')
    if plan.digest!=expected_plan_digest: raise ValueError('NUMERIC_PLAN_DIGEST_CONFLICT')
    if type(source) is not bytes or sha256(source).hexdigest()!=plan.template_sha256:
        raise ValueError('NUMERIC_TEMPLATE_FINGERPRINT_CONFLICT')
    ev=_Evidence(execution);r=ev.r;assert r is not None
    scope=plan.grant.scope
    if (execution.execution_status is not ValidationState.PASS or execution.decision_digest!=plan.mapping_digest
            or scope.template_sha256!=plan.template_sha256 or scope.mapping_digest!=plan.mapping_digest
            or scope.panel_sha256!=plan.panel_sha256 or scope.mode is not plan.mode
            or r.catalog.destination_catalog.workbook_sha256!=plan.template_sha256
            or tuple(sorted(r.catalog.panel_sha256))!=plan.panel_sha256
            or plan.response_omissions!=r.response_omissions or plan.absent_slots!=r.absent_slots or plan.ambiguous_slots!=r.ambiguous_slots):
        raise ValueError('NUMERIC_PLAN_EVIDENCE_CONFLICT')
    entries={e.destination_id:e for e in plan.entries};ops={o.destination_id:o for o in scope.operations}
    if (len(entries)!=len(plan.entries) or len(ops)!=len(scope.operations) or set(entries)!=set(ev.records)
            or {e.destination_id for e in plan.entries if e.operation is not None}!=set(ops)):
        raise ValueError('NUMERIC_SCOPE_COVERAGE_CONFLICT')
    work=[]; locations=set()
    for e in plan.entries:
        d=e.destination; c=d.cell; loc=(c.location.worksheet,c.location.coordinate)
        if loc in locations or d!=ev.records[e.destination_id].destination:
            raise ValueError('NUMERIC_DESTINATION_CONFLICT')
        locations.add(loc)
        if e.operation is None:
            if e.action in (PlanAction.PROPOSED_FILL,PlanAction.PROPOSED_REPLACEMENT,PlanAction.NO_CHANGE):
                raise ValueError('NUMERIC_SCOPE_COVERAGE_CONFLICT')
            continue
        o=ops[e.destination_id];a=e.approval
        if d.value_kind is not ValueKind.NUMERIC and not allow_markers: raise ValueError('NUMERIC_ONLY_SCOPE_REQUIRED')
        if (e.operation!=o or a is None or e.resolved_status is not MappingStatus.MATCHED
                or a.selection.destination_id!=e.destination_id or a.selection.source!=o.source
                or a.approval_digest!=o.approval_digest or a.selection.evidence_digest!=o.evidence_digest
                or o.snapshot_digest!=_digest(c) or o.source not in ev.records[e.destination_id].sources):
            raise ValueError('NUMERIC_OPERATION_CONFLICT')
        if d.value_kind is ValueKind.SIGNIFICANCE:
            from .significance_population import _marker_token
            work.append((e,_marker_token(ev,e,ops,entries,plan)))
            continue
        if d.value_kind is not ValueKind.NUMERIC: raise ValueError('NUMERIC_ONLY_SCOPE_REQUIRED')
        n=ev.numbers.get((e.destination_id,o.source.key));v=e.proposed_value
        if (n is None or n.destination!=d or n.source!=o.source or n.compatibility is not ValidationState.PASS
                or n.claim is None or n.preview!=v or type(v) is not Decimal
                or o.proposed_value_digest!=_digest(('numeric',v,n.claim))):
            raise ValueError('NUMERIC_PROPOSAL_CONFLICT')
        assert isinstance(v,Decimal) and n.claim is not None
        if d.metric is None or not _valid(v,n.claim.destination_unit,d.metric) or classify_format(c.number_format) is FormatKind.UNSUPPORTED:
            raise ValueError('NUMERIC_UNIT_FORMAT_CONFLICT')
        if (c.merged is not False or c.hidden is not False or c.sheet_protected is not False
                or c.style_id is None or c.locked is None or c.state not in (CellState.BLANK,CellState.NUMBER)):
            raise ValueError('NUMERIC_DESTINATION_PROTECTED')
        replace=c.state is CellState.NUMBER
        expected=PlanAction.NO_CHANGE if replace and c.number==v else (PlanAction.PROPOSED_REPLACEMENT if replace else PlanAction.PROPOSED_FILL)
        protection=ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED if replace else ProtectionPolicy.CONDITIONAL_FILL
        if e.action is not expected or e.protection is not protection or o.replace_existing!=replace or (replace and plan.mode is not ProcessingMode.REFRESH_VALUES):
            raise ValueError('NUMERIC_ACTION_CONFLICT')
        token=_number_token(v)
        work.append((e,token))
    if not work: raise ValueError('NUMERIC_EMPTY_SCOPE')
    return work


def _stage_numeric_preview(source: bytes, execution: MappingExecution, plan: PopulationPlan, expected_plan_digest: str) -> NumericalStage:
    """Stage numerical proposals from an already verified, trusted preview.

    This is a private test primitive, NOT a final authorization verifier. A
    matching digest is not a signature. Does not trust a plan from a caller
    outside the backend. No paths or ledger are accepted. All-or-nothing bytes
    returned only after independent reader and package checks.
    """
    work=_validated_preview(source,execution,plan,expected_plan_digest)
    before=_parts(source); paths=_sheet_paths(before); after=dict(before); records=[]
    from .formula_protection import _guard_targets, _audit_exact_preservation
    _guard_targets(before,paths,tuple((e.destination.cell.location.worksheet,e.destination.cell.location.coordinate) for e,_ in work))
    wb=load_workbook(BytesIO(source),data_only=False,keep_links=False)
    try:
        for e,token in work:
            c=e.destination.cell; sheet=c.location.worksheet; coord=c.location.coordinate
            _verify_cell(wb,e,c.number)
            if sheet not in paths: raise ValueError('NUMERIC_SHEET_CONFLICT')
            path=paths[sheet]
            if e.action is PlanAction.NO_CHANGE: continue
            after[path]=_replace_cell(after[path],coord,c.style_id,c.raw,token)
            records.append(NumericalStageRecord(e.destination_id,sheet,coord,c.raw,token,e.proposed_value))
    finally: wb.close()
    # No-op must return original bytes. No file is created in either branch.
    if records:
        output=BytesIO()
        with ZipFile(BytesIO(source)) as old, ZipFile(output,'w') as new:
            new.comment=old.comment
            for info in old.infolist(): new.writestr(info,after[info.filename])
        staged=output.getvalue()
    else: staged=source
    actual=_parts(staged)
    if actual!=after: raise ValueError('NUMERIC_PACKAGE_VERIFICATION_FAILED')
    _audit_changes(before,actual,paths,records)
    _audit_exact_preservation(before,actual,paths,records)
    reopened=load_workbook(BytesIO(staged),data_only=False,keep_links=False)
    try:
        if tuple(reopened.sheetnames)!=tuple(paths): raise ValueError('NUMERIC_SHEET_CONFLICT')
        for e,token in work:
            _verify_cell(reopened,e,e.proposed_value,after=True)
            c=e.destination.cell; element=_cell(actual[paths[c.location.worksheet]],c.location.coordinate)
            if len(element)!=1 or element[0].tag!=Q('v') or Decimal(element[0].text)!=e.proposed_value:
                raise ValueError('NUMERIC_XML_ROUNDTRIP_CONFLICT')
    finally: reopened.close()
    return NumericalStage(plan.template_sha256,sha256(staged).hexdigest(),plan.digest,tuple(records),sum(before[k]==actual[k] for k in before),staged)
