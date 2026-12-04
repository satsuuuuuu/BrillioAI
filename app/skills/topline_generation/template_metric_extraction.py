"""Read-only metric requests; no source mappings, computed values or write eligibility."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
import re
from openpyxl.utils.cell import get_column_letter
from .contracts import Metric, ResponseKind, SourceLocation, Unit, ValidationState
from .destination_contracts import CellState, SectionKind
from .section_identification import _norm, _HED, _JAR, _FOOTER
from .template_header_extraction import TemplateHeaderCatalog, extract_template_headers
from .template_inspection import _coordinate

_MATRIX = (SectionKind.HEDONICS, SectionKind.JUST_RIGHT)
_STATS = {'mean': Metric.MEAN, 'mean score': Metric.MEAN,
          'sd': Metric.STANDARD_DEVIATION, 'standard deviation': Metric.STANDARD_DEVIATION,
          'se': Metric.STANDARD_ERROR, 'standard error': Metric.STANDARD_ERROR}
_NETS = {'top 2 box (net)': 'TOP_2_BOX', 'bottom 2 box (net)': 'BOTTOM_2_BOX'}
_CATEGORIES = {
    SectionKind.PREFERENCE: ('preferred', 'not preferred'),
    SectionKind.OVERALL_LIKING: ('like extremely', 'like very much', 'like slightly',
        'neither like nor dislike', 'dislike slightly', 'dislike very much', 'dislike extremely'),
    SectionKind.PURCHASE_INTENTION: ('i definitely would buy it', 'i probably would buy it',
        'i might or might not buy it', 'i probably would not buy it', 'i definitely would not buy it'),
}
_FORMAT_INTEGER = re.compile(r'0|#,##0')
_FORMAT_DECIMAL = re.compile(r'(?:0|#,##0)\.0+%?|0%')

@dataclass(frozen=True, slots=True)
class MetricIssue:
    code: str
    section_id: str
    location: SourceLocation | None = None
    semantic_only: bool = False

@dataclass(frozen=True, slots=True)
class MetricRequest:
    section_id: str
    question_occurrence_id: str | None
    question_id: str | None
    panel_id: str
    product_code: str
    row: int
    column: int
    metric: Metric
    response_kind: ResponseKind | None
    response_label: str | None
    requested_role: str
    requested_unit: Unit
    # Storage representation, weighting, scale and response membership are NOT resolved here.
    label_location: SourceLocation
    raw_label: str
    metric_location: SourceLocation | None
    raw_metric_label: str | None
    unit_header_location: SourceLocation | None
    raw_unit_header: str | None
    number_format: str | None
    printed_code_tokens: tuple[str, ...] = ()

@dataclass(frozen=True, slots=True)
class SectionMetrics:
    section_id: str
    section_kind: SectionKind
    status: ValidationState
    semantic_status: ValidationState
    requests: tuple[MetricRequest, ...]
    issues: tuple[MetricIssue, ...]

@dataclass(frozen=True, slots=True)
class TemplateMetricCatalog:
    workbook_id: str
    status: ValidationState
    semantic_status: ValidationState
    preservation_status: ValidationState
    sections: tuple[SectionMetrics, ...]
    issues: tuple[MetricIssue, ...]
    source: TemplateHeaderCatalog

    @property
    def requests(self):
        return tuple(r for s in self.sections for r in s.requests)


def _matrix_role(kind, raw):
    groups = _HED if kind is SectionKind.HEDONICS else _JAR
    n = next((i for i,g in enumerate(groups) if _norm(raw) in g), None)
    if n is None: return None
    if kind is SectionKind.HEDONICS:
        return ((Metric.PERCENTAGE, None, 'TOP_BOX'), (Metric.PERCENTAGE, ResponseKind.NET, 'TOP_2_BOX'),
                (Metric.MEAN, ResponseKind.NONE, 'MEAN'))[n]
    return (Metric.PERCENTAGE, ResponseKind.CATEGORY if n == 1 else ResponseKind.NET,
            ('JAR_UPPER','JAR_MIDPOINT','JAR_LOWER')[n])


def _codes(raw):
    # Record printed claims only; never infer membership from scale direction.
    m = re.search(r'\(([0-9]+)(?:\s*[-–]\s*([0-9]+))?\)\s*$', raw)
    return tuple(x for x in m.groups() if x is not None) if m else ()


def _extract(section, qs, hs, sheet):
    issues, requests = [], []
    def issue(code, loc=None, semantic=False):
        issues.append(MetricIssue(code, section.section_id, loc, semantic))
    anchor, label_col = _coordinate(section.table_location.coordinate)
    matrix = section.kind in _MATRIX
    def cell(row,col): return sheet.cell_at(f'{get_column_letter(col)}{row}')
    def text(row,col):
        s=cell(row,col).snapshot
        return s.raw if s.state is CellState.TEXT else None
    # Locate a single explicit percentage header after the column headers and before data.
    labels = []
    positions = tuple((_coordinate(c.snapshot.location.coordinate), c.snapshot) for c in sheet.cells.values())
    for r in sorted({r for (r, col), _ in positions if col == label_col}):
        if anchor+3 < r <= section.bounds.max_row:
            raw=text(r,label_col)
            if raw is not None and _norm(raw)!=_FOOTER:
                labels.append((r,raw))
            elif raw is None and cell(r,label_col).snapshot.state is not CellState.BLANK:
                issue('NON_TEXT_METRIC_LABEL',cell(r,label_col).snapshot.location)
    bases=[r for r,raw in labels if _norm(raw)=='all respondents']
    data_start = qs.questions[0].row if matrix else next((r for r,raw in labels if _norm(raw)!='all respondents'),section.bounds.max_row)
    leaf_columns = {c.column for c in hs.columns}
    unit_rows = sorted({r for (r,col), snap in positions if anchor+3 < r < data_start
                        and col in leaf_columns and snap.state is CellState.TEXT and snap.raw=='%'})
    unit_row=unit_rows[0] if len(unit_rows)==1 else None
    if unit_row is None: issue('PERCENT_HEADER_UNRESOLVED',section.table_location)
    if len(bases)!=1 or any(r>=data_start for r in bases): issue('ALL_RESPONDENTS_BASE_UNRESOLVED',section.table_location)
    if unit_row is not None and len(bases)==1 and unit_row<=bases[0]: issue('PERCENT_HEADER_ORDER_CONFLICT',section.table_location)
    issue('BASE_WEIGHTING_AND_ELIGIBILITY_REQUIRED',section.table_location,True)
    if section.kind is SectionKind.PREFERENCE:
        issue('SHARED_PREFERENCE_BASE_DEFINITION_REQUIRED',section.table_location,True)
    else:
        issue('SCALE_AND_RESPONSE_DEFINITIONS_REQUIRED',section.table_location,True)
    issue('STORAGE_UNIT_DEFINITION_REQUIRED',section.table_location,True)

    def add(row, c, label_row, raw, metric, kind, role, response=None, q=None, head=None, codes=()):
        label=cell(label_row,label_col).snapshot
        physical=cell(row,c.column)
        snap=physical.snapshot
        unit=cell(unit_row,c.column).snapshot if unit_row is not None else None
        raw_unit=unit.raw if unit and unit.state is CellState.TEXT else None
        if metric is Metric.PERCENTAGE and (raw_unit!='%' or unit.hidden is not False or unit.merged is not False):
            issue('PERCENT_COLUMN_EVIDENCE_UNRESOLVED',snap.location)
        if label.hidden is not False or label.state is not CellState.TEXT:
            issue('METRIC_LABEL_HIDDEN_OR_INVALID',label.location)
        # Physical protection and write eligibility belong to TG-04.7/8. Format is
        # structural corroboration only, never evidence of unweighted count or % storage.
        fmt=snap.number_format or ''
        integer=metric in (Metric.BASE, Metric.FREQUENCY)
        valid_fmt=bool((_FORMAT_INTEGER if integer else _FORMAT_DECIMAL).fullmatch(fmt))
        if metric is not Metric.PERCENTAGE and '%' in fmt: valid_fmt=False
        if not physical.explicit or not valid_fmt or physical.merge_role!='NONE':
            issue('STATISTICAL_LAYOUT_EVIDENCE_UNRESOLVED',snap.location)
        if snap.state not in (CellState.BLANK,CellState.NUMBER,CellState.FORMULA):
            issue('UNEXPECTED_STATISTICAL_CELL_CONTENT',snap.location)
        if snap.hidden is not False: issue('STATISTICAL_ROW_HIDDEN_OR_UNRESOLVED',snap.location)
        requested_unit=Unit.PERCENT if metric is Metric.PERCENTAGE else Unit.UNKNOWN if integer else Unit.SCALE_POINT
        requests.append(MetricRequest(section.section_id,q.occurrence_id if q else None,q.question_id if q else None,
            c.panel_id,c.product_code,row,c.column,metric,kind,response,role,requested_unit,label.location,raw,
            head.location if head else None,head.raw if head else None,unit.location if unit else None,raw_unit,
            snap.number_format,codes))

    if matrix:
        for context in qs.context_labels:
            r,_=_coordinate(context.location.coordinate)
            for c in hs.columns:
                add(r,c,r,context.raw,Metric.BASE,ResponseKind.NONE,'BASE_CONTEXT')
        for q in qs.questions:
            if unit_row is not None and q.row<=unit_row: issue('QUESTION_BEFORE_PERCENT_HEADER',q.location)
            for c in hs.columns:
                head=c.metric_header
                role=_matrix_role(section.kind,head.raw) if head else None
                if role is None:
                    issue('MATRIX_METRIC_UNRESOLVED',q.location); continue
                metric,kind,requested=role
                add(q.row,c,q.row,q.raw_label,metric,kind,requested,head.raw if metric is Metric.PERCENTAGE else None,q,head,_codes(head.raw))
        if section.kind is SectionKind.HEDONICS:
            issue('TOP_BOX_CATEGORY_OR_NET_REQUIRED',section.table_location,True)
            if any(r.metric is Metric.MEAN and r.raw_unit_header=='%' for r in requests):
                issue('GENERIC_PERCENT_HEADER_ON_MEAN',section.table_location,True)
        else:
            issue('QUESTION_SPECIFIC_JAR_SEMANTICS_REQUIRED',section.table_location,True)
        if any(_norm(c.raw).startswith('total who ') for c in qs.context_labels):
            issue('CONDITIONAL_BASE_ASSOCIATION_REQUIRED',section.table_location,True)
    else:
        q=qs.questions[0]
        vocabulary=_CATEGORIES[section.kind]
        seen=Counter()
        for index,(r,raw) in enumerate(labels):
            n=_norm(raw); loc=cell(r,label_col).snapshot.location
            next_row=labels[index+1][0] if index+1<len(labels) else section.bounds.max_row
            if n=='all respondents':
                for c in hs.columns: add(r,c,r,raw,Metric.BASE,ResponseKind.NONE,'BASE_CONTEXT',q=q)
                continue
            if unit_row is not None and r<=unit_row: issue('METRIC_BEFORE_PERCENT_HEADER',loc)
            if section.kind is not SectionKind.PREFERENCE and n in _STATS:
                seen[_STATS[n].value]+=1
                for c in hs.columns: add(r,c,r,raw,_STATS[n],ResponseKind.NONE,_STATS[n].value,q=q)
                continue
            # Aliases are explicit; do not use approximate matches or positional response IDs.
            key=n
            if section.kind is SectionKind.PURCHASE_INTENTION and 'i '+n in vocabulary: key='i '+n
            role=_NETS.get(n) if section.kind is not SectionKind.PREFERENCE else None
            if key in vocabulary or role:
                kind=ResponseKind.NET if role else ResponseKind.CATEGORY
                seen[role or key]+=1
                if r+1>=next_row or cell(r+1,label_col).snapshot.state is not CellState.BLANK:
                    issue('PAIRED_PERCENT_ROW_UNRESOLVED',loc); continue
                for c in hs.columns:
                    add(r,c,r,raw,Metric.FREQUENCY,kind,role or 'CATEGORY',raw,q)
                    add(r+1,c,r,raw,Metric.PERCENTAGE,kind,role or 'CATEGORY',raw,q)
            else: issue('UNSUPPORTED_DISTRIBUTION_LABEL',loc)
        for key,count in seen.items():
            if count>1: issue('DUPLICATE_DISTRIBUTION_ROLE',section.table_location)
        if any(not seen[k] for k in vocabulary):
            issue('CATEGORY_INVENTORY_REQUIRES_REVIEW',section.table_location,True)
        if section.kind is not SectionKind.PREFERENCE and any(not seen[k] for k in ('TOP_2_BOX','BOTTOM_2_BOX','MEAN','STANDARD_DEVIATION','STANDARD_ERROR')):
            issue('DISTRIBUTION_SUMMARY_INCOMPLETE',section.table_location,True)
        issue('SOURCE_CATEGORY_AND_NET_MAPPING_REQUIRED',section.table_location,True)
    if not requests: issue('NO_METRIC_REQUESTS',section.table_location)
    if len({(r.row,r.column) for r in requests})!=len(requests): issue('DUPLICATE_PHYSICAL_METRIC_ROLE',section.table_location)
    status=ValidationState.REVIEW_REQUIRED if any(not i.semantic_only for i in issues) else ValidationState.PASS
    return SectionMetrics(section.section_id,section.kind,status,ValidationState.REVIEW_REQUIRED,tuple(requests),tuple(issues))


def extract_template_metrics(catalog: TemplateHeaderCatalog) -> TemplateMetricCatalog:
    """Identify supported requested metrics; reporting semantics remain under review."""
    if not isinstance(catalog,TemplateHeaderCatalog) or catalog.status is not ValidationState.PASS:
        raise ValueError('Accepted header catalog required')
    if catalog != extract_template_headers(catalog.source):
        raise ValueError('Header catalog differs from inspected evidence')
    questions={q.section_id:q for q in catalog.source.sections}
    sections={s.section_id:s for s in catalog.source.source.sections}
    sheets={s.name:s for s in catalog.source.source.inspection.sheets}
    result=tuple(_extract(sections[h.section_id],questions[h.section_id],h,sheets[h.worksheet]) for h in catalog.sections)
    issues=tuple(i for s in result for i in s.issues)
    return TemplateMetricCatalog(catalog.workbook_id,ValidationState.REVIEW_REQUIRED if any(s.status is not ValidationState.PASS for s in result) else ValidationState.PASS,
        ValidationState.REVIEW_REQUIRED,catalog.preservation_status,result,issues,catalog)
