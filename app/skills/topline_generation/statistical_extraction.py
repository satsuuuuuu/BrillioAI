"""Extract exported RW/PV/RS evidence; never synthesize nets or infer scale coding.

Primary sources: Tables/RW, Percents/PV and Percents/RS. Secondary copies
are checked when present; significance and reporting approval are separate.
"""
from __future__ import annotations
from collections import defaultdict, Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
import re

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter

from .base_extraction import BaseCatalog, _raw_numeric_tokens
from .banner_extraction import BannerCatalog, BannerColumn
from .contracts import (Metric, NumericValue, ResponseKind, RespondentBase,
    SourceLocation, SourceStatisticalRecord, StatisticalIdentity, StatisticalScope,
    SubjectKind, Unit, ValidationState, ValueState)
from .input_validation import (DEFAULT_LIMITS, InputLimits, InputRole,
    InputValidationError, WorkbookInput, WorkbookManifest, read_verified_snapshot)
from .table_discovery import SHEETS


def _norm(s: str) -> str:
    return ' '.join(s.split()).casefold()


_STATS = {'mean score': Metric.MEAN, 'mean': Metric.MEAN,
          'standard deviation': Metric.STANDARD_DEVIATION,
          'standard error': Metric.STANDARD_ERROR}


@dataclass(frozen=True, slots=True)
class StatisticalIssue:
    code: str
    worksheet: str | None
    coordinate: str | None
    message: str


@dataclass(frozen=True, slots=True)
class StatisticalObservation:
    table_number: int
    question_id: str
    column: BannerColumn
    metric: Metric
    response_kind: ResponseKind
    response_id: str | None
    raw_label: str
    label_location: SourceLocation
    location: SourceLocation
    value: NumericValue
    base: RespondentBase | None
    primary: bool

    @property
    def key(self):
        return (self.table_number, self.question_id, self.column.semantic_key,
                self.metric, self.response_kind, self.response_id)


@dataclass(frozen=True, slots=True)
class StatisticalCatalog:
    workbook_id: str
    status: ValidationState
    extraction_status: ValidationState
    observations: tuple[StatisticalObservation, ...]
    records: tuple[SourceStatisticalRecord, ...]
    issues: tuple[StatisticalIssue, ...]
    excluded_tables: tuple[int, ...] = ()


def _label(label):
    return isinstance(label, str) and bool(label.strip()) and not label.lstrip().startswith('=')


def _classification(tag, label):
    if tag == 'RS':
        return _STATS.get(_norm(label)), ResponseKind.NONE, None
    name = _norm(label)
    net = (name.endswith('(net)') or bool(re.fullmatch(r'(?:top|bottom)(?: \d+)? box', name)))
    return (Metric.FREQUENCY if tag == 'RW' else Metric.PERCENTAGE,
            ResponseKind.NET if net else ResponseKind.CATEGORY, name)


def _number(raw, token, unit, metric):
    if raw is None or isinstance(raw, str) and not raw.strip():
        return NumericValue(raw, None, unit, ValueState.MISSING)
    if isinstance(raw, str):
        state = {'suppressed': ValueState.SUPPRESSED, 'unavailable': ValueState.UNAVAILABLE,
                 'not available': ValueState.UNAVAILABLE}.get(_norm(raw), ValueState.INVALID)
        return NumericValue(raw, None, unit, state)
    if type(raw) in (int, float) and token is not None:
        try:
            if len(token) > 128 or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', token, re.ASCII):
                raise ValueError('Unsupported numeric token')
            n = Decimal(token)
            if not n.is_finite() or abs(n.adjusted()) > 308:
                raise ValueError('Invalid numeric token')
            if metric is not Metric.MEAN and n < 0:
                raise ValueError('Negative statistic')
            if unit is Unit.PERCENT and n > 100 or unit is Unit.PROPORTION and n > 1:
                raise ValueError('Out-of-range percentage')
            return NumericValue(token, n, unit, ValueState.PRESENT)
        except (ValueError, InvalidOperation):
            return NumericValue(token, None, unit, ValueState.INVALID)
    return NumericValue(str(raw), None, unit, ValueState.INVALID)


def extract_statistics(item: WorkbookInput, manifest: WorkbookManifest,
                       banners: BannerCatalog, bases: BaseCatalog,
                       limits: InputLimits = DEFAULT_LIMITS) -> StatisticalCatalog:
    if item.role is not InputRole.PANEL or manifest.role is not InputRole.PANEL:
        raise InputValidationError('INVALID_INPUT_ROLES', 'Statistical extraction requires a panel.')
    if banners.workbook_id != manifest.file_id or bases.workbook_id != manifest.file_id:
        raise InputValidationError('CATALOG_MISMATCH', 'Catalog fingerprint differs from manifest.')
    data = read_verified_snapshot(item, manifest, limits)
    if (banners.status is not ValidationState.PASS or banners.issues or not banners.tables
        or banners.panel is None or bases.extraction_status is not ValidationState.PASS):
        return StatisticalCatalog(manifest.file_id, ValidationState.REVIEW_REQUIRED,
            ValidationState.REVIEW_REQUIRED, (), (),
            (StatisticalIssue('PREREQUISITES_NOT_ACCEPTED', None, None,
                              'Resolve structural or numerical base issues first.'),))
    issues = []
    excluded = set()
    observations = []
    base_index = defaultdict(dict)
    for record in bases.records:
        for o in record.observations:
            base_index[(o.table_number, o.question_id, o.column.semantic_key)][record.base.base_id] = record.base

    def issue(code, sheet, coord, message):
        issues.append(StatisticalIssue(code, sheet, coord, message))

    # Track which optional redundant copies actually appear in each table.
    inventory = defaultdict(set)
    wb = None
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        for sheet in SHEETS:
            ws = wb[sheet]
            ws.reset_dimensions()
            tables = sorted((t for t in banners.tables if t.identity.boundary.worksheet == sheet),
                            key=lambda t:t.identity.boundary.start_row)
            cursor = 0
            pending = []
            cp = None
            prev_rw = None
            seen = set()
            row_counts = Counter()
            for row, cells in enumerate(ws.iter_rows(values_only=True),1):
                if row > limits.max_rows or len(cells) > limits.max_columns:
                    raise InputValidationError('SHEET_LIMIT', 'Statistical extraction exceeds worksheet limits.')
                tag = cells[0] if cells else None
                label = cells[1] if len(cells)>1 else None
                if cursor >= len(tables) or row < tables[cursor].identity.boundary.start_row:
                    if tag in ('RW','PV','RS','CP'):
                        issue('ORPHAN_STATISTIC',sheet,f'A{row}','Statistical row outside validated table.')
                    continue
                t = tables[cursor]
                b = t.identity.boundary
                q = t.identity.question_id
                # BR-DP-003 numerical generation scope: Q/P variables only.
                # Screener and household tables remain in upstream catalogs.
                if not q or not re.match(r"^[QP]\d",q):
                    excluded.add(b.table_number)
                    if row == b.end_row:
                        cursor += 1
                        cp=None;prev_rw=None;seen=set();row_counts=Counter()
                    continue
                columns = {c.identity.column:c for c in t.columns}
                if tag == 'CP':
                    if cp is not None or seen:
                        issue('INVALID_CP',sheet,f'A{row}','Repeated or late percentage unit row.')
                    cp = {}
                    for n in columns:
                        raw = cells[n-1] if n<=len(cells) else None
                        cp[n] = {'%':Unit.PERCENT,'proportion':Unit.PROPORTION}.get(_norm(raw) if isinstance(raw,str) else '',Unit.UNKNOWN)
                        if cp[n] is Unit.UNKNOWN:
                            issue('PERCENT_UNIT_UNRESOLVED',sheet,f'{get_column_letter(n)}{row}','Explicit supported CP unit required.')
                if tag in ('RW','PV','RS'):
                    if tag == 'RW' and sheet != 'Tables':
                        issue('UNEXPECTED_FREQUENCY_ROW',sheet,f'A{row}','RW outside Tables is unsupported.')
                    if tag == 'PV' and sheet == 'Tables' and not _label(label):
                        if prev_rw is None or prev_rw[0] != row-1 or label not in (None,''):
                            issue('UNLABELED_PERCENT_ROW',sheet,f'B{row}','PV has no adjacent labeled RW source.')
                        else:
                            label = prev_rw[1]
                    label_row = prev_rw[0] if tag=='PV' and sheet=='Tables' and (len(cells)<2 or cells[1] in (None,'')) and prev_rw else row
                    if not _label(label):
                        issue('INVALID_STATISTIC_LABEL',sheet,f'B{row}','Explicit statistical label required.')
                    else:
                        metric,kind,response_id = _classification(tag,label)
                        if metric is None:
                            issue('UNSUPPORTED_STATISTIC',sheet,f'B{row}','Unsupported RS label; not interpreted.')
                        else:
                            row_key=(metric,kind,response_id)
                            if row_key in seen:
                                issue('DUPLICATE_STATISTIC_ROW',sheet,f'B{row}','Repeated statistical row identity.')
                            seen.add(row_key)
                            row_counts[metric]+=1
                            primary=(sheet=='Tables' and tag=='RW') or (sheet=='Percents' and tag in ('PV','RS'))
                            if any(v is not None and (not isinstance(v,str) or v.strip()) and n not in columns for n,v in enumerate(cells[2:],3)):
                                issue('UNLABELED_STATISTIC_COLUMN',sheet,f'A{row}','Value outside resolved columns.')
                            for n,c in columns.items():
                                coord=f'{get_column_letter(n)}{row}'
                                candidates=base_index.get((b.table_number,q,c.semantic_key),{})
                                base=next(iter(candidates.values())) if len(candidates)==1 else None
                                if base is None:
                                    issue('BASE_NOT_UNIQUE',sheet,coord,'No unique applicable RT base; explicit selection required.')
                                unit=(Unit.UNKNOWN if metric is Metric.FREQUENCY else
                                      (cp or {}).get(n,Unit.UNKNOWN) if metric is Metric.PERCENTAGE else Unit.SCALE_POINT)
                                # RW denotes frequency evidence, not proof of weighting methodology.
                                if metric is Metric.PERCENTAGE and unit is Unit.UNKNOWN:
                                    issue('PERCENT_UNIT_UNRESOLVED',sheet,coord,'Percentage unit not established by CP.')
                                raw=cells[n-1] if n<=len(cells) else None
                                pending.append((t,c,row,label_row,label,metric,kind,response_id,unit,raw,base,primary))
                    prev_rw=(row,label) if tag=='RW' and _label(label) else None
                else:
                    prev_rw=None
                if row == b.end_row:
                    if tag!='FT': issue('BOUNDARY_MISMATCH',sheet,f'A{row}','Expected FT.')
                    if not seen: issue('NO_STATISTICS',sheet,f'A{row}','No supported statistical rows.')
                    for metric,count in row_counts.items():
                        if count: inventory[(b.table_number,metric)].add(sheet)
                    cursor+=1;cp=None;prev_rw=None;seen=set();row_counts=Counter()
            if cursor!=len(tables): issue('BOUNDARY_MISMATCH',sheet,None,'Not all accepted tables encountered.')
            tokens=_raw_numeric_tokens(data,sheet,{p[2] for p in pending})
            for t,c,row,label_row,label,metric,kind,rid,unit,raw,base,primary in pending:
                coord=f'{get_column_letter(c.identity.column)}{row}'
                value=_number(raw,tokens.get(coord),unit,metric)
                if value.state is not ValueState.PRESENT:
                    issue('STATISTIC_'+value.state.value,sheet,coord,'Exported statistic not usable; raw evidence retained.')
                if base is not None and base.value.normalized==0 and value.state is ValueState.PRESENT:
                    if metric is not Metric.FREQUENCY or value.normalized!=0:
                        issue('ZERO_DENOMINATOR',sheet,coord,'Exported value retained but zero base requires review.')
                observations.append(StatisticalObservation(t.identity.boundary.table_number,t.identity.question_id,c,metric,kind,rid,label,
                    SourceLocation(manifest.file_id,sheet,f'B{label_row}'),SourceLocation(manifest.file_id,sheet,coord),value,base,primary))
    except InputValidationError:
        raise
    except Exception as exc:
        raise InputValidationError('STATISTICAL_READ_ERROR','Could not read supported statistical evidence.') from exc
    finally:
        if wb is not None: wb.close()

    groups=defaultdict(list)
    for o in observations: groups[o.key].append(o)
    records=[]
    titles={(t.identity.boundary.table_number,t.identity.boundary.worksheet):t.identity.boundary.variable_title for t in banners.tables}
    for key,group in groups.items():
        prim=[o for o in group if o.primary]
        if len(prim)!=1:
            issue('PRIMARY_SOURCE_NOT_UNIQUE',None,None,'Missing or duplicate primary statistical evidence.')
            continue
        o=prim[0]
        # Optional copies may be absent entirely, but partial copies cannot silently disagree.
        expected=inventory[(o.table_number,o.metric)]
        if len(group)!=len(expected) or {a.location.worksheet for a in group}!=expected:
            issue('INCOMPLETE_STATISTIC_COPIES',o.location.worksheet,o.location.coordinate,'Equivalent copies missing or duplicated.')
            continue
        if len({(a.value.state,a.value.normalized,a.value.unit) for a in group})!=1:
            issue('STATISTIC_COPY_CONFLICT',o.location.worksheet,o.location.coordinate,'Equivalent exported values or units disagree.')
            continue
        # Counts and percentages must have independent, matching response evidence.
        if o.metric in (Metric.FREQUENCY,Metric.PERCENTAGE):
            other=Metric.PERCENTAGE if o.metric is Metric.FREQUENCY else Metric.FREQUENCY
            other_key=(*key[:3],other,*key[4:])
            if len([a for a in groups.get(other_key,()) if a.primary])!=1:
                issue('RESPONSE_PAIR_MISSING',o.location.worksheet,o.location.coordinate,'Independent RW/PV response evidence missing.')
        if o.base is None:
            continue
        col=o.column.identity
        subject_kind=SubjectKind.PRODUCT if col.product_code is not None else SubjectKind.SHARED_GROUP
        subject_id=col.product_code if col.product_code is not None else 'column:'+_norm(str(col.raw_label))
        scope=StatisticalScope(banners.panel.project_id,banners.panel.panel_id,o.question_id,str(o.table_number),
                               subject_kind,subject_id,o.column.banner_path,o.base.scope.condition_id)
        identity=StatisticalIdentity(scope,o.metric,o.response_kind,o.response_id,None)
        record_id=sha256(json.dumps([manifest.file_id,key],ensure_ascii=False).encode()).hexdigest()
        provenance=tuple(dict.fromkeys(loc for a in (o,*[a for a in group if a is not o]) for loc in (a.location,a.label_location)))
        title=titles[(o.table_number,o.location.worksheet)]
        records.append(SourceStatisticalRecord(record_id,identity,title,o.value,provenance,
                        o.raw_label if o.response_kind is not ResponseKind.NONE else None,o.base,ValidationState.REVIEW_REQUIRED))
    if not records: issue('NO_CANONICAL_STATISTICS',None,None,'No usable canonical source records.')
    extraction=ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS
    issue('REPORTING_METADATA_REQUIRED',None,None,'Scale, weighting, response/net meaning and reporting mapping require separate validation.')
    return StatisticalCatalog(manifest.file_id,ValidationState.REVIEW_REQUIRED,extraction,tuple(observations),tuple(records),tuple(issues),tuple(sorted(excluded)))
