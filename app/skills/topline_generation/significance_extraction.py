"""Preserve exported MK evidence without inferring comparison letters from order.

Numerical extraction acceptance is distinct from significance interpretation and
reporting approval. An empty MK cell is evidence of a blank, not authorization
 to clear a template marker. No significance tests are calculated here.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from io import BytesIO
import re

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter

from .banner_extraction import BannerCatalog
from .contracts import Metric, MarkerState, SignificanceRecord, SourceLocation, ValidationState, ValueState
from .input_validation import (DEFAULT_LIMITS, InputLimits, InputRole, InputValidationError,
    WorkbookInput, WorkbookManifest, read_verified_snapshot)
from .statistical_extraction import StatisticalCatalog, StatisticalObservation
from .table_discovery import SHEETS


def _norm(s):
    return ' '.join(s.split()).casefold() if isinstance(s,str) else ''


@dataclass(frozen=True, slots=True)
class ComparisonDefinition:
    """Caller-supplied comparison evidence; not itself authorization.

    Keys are complete semantic column keys, never column ordinals. Token is exact
    (case-sensitive). A separate definition is needed for each supported token.
    """
    table_number: int
    receiving_key: tuple
    token: str
    referenced_keys: tuple[tuple, ...]
    group_id: str
    evidence_id: str

    def __post_init__(self):
        if type(self.table_number) is not int or self.table_number < 1:
            raise ValueError('Invalid table number.')
        if not isinstance(self.receiving_key,tuple) or not self.receiving_key:
            raise ValueError('Explicit receiving column key required.')
        if not _tokens(self.token) or len(_tokens(self.token)) != 1 or self.token != _tokens(self.token)[0]:
            raise ValueError('Explicit single supported token required.')
        if (not isinstance(self.referenced_keys,tuple) or not self.referenced_keys
            or any(not isinstance(k,tuple) or not k for k in self.referenced_keys)
            or self.receiving_key in self.referenced_keys
            or len(set(self.referenced_keys))!=len(self.referenced_keys)):
            raise ValueError('Distinct comparison target keys required; no self comparison.')
        if not all(isinstance(s,str) and s.strip() for s in (self.group_id,self.evidence_id)):
            raise ValueError('Comparison group and evidence required.')


@dataclass(frozen=True, slots=True)
class ComparisonMetadata:
    workbook_id: str
    definitions: tuple[ComparisonDefinition, ...]

    def __post_init__(self):
        if not isinstance(self.workbook_id,str) or not self.workbook_id.strip():
            raise ValueError('Workbook fingerprint required.')
        if not isinstance(self.definitions,tuple) or not all(isinstance(d,ComparisonDefinition) for d in self.definitions):
            raise ValueError('Comparison definitions must be a tuple.')
        keys=[(d.table_number,d.receiving_key,d.token) for d in self.definitions]
        if len(keys)!=len(set(keys)): raise ValueError('Duplicate comparison definition.')


@dataclass(frozen=True, slots=True)
class MarkerObservation:
    statistic: StatisticalObservation
    location: SourceLocation
    raw_marker: str | None
    state: MarkerState


@dataclass(frozen=True, slots=True)
class ComparisonFlag:
    table_number: int
    column_key: tuple
    location: SourceLocation
    raw: str | None


@dataclass(frozen=True, slots=True)
class LegendEvidence:
    table_number: int
    location: SourceLocation
    raw: str | None


@dataclass(frozen=True, slots=True)
class MarkerInterpretation:
    statistical_record_id: str
    token: str
    confidence_percent: int | None
    group_id: str | None
    referenced_keys: tuple[tuple, ...]
    evidence_id: str | None


@dataclass(frozen=True, slots=True)
class SignificanceIssue:
    code: str
    worksheet: str | None
    coordinate: str | None
    message: str


@dataclass(frozen=True, slots=True)
class SignificanceCatalog:
    workbook_id: str
    status: ValidationState
    extraction_status: ValidationState
    observations: tuple[MarkerObservation, ...]
    records: tuple[SignificanceRecord, ...]
    flags: tuple[ComparisonFlag, ...]
    legends: tuple[LegendEvidence, ...]
    interpretations: tuple[MarkerInterpretation, ...]
    issues: tuple[SignificanceIssue, ...]
    excluded_tables: tuple[int, ...] = ()


def _tokens(raw):
    # Single letters or explicit separated tokens. No guessed splitting of AB.
    if not isinstance(raw,str) or not raw.strip(): return ()
    parts=tuple(re.split(r'[\s,;]+',raw.strip()))
    if not all(re.fullmatch(r'[A-Za-z]|\+{1,2}',p,re.ASCII) for p in parts): return ()
    if len(set(parts))!=len(parts): return ()
    return parts


def _marker(raw):
    if raw is None or raw=='': return raw,MarkerState.VERIFIED_BLANK
    if not isinstance(raw,str): return str(raw),MarkerState.UNRESOLVED
    if _norm(raw)=='suppressed': return raw,MarkerState.SUPPRESSED
    if _norm(raw) in ('unavailable','not available'): return raw,MarkerState.UNAVAILABLE
    return raw, MarkerState.PRESENT if _tokens(raw) else MarkerState.UNRESOLVED


def _confidence(raw_legend, token):
    # Only the observed explicit convention is supported. Never assume default levels.
    if _norm(raw_legend) != '90% lower case or +, 95% upper case or ++': return None
    return 90 if token=='+' or token.islower() else 95


def extract_significance(item: WorkbookInput, manifest: WorkbookManifest,
                         banners: BannerCatalog, statistics: StatisticalCatalog,
                         metadata: ComparisonMetadata | None = None,
                         limits: InputLimits = DEFAULT_LIMITS) -> SignificanceCatalog:
    if item.role is not InputRole.PANEL or manifest.role is not InputRole.PANEL:
        raise InputValidationError('INVALID_INPUT_ROLES','Significance extraction requires a panel.')
    if banners.workbook_id!=manifest.file_id or statistics.workbook_id!=manifest.file_id or (metadata is not None and metadata.workbook_id!=manifest.file_id):
        raise InputValidationError('CATALOG_MISMATCH','Catalog or comparison metadata fingerprint differs from manifest.')
    data=read_verified_snapshot(item,manifest,limits)
    if (banners.status is not ValidationState.PASS or banners.issues or not banners.tables
        or statistics.extraction_status is not ValidationState.PASS or not statistics.records):
        return SignificanceCatalog(manifest.file_id,ValidationState.REVIEW_REQUIRED,ValidationState.REVIEW_REQUIRED,
            (),(),(),(),(),(SignificanceIssue('PREREQUISITES_NOT_ACCEPTED',None,None,'Resolve upstream extraction issues first.'),),statistics.excluded_tables)
    issues=[]; observations=[]; flags=[]; legends=[]; records=[]; interpretations=[]
    def issue(code,sheet,coord,msg): issues.append(SignificanceIssue(code,sheet,coord,msg))
    excluded=set(statistics.excluded_tables)
    # Match the exact cell of the immediately preceding PV/RS row to the
    # accepted statistical observation, including redundant exported copies.
    groups=defaultdict(list); lookup={}; primary_records={}
    for r in statistics.records:
        if r.identity.metric in (Metric.PERCENTAGE,Metric.MEAN,Metric.STANDARD_DEVIATION,Metric.STANDARD_ERROR):
            loc=r.provenance[0]
            key=(loc.worksheet,loc.coordinate)
            if key in primary_records: issue('DUPLICATE_PRIMARY_RECORD',*key,'Duplicate primary source coordinate.')
            primary_records[key]=r
    for o in statistics.observations:
        if o.metric not in (Metric.PERCENTAGE,Metric.MEAN,Metric.STANDARD_DEVIATION,Metric.STANDARD_ERROR): continue
        key=(o.location.worksheet,o.location.coordinate)
        if key in lookup: issue('DUPLICATE_STATISTIC_LOCATION',*key,'Duplicate numerical observation coordinate.')
        lookup[key]=o;groups[o.key].append(o)
    columns_by_table=defaultdict(dict)
    for t in banners.tables:
        if t.identity.boundary.worksheet=='Markers':
            for c in t.columns: columns_by_table[t.identity.boundary.table_number][c.semantic_key]=c
    definitions={}
    for d in metadata.definitions if metadata else ():
        cols=columns_by_table.get(d.table_number,{})
        if d.table_number in excluded or d.receiving_key not in cols or any(k not in cols for k in d.referenced_keys):
            issue('UNMATCHED_COMPARISON_METADATA',None,None,'Comparison definition does not resolve to supported table columns.')
            continue
        definitions[(d.table_number,d.receiving_key,d.token)]=d
    by_key=defaultdict(dict); flag_groups=defaultdict(dict); legend_groups=defaultdict(dict)
    wb=None
    try:
        wb=load_workbook(BytesIO(data),read_only=True,data_only=False,keep_links=False)
        for sheet in SHEETS:
            ws=wb[sheet];ws.reset_dimensions()
            tables=sorted((t for t in banners.tables if t.identity.boundary.worksheet==sheet),key=lambda t:t.identity.boundary.start_row)
            cursor=0; prev_tag=None; cf_seen=False
            for row,cells in enumerate(ws.iter_rows(values_only=True),1):
                if row>limits.max_rows or len(cells)>limits.max_columns: raise InputValidationError('SHEET_LIMIT','Significance extraction exceeds worksheet limits.')
                tag=cells[0] if cells else None;label=cells[1] if len(cells)>1 else None
                if cursor>=len(tables) or row<tables[cursor].identity.boundary.start_row:
                    if tag in ('MK','CF'):issue('ORPHAN_MARKER_METADATA',sheet,f'A{row}','Marker evidence outside table.')
                    prev_tag=tag;continue
                t=tables[cursor];b=t.identity.boundary;n=b.table_number
                if n in excluded:
                    if row==b.end_row:cursor+=1;cf_seen=False
                    prev_tag=tag;continue
                cols={c.identity.column:c for c in t.columns}
                if tag in ('MK','CF'):
                    if label not in (None,''): issue('UNEXPECTED_MARKER_LABEL',sheet,f'B{row}','Unexpected marker/flag row label.')
                    if any(v is not None and v!='' and col not in cols for col,v in enumerate(cells[2:],3)):
                        issue('UNLABELED_MARKER_COLUMN',sheet,f'A{row}','Evidence outside resolved columns.')
                if tag=='CF':
                    if cf_seen:issue('DUPLICATE_CF',sheet,f'A{row}','Repeated comparison flag row.')
                    cf_seen=True
                    for col,c in cols.items():
                        coord=f'{get_column_letter(col)}{row}';raw=cells[col-1] if col<=len(cells) else None
                        if raw is not None and (not isinstance(raw,str) or raw.lstrip().startswith('=')):
                            issue('INVALID_CF',sheet,coord,'Unsupported comparison flag; retained as evidence.');raw=str(raw)
                        f=ComparisonFlag(n,c.semantic_key,SourceLocation(manifest.file_id,sheet,coord),raw)
                        flags.append(f);flag_groups[(n,c.semantic_key)][sheet]=f
                if tag=='MK':
                    if prev_tag not in ('PV','RS'):
                        issue('ORPHAN_MK',sheet,f'A{row}','MK must immediately follow an accepted PV or RS row.')
                    else:
                        for col,c in cols.items():
                            letter=get_column_letter(col);coord=f'{letter}{row}';o=lookup.get((sheet,f'{letter}{row-1}'))
                            if o is None or o.table_number!=n or o.column.semantic_key!=c.semantic_key:
                                issue('MARKER_STATISTIC_UNRESOLVED',sheet,coord,'No exact preceding statistical observation.');continue
                            raw,state=_marker(cells[col-1] if col<=len(cells) else None)
                            obs=MarkerObservation(o,SourceLocation(manifest.file_id,sheet,coord),raw,state)
                            observations.append(obs)
                            if sheet in by_key[o.key]:issue('DUPLICATE_MARKER',sheet,coord,'Repeated marker association.')
                            by_key[o.key][sheet]=obs
                            if state is MarkerState.UNRESOLVED:issue('UNSUPPORTED_MARKER',sheet,coord,'Unsupported notation; no interpretation inferred.')
                            if state is MarkerState.PRESENT and (o.value.state is not ValueState.PRESENT or o.base is None or o.base.value.normalized==0):
                                issue('MARKER_WITHOUT_USABLE_STATISTIC',sheet,coord,'Marker associated with unusable statistic or zero base.')
                if row==b.end_row:
                    raw=label if isinstance(label,str) else None
                    if tag!='FT':issue('BOUNDARY_MISMATCH',sheet,f'A{row}','Expected FT footer.')
                    l=LegendEvidence(n,SourceLocation(manifest.file_id,sheet,f'B{row}'),raw)
                    legends.append(l);legend_groups[n][sheet]=l
                    cursor+=1;cf_seen=False
                prev_tag=tag
            if cursor!=len(tables):issue('BOUNDARY_MISMATCH',sheet,None,'Not all accepted tables encountered.')
    except InputValidationError:raise
    except Exception as exc:raise InputValidationError('SIGNIFICANCE_READ_ERROR','Could not read supported marker evidence.') from exc
    finally:
        if wb is not None:wb.close()
    for values in flag_groups.values():
        if set(values)!=set(SHEETS) or len({f.raw for f in values.values()})!=1:
            issue('CF_COPY_CONFLICT',None,None,'Comparison flags differ across equivalent columns or sheets.')
    for values in legend_groups.values():
        if set(values)!=set(SHEETS) or len({_norm(l.raw) for l in values.values()})!=1:
            issue('LEGEND_COPY_CONFLICT',None,None,'Footer legend differs across worksheets.')
    # Keep structural failures separate from unresolved interpretation metadata.
    unresolved=0; used=set()
    for key,group in groups.items():
        prim=[o for o in group if o.primary]
        r=primary_records.get((prim[0].location.worksheet,prim[0].location.coordinate)) if len(prim)==1 else None
        if r is None:
            issue('MARKER_RECORD_UNRESOLVED',None,None,'Missing unique accepted canonical statistic.');continue
        copies=by_key.get(key,{})
        subject=r.identity.scope.subject_id
        if not copies:
            records.append(SignificanceRecord(r.record_id,subject,MarkerState.ABSENT,None,validation=ValidationState.REVIEW_REQUIRED));continue
        # Tables and Markers are expected to agree where both numeric copies exist.
        expected={o.location.worksheet for o in group}&{'Tables','Markers'}
        chosen=copies.get('Markers') or copies.get('Tables') or copies.get('Percents')
        comparable=[a for a in copies.values()]
        if ('Markers' not in copies or not expected.issubset(copies)
            or len({(a.state,a.raw_marker) for a in comparable})!=1):
            issue('MARKER_COPY_CONFLICT',chosen.location.worksheet,chosen.location.coordinate,'Primary Markers evidence missing or equivalent markers disagree.')
            records.append(SignificanceRecord(r.record_id,subject,MarkerState.UNRESOLVED,chosen.raw_marker,
                tuple(a.location for a in comparable),validation=ValidationState.REVIEW_REQUIRED));continue
        raw,state=chosen.raw_marker,chosen.state
        legend=legend_groups.get(chosen.statistic.table_number,{}).get('Markers')
        legend_raw=legend.raw if legend else None
        refs=[];groups_seen=set();all_resolved=state is MarkerState.PRESENT
        if state is MarkerState.PRESENT:
            for token in _tokens(raw):
                dkey=(chosen.statistic.table_number,chosen.statistic.column.semantic_key,token)
                d=definitions.get(dkey);confidence=_confidence(legend_raw,token)
                if d:used.add(dkey);groups_seen.add(d.group_id)
                if not d or confidence is None:all_resolved=False
                else:
                    for target in d.referenced_keys:
                        c=columns_by_table[d.table_number][target]
                        refs.append(c.identity.product_code if c.identity.product_code is not None else 'column:'+_norm(str(c.identity.raw_label)))
                interpretations.append(MarkerInterpretation(r.record_id,token,confidence,d.group_id if d else None,d.referenced_keys if d else (),d.evidence_id if d else None))
            if len(groups_seen)!=1:all_resolved=False
            if not all_resolved:unresolved+=1
        records.append(SignificanceRecord(r.record_id,subject,state,raw,tuple(a.location for a in comparable),
            next(iter(groups_seen)) if all_resolved else None,tuple(dict.fromkeys(refs)) if all_resolved else (),legend_raw,ValidationState.REVIEW_REQUIRED))
    if not records:issue('NO_SIGNIFICANCE_RECORDS',None,None,'No applicable percentage or score records.')
    if definitions.keys()-used:issue('UNUSED_COMPARISON_METADATA',None,None,'Comparison definitions not matched to an exported marker.')
    extraction=ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS
    if unresolved:issue('COMPARISON_INTERPRETATION_REQUIRED',None,None,f'{unresolved} marker records require comparison or legend definitions.')
    if any(f.raw not in (None,'') for f in flags):issue('CF_SEMANTICS_REQUIRED',None,None,'Raw CF flags retained; flag meaning is not inferred.')
    issue('REPORTING_APPROVAL_REQUIRED',None,None,'No marker state authorizes template modification or statistical claims without reporting review.')
    return SignificanceCatalog(manifest.file_id,ValidationState.REVIEW_REQUIRED,extraction,tuple(observations),tuple(records),tuple(flags),tuple(legends),tuple(interpretations),tuple(issues),statistics.excluded_tables)
