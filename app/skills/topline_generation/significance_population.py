"""TG-06.7 private mixed numerical/marker staging, synthetic tests only.
No production permit, reservation, filesystem output or marker deletion.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from .contracts import MarkerState
from .destination_contracts import CellState, ValueKind
from .destination_protection import ProcessingMode, ProtectionPolicy
from .equivalence_resolution import _digest
from .formula_protection import _guard_targets, _audit_exact_preservation, _spans
from .numerical_population import (_validated_preview, _parts, _sheet_paths, _cell, _replace_cell,
    _verify_cell, _audit_changes, NumericalStageRecord, Q)
from .population_plan import PlanAction
from .significance_mapping import _tokens, _confidence
from .template_significance_inventory import SlotState


@dataclass(frozen=True,slots=True)
class MarkerStageRecord:
    destination_id: str
    worksheet: str
    coordinate: str
    before: str | None
    stored: str


@dataclass(frozen=True,slots=True)
class MixedStage:
    source_sha256: str
    staged_sha256: str
    plan_digest: str
    numerical_records: tuple[NumericalStageRecord,...]
    marker_records: tuple[MarkerStageRecord,...]
    unchanged_parts: int
    staged_bytes: bytes

    @property
    def write_authorized(self): return False


def _safe_marker(value):
    if type(value) is not str or len(value)>256 or not re.fullmatch(r'[A-Za-z+,; ]+',value) or not _tokens(value):
        raise ValueError('MARKER_TOKEN_UNSUPPORTED')
    return value


def _marker_token(ev,e,ops,entries,plan):
    d=e.destination;cell=d.cell;o=ops[e.destination_id]
    a=ev.markers.get(e.destination_id)
    if a is None or a.slot.record!=d or a.slot.state not in (SlotState.EXPLICIT_BLANK,SlotState.PRESENT):
        raise ValueError('MARKER_PHYSICAL_SLOT_REQUIRED')
    choices=[c for c in a.candidates if c.reference==o.source]
    if len(choices)!=1: raise ValueError('MARKER_CANDIDATE_CONFLICT')
    c=choices[0];claim=c.claim
    if c.marker is None or c.marker.state is not MarkerState.PRESENT or claim is None or not c.claim_consistent:
        raise ValueError('MARKER_PRESENT_COMPARISON_REQUIRED')
    v=_safe_marker(c.marker.raw_marker)
    if (e.proposed_value!=v or o.proposed_value_digest!=_digest(('marker',v,claim))
            or claim.marker!=o.source or claim.marker_destination_id!=e.destination_id
            or claim.template_sha256!=plan.template_sha256
            or d.associated_destination_id!=a.numerical.destination_id
            or {t.token for t in claim.targets}!=set(_tokens(v))
            or c.confidence!=tuple((t,_confidence(a.slot.raw_legend,t)) for t in _tokens(v))
            or any(conf is None for _,conf in c.confidence)):
        raise ValueError('MARKER_PROPOSAL_CONFLICT')
    required=((a.numerical.destination_id,c.statistic),*((t.numerical_destination_id,t.statistic) for t in claim.targets))
    if any(did not in ops or ops[did].source!=ref or entries[did].destination.value_kind is not ValueKind.NUMERIC
           for did,ref in required):
        raise ValueError('MARKER_NUMERICAL_SCOPE_REQUIRED')
    if (cell.merged is not False or cell.hidden is not False or cell.sheet_protected is not False
            or cell.style_id is None or cell.locked is None or cell.state not in (CellState.BLANK,CellState.TEXT)):
        raise ValueError('MARKER_DESTINATION_PROTECTED')
    occupied=cell.state is CellState.TEXT
    if occupied!=(a.slot.state is SlotState.PRESENT): raise ValueError('MARKER_SLOT_STATE_CONFLICT')
    expected=PlanAction.NO_CHANGE if occupied and cell.raw==v else (PlanAction.PROPOSED_REPLACEMENT if occupied else PlanAction.PROPOSED_FILL)
    policy=ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED if occupied else ProtectionPolicy.CONDITIONAL_FILL
    if e.action is not expected or e.protection is not policy or o.replace_existing!=occupied or (occupied and plan.mode is not ProcessingMode.REFRESH_VALUES):
        raise ValueError('MARKER_ACTION_CONFLICT')
    return v


def _shared_table(parts):
    """Conventional SST only; return simple text entries, never modify SST."""
    raw=parts.get('xl/sharedStrings.xml')
    if raw is None:return ()
    root=ET.fromstring(raw)
    if root.tag!=Q('sst'):raise ValueError('MARKER_SHARED_TABLE_CONFLICT')
    values=[]
    for item in root.findall(Q('si')):
        if (not item.attrib and len(item)==1 and item[0].tag==Q('t') and not len(item[0])
                and not set(item[0].attrib)-{'{http://www.w3.org/XML/1998/namespace}space'}):
            values.append(item[0].text)
        else:values.append(None)
    if root.get('uniqueCount') is not None and root.get('uniqueCount')!=str(len(values)):
        raise ValueError('MARKER_SHARED_TABLE_CONFLICT')
    return tuple(values)


def _marker_raw(xml,coord,style,old,token,shared=()):
    """Physical blank, simple inline text or existing exact SST entry."""
    token=_safe_marker(token);c=_cell(xml,coord)
    if set(c.attrib)-{'r','s','t'} or c.get('s','0')!=str(style): raise ValueError('MARKER_CELL_XML_PROTECTED')
    typ=c.get('t','n');i,j=_spans(xml,{coord})[coord];raw=xml[i:j]
    opening=re.match(rb'<c(?:[^<>"\']|"[^"<>]*"|\'[^\'<>]*\')*?>',raw)
    if opening is None: raise ValueError('MARKER_CELL_SYNTAX_UNSUPPORTED')
    tag=opening.group();body=raw[opening.end():]
    if typ=='n' and old is None:
        if len(c)>1 or any(ch.tag!=Q('v') or ch.text is not None or ch.attrib or len(ch) for ch in c): raise ValueError('MARKER_ORIGINAL_CONFLICT')
        if not (tag.endswith(b'/>') and not body or re.fullmatch(rb'\s*(?:<v(?:/>|></v>))?\s*</c>',body)):
            raise ValueError('MARKER_CELL_SYNTAX_UNSUPPORTED')
    elif typ=='inlineStr':
        if not len(c) and old is None:
            if not (tag.endswith(b'/>') and not body or re.fullmatch(rb'\s*</c>',body)): raise ValueError('MARKER_CELL_SYNTAX_UNSUPPORTED')
        else:
            if len(c)!=1 or c[0].tag!=Q('is') or c[0].attrib or len(c[0])!=1 or c[0][0].tag!=Q('t') or len(c[0][0]) or set(c[0][0].attrib)-{'{http://www.w3.org/XML/1998/namespace}space'} or c[0][0].text!=old:
                raise ValueError('MARKER_ORIGINAL_CONFLICT')
            if not re.fullmatch(rb'\s*<is><t(?: xml:space="preserve")?>[^<>]*</t></is>\s*</c>',body): raise ValueError('MARKER_CELL_SYNTAX_UNSUPPORTED')
    elif typ=='s':
        if (old is None or len(c)!=1 or c[0].tag!=Q('v') or c[0].attrib or len(c[0])
                or not re.fullmatch(r'0|[1-9][0-9]{0,8}',c[0].text or '')
                or not re.fullmatch(rb'<v>[0-9]+</v></c>',body)):
            raise ValueError('MARKER_SHARED_ORIGINAL_CONFLICT')
        index=int(c[0].text)
        if index>=len(shared) or shared[index]!=old:raise ValueError('MARKER_SHARED_ORIGINAL_CONFLICT')
        if old==token:next_index=index
        else:
            indices=[i for i,value in enumerate(shared) if value==token]
            if len(indices)!=1:raise ValueError('MARKER_SHARED_REPLACEMENT_REVIEW_REQUIRED')
            next_index=indices[0]
        return i,j,tag+b'<v>'+str(next_index).encode('ascii')+b'</v></c>'
    else: raise ValueError('MARKER_STORAGE_UNSUPPORTED')
    # Require ordinary unprefixed lexical attributes; do not rewrite anything
    # except the type attribute and the marker payload.
    tag=tag[:-2] if tag.endswith(b'/>') else tag[:-1]
    if 't' in c.attrib:
        tag,count=re.subn(rb'\bt="(?:n|inlineStr)"',b't="inlineStr"',tag)
        if count!=1: raise ValueError('MARKER_CELL_SYNTAX_UNSUPPORTED')
    else: tag+=b' t="inlineStr"'
    return (i,j,tag+b'><is><t xml:space="preserve">'+token.encode('ascii')+b'</t></is></c>')


def _replace_marker(xml,coord,style,old,token,shared=()):
    i,j,new=_marker_raw(xml,coord,style,old,token,shared)
    return xml[:i]+new+xml[j:]


def _verify_marker(wb,e,expected):
    c=e.destination.cell;ws=wb[c.location.worksheet];cell=ws[c.location.coordinate]
    hidden_col=any(dim.hidden and dim.min is not None and dim.max is not None and dim.min<=cell.column<=dim.max for dim in ws.column_dimensions.values())
    if (isinstance(cell,MergedCell) or cell.coordinate in ws.merged_cells or ws.protection.sheet or ws.sheet_state!='visible'
            or ws.row_dimensions[cell.row].hidden or hidden_col or cell.style_id!=c.style_id or cell.number_format!=c.number_format
            or cell.protection.locked!=c.locked or cell.value!=expected or (expected is not None and cell.data_type!='s')
            or (expected is None and cell.data_type not in ('n','s','inlineStr'))):
        raise ValueError('MARKER_READER_CONFLICT')


def _audit_mixed(before,after,paths,numerical,markers):
    """Check marker payloads independently, restore their spans, then reuse
    exact numerical and package audits. No unrelated bytes may change."""
    if set(before)!=set(after):raise ValueError('MARKER_PACKAGE_CONFLICT')
    restored=dict(after);groups={};shared=_shared_table(before)
    for r in markers:
        group=groups.setdefault(paths[r.worksheet],{})
        if r.coordinate in group:raise ValueError('MARKER_DUPLICATE_TARGET')
        group[r.coordinate]=r
    for name,group in groups.items():
        original=before[name];new=after[name];a=_spans(original,group);b=_spans(new,group);replacements=[]
        for coord,r in group.items():
            old=_cell(original,coord);cell=_cell(new,coord);expected=dict(old.attrib)
            if old.get('t')=='s':
                if (cell.attrib!=expected or len(cell)!=1 or cell[0].tag!=Q('v') or cell[0].attrib or len(cell[0])
                        or not re.fullmatch(r'0|[1-9][0-9]{0,8}',cell[0].text or '')):
                    raise ValueError('MARKER_AUDIT_PAYLOAD_CONFLICT')
                idx=int(cell[0].text)
                if idx>=len(shared) or shared[idx]!=r.stored:raise ValueError('MARKER_AUDIT_PAYLOAD_CONFLICT')
            else:
                expected['t']='inlineStr'
                if (cell.attrib!=expected or len(cell)!=1 or cell[0].tag!=Q('is') or cell[0].attrib or len(cell[0])!=1
                        or cell[0][0].tag!=Q('t') or len(cell[0][0]) or cell[0][0].attrib!={'{http://www.w3.org/XML/1998/namespace}space':'preserve'} or cell[0][0].text!=r.stored):
                    raise ValueError('MARKER_AUDIT_PAYLOAD_CONFLICT')
            i,j=a[coord];k,l=b[coord]
            if _marker_raw(original,coord,int(old.get('s','0')),r.before,r.stored,shared)[2]!=new[k:l]:
                raise ValueError('MARKER_AUDIT_LEXICAL_CONFLICT')
            replacements.append((k,l,original[i:j]))
        for k,l,raw in sorted(replacements,reverse=True):new=new[:k]+raw+new[l:]
        restored[name]=new
    _audit_changes(before,restored,paths,numerical)
    _audit_exact_preservation(before,restored,paths,numerical)
    # Ensure marker targets have not bypassed range checks.
    _guard_targets(before,paths,tuple((r.worksheet,r.coordinate) for r in markers))


def _stage_mixed_preview(source,execution,plan,expected_plan_digest):
    """Trusted in-process synthetic staging only; never a production permit."""
    work=_validated_preview(source,execution,plan,expected_plan_digest,allow_markers=True)
    if not any(e.destination.value_kind is ValueKind.SIGNIFICANCE for e,_ in work):raise ValueError('MARKER_SCOPE_REQUIRED')
    before=_parts(source);paths=_sheet_paths(before);after=dict(before);numbers=[];markers=[];shared=_shared_table(before)
    _guard_targets(before,paths,tuple((e.destination.cell.location.worksheet,e.destination.cell.location.coordinate) for e,_ in work))
    wb=load_workbook(BytesIO(source),data_only=False,keep_links=False)
    try:
        for e,token in work:
            c=e.destination.cell;sheet=c.location.worksheet;coord=c.location.coordinate;path=paths[sheet]
            if e.destination.value_kind is ValueKind.NUMERIC:
                _verify_cell(wb,e,c.number)
                if e.action is PlanAction.NO_CHANGE:continue
                after[path]=_replace_cell(after[path],coord,c.style_id,c.raw,token)
                numbers.append(NumericalStageRecord(e.destination_id,sheet,coord,c.raw,token,e.proposed_value))
            else:
                _verify_marker(wb,e,c.raw)
                # Even no-op must meet the supported lexical subset.
                _marker_raw(after[path],coord,c.style_id,c.raw,token,shared)
                if e.action is PlanAction.NO_CHANGE:continue
                after[path]=_replace_marker(after[path],coord,c.style_id,c.raw,token,shared)
                markers.append(MarkerStageRecord(e.destination_id,sheet,coord,c.raw,token))
    finally:wb.close()
    staged=source
    if numbers or markers:
        out=BytesIO()
        with ZipFile(BytesIO(source)) as old,ZipFile(out,'w') as new:
            new.comment=old.comment
            for info in old.infolist():new.writestr(info,after[info.filename])
        staged=out.getvalue()
    actual=_parts(staged)
    if actual!=after:raise ValueError('MARKER_PACKAGE_VERIFICATION_FAILED')
    _audit_mixed(before,actual,paths,numbers,markers)
    reopened=load_workbook(BytesIO(staged),data_only=False,keep_links=False)
    try:
        if tuple(reopened.sheetnames)!=tuple(paths):raise ValueError('MARKER_SHEET_CONFLICT')
        for e,token in work:
            c=e.destination.cell
            if e.destination.value_kind is ValueKind.NUMERIC:
                _verify_cell(reopened,e,e.proposed_value,after=True)
                el=_cell(actual[paths[c.location.worksheet]],c.location.coordinate)
                if len(el)!=1 or el[0].tag!=Q('v') or Decimal(el[0].text)!=e.proposed_value:raise ValueError('MARKER_NUMERICAL_ROUNDTRIP_CONFLICT')
            else:_verify_marker(reopened,e,token)
    finally:reopened.close()
    return MixedStage(plan.template_sha256,sha256(staged).hexdigest(),plan.digest,tuple(numbers),tuple(markers),sum(before[k]==actual[k] for k in before),staged)
