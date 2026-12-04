"""Extract explicit template panel/product column evidence; no mapping or writes."""
from __future__ import annotations
from dataclasses import dataclass, replace
from collections import defaultdict, Counter
import re
from openpyxl.utils.cell import get_column_letter
from .contracts import SourceLocation, ValidationState
from .destination_contracts import CellState, SectionKind
from .question_identification import QuestionCatalog, identify_questions
from .section_identification import _norm, _HED, _JAR
from .template_inspection import CellRange, _coordinate

_PANEL = re.compile(r'PANEL\s+([1-9][0-9]*)(?:\s*:\s*(\S.*))?', re.I | re.ASCII)
_PRODUCT = re.compile(r'(.+?)\s*\(\s*(?:CODE\s+([A-Za-z0-9][A-Za-z0-9_-]*)|CODE\s*([0-9]+)|([0-9]+))\s*\)', re.I | re.ASCII)
_EXTRA_CODE = re.compile(r'\(\s*(?:code\b|code[0-9]|[0-9]+\s*\))', re.I | re.ASCII)
_MARKER = re.compile(r'\([A-Za-z]+\)', re.ASCII)
_MATRIX = (SectionKind.HEDONICS, SectionKind.JUST_RIGHT)


def parse_panel_label(raw: str) -> tuple[str, str | None] | None:
    m = _PANEL.fullmatch(raw.strip()) if isinstance(raw, str) else None
    return (m[1], m[2].strip() if m[2] else None) if m else None


def parse_product_label(raw: str) -> tuple[str, str] | None:
    m = _PRODUCT.fullmatch(raw.strip()) if isinstance(raw, str) else None
    if not m or not m[1].strip() or m[1].lstrip().startswith('=') or _EXTRA_CODE.search(m[1]):
        return None
    return next(x for x in m.groups()[1:] if x is not None), m[1].strip()


@dataclass(frozen=True, slots=True)
class HeaderEvidence:
    role: str
    location: SourceLocation
    raw: str
    span: CellRange


@dataclass(frozen=True, slots=True)
class HeaderIssue:
    code: str
    section_id: str
    location: SourceLocation | None = None
    column: int | None = None


@dataclass(frozen=True, slots=True)
class TemplateColumn:
    section_id: str
    section_kind: SectionKind
    column: int
    panel_id: str | None
    panel_label: str | None
    product_code: str | None
    product_name: str | None
    evidence: tuple[HeaderEvidence, ...]
    hidden: bool | None
    status: ValidationState

    @property
    def metric_header(self):
        return next((x for x in self.evidence if x.role == 'METRIC'), None)

    @property
    def comparison_header(self):
        return next((x for x in self.evidence if x.role == 'COMPARISON'), None)


@dataclass(frozen=True, slots=True)
class SectionHeaders:
    section_id: str
    section_kind: SectionKind
    worksheet: str
    status: ValidationState
    columns: tuple[TemplateColumn, ...]
    issues: tuple[HeaderIssue, ...]


@dataclass(frozen=True, slots=True)
class TemplateHeaderCatalog:
    workbook_id: str
    status: ValidationState
    preservation_status: ValidationState
    sections: tuple[SectionHeaders, ...]
    issues: tuple[HeaderIssue, ...]
    source: QuestionCatalog

    @property
    def columns(self):
        return tuple(c for s in self.sections for c in s.columns)


def _extract(section, questions, sheet):
    issues, columns = [], []
    def issue(code, location=None, col=None):
        issues.append(HeaderIssue(code, section.section_id, location, col))
    anchor, label_col = _coordinate(section.table_location.coordinate)
    start, end = label_col + 1, section.bounds.max_col
    matrix = section.kind in _MATRIX
    # Supported layouts are anchored to the actual table label, not absolute rows.
    panel_row = anchor if matrix else anchor + 1
    product_row = anchor + 1 if section.kind is SectionKind.JUST_RIGHT else anchor + 2
    metric_row = anchor + 1 if section.kind is SectionKind.HEDONICS else anchor + 2
    leaf_row = anchor + 2
    if start > end or leaf_row >= section.bounds.max_row or (matrix and any(q.row <= leaf_row for q in questions.questions)):
        issue('HEADER_LAYOUT_UNRESOLVED', section.table_location)
        return SectionHeaders(section.section_id, section.kind, section.worksheet, ValidationState.REVIEW_REQUIRED, (), tuple(issues))

    # Only explicit single cells or explicit horizontal merges are evidence. No fill-forward.
    def read(role, row, col, optional=False):
        coord = f'{get_column_letter(col)}{row}'
        physical = sheet.cell_at(coord)
        if physical.snapshot.hidden is not False:
            issue('HEADER_CELL_HIDDEN_OR_UNRESOLVED', physical.snapshot.location, col)
        span = next((m for m in sheet.merges if m.contains(row, col)), CellRange(row,col,row,col))
        if span.min_row != row or span.max_row != row or span.min_col < start or span.max_col > end:
            issue('HEADER_SPAN_OUTSIDE_ROLE', physical.snapshot.location, col)
            return None
        snap = sheet.cell_at(f'{get_column_letter(span.min_col)}{row}').snapshot
        if snap.hidden is not False:
            issue('HEADER_ANCHOR_HIDDEN_OR_UNRESOLVED', snap.location, col)
        if snap.state is not CellState.TEXT or not isinstance(snap.raw, str) or not snap.raw.strip():
            if not optional or snap.state is not CellState.BLANK:
                issue('MISSING_OR_INVALID_' + role + '_HEADER', snap.location, col)
            return None
        return HeaderEvidence(role, snap.location, snap.raw, span)

    def contained(child, parent, col):
        if child and parent and not (parent.span.min_col <= child.span.min_col <= child.span.max_col <= parent.span.max_col):
            issue('HEADER_SPAN_CROSSES_PARENT', child.location, col)

    for col in range(start,end+1):
        before = len(issues)
        banner = None if matrix else read('BANNER', anchor, col)
        panel = read('PANEL', panel_row, col)
        product = read('PRODUCT', product_row, col)
        metric = read('METRIC', metric_row, col) if matrix else None
        if banner and _norm(banner.raw) != 'product tried':
            issue('UNSUPPORTED_BANNER_HEADER', banner.location, col)
        pid = parse_panel_label(panel.raw) if panel else None
        prod = parse_product_label(product.raw) if product else None
        if panel and not pid:
            issue('PANEL_IDENTIFIER_UNRESOLVED', panel.location, col)
        if product and not prod:
            issue('PRODUCT_IDENTIFIER_UNRESOLVED', product.location, col)
        groups = _HED if section.kind is SectionKind.HEDONICS else _JAR
        if metric and not any(_norm(metric.raw) in group for group in groups):
            issue('UNSUPPORTED_METRIC_HEADER', metric.location, col)
        if section.kind is SectionKind.HEDONICS:
            path = (panel,metric,product)
        elif section.kind is SectionKind.JUST_RIGHT:
            path = (panel,product,metric)
        else:
            path = (banner,panel,product)
        for parent,child in zip(path,path[1:]):
            contained(child,parent,col)
        # A leaf describes exactly one statistical column. Never replicate an
        # ambiguous merged product/metric leaf into multiple columns.
        leaf = path[-1]
        if leaf and leaf.span.min_col != leaf.span.max_col:
            issue('MERGED_STATISTICAL_LEAF', leaf.location, col)
        # Comparison labels are only raw evidence, not mapped significance targets.
        comparison = None
        comparison_row = leaf_row + 1
        if comparison_row < section.bounds.max_row and (not matrix or all(q.row > comparison_row for q in questions.questions)):
            cell = sheet.cell_at(f'{get_column_letter(col)}{comparison_row}')
            snap = cell.snapshot
            if snap.state is CellState.TEXT and _MARKER.fullmatch(snap.raw.strip()):
                comparison = read('COMPARISON',comparison_row,col)
                contained(comparison,panel,col)
        evidence = tuple(x for x in (*path,comparison) if x is not None)
        hidden = sheet.cell_at(f'{get_column_letter(col)}{leaf_row}').snapshot.hidden
        columns.append(TemplateColumn(section.section_id,section.kind,col,
            pid[0] if pid else None,pid[1] if pid else None,
            prod[0] if prod else None,prod[1] if prod else None,evidence,hidden,
            ValidationState.REVIEW_REQUIRED if len(issues)>before else ValidationState.PASS))

    # Detect conflicting identities, disjoint panel anchors, duplicate leaf roles,
    # or incomplete repeated metric/product groups. Do not infer a missing member.
    panel_anchors, product_names, panel_cols = defaultdict(set), defaultdict(set), defaultdict(list)
    for c in columns:
        if c.panel_id is not None:
            panel_anchors[c.panel_id].update(x.location for x in c.evidence if x.role=='PANEL')
            panel_cols[c.panel_id].append(c)
        if c.product_code is not None:
            product_names[c.product_code].add(' '.join(c.product_name.split()).casefold())
    for c in columns:
        loc = next((x.location for x in c.evidence if x.role=='PRODUCT'),None)
        if c.panel_id and len(panel_anchors[c.panel_id]) != 1:
            issue('REPEATED_PANEL_ANCHOR',loc,c.column)
        if c.product_code and len(product_names[c.product_code]) != 1:
            issue('CONFLICTING_PRODUCT_LABEL',loc,c.column)
    for pid, group in panel_cols.items():
        keys = Counter((c.product_code, _norm(c.metric_header.raw) if c.metric_header else None) for c in group)
        for c in group:
            key = (c.product_code,_norm(c.metric_header.raw) if c.metric_header else None)
            if c.product_code is not None and keys[key]>1:
                issue('DUPLICATE_PANEL_PRODUCT_ROLE',None,c.column)
        if matrix:
            # The three role groups are structural validation only; metric
            # semantics, units and response codes are deferred to TG-04.6.
            roles = _HED if section.kind is SectionKind.HEDONICS else _JAR
            by_product = defaultdict(list)
            for c in group:
                if c.product_code and c.metric_header:
                    by_product[c.product_code].extend(i for i,g in enumerate(roles) if _norm(c.metric_header.raw) in g)
            for c in group:
                if c.product_code and sorted(by_product[c.product_code]) != list(range(len(roles))):
                    issue('INCOMPLETE_OR_DUPLICATE_METRIC_GROUP',None,c.column)
    bad = {i.column for i in issues}
    columns = [replace(c,status=ValidationState.REVIEW_REQUIRED) if c.column in bad else c for c in columns]
    return SectionHeaders(section.section_id,section.kind,section.worksheet,
        ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,tuple(columns),tuple(issues))


def extract_template_headers(catalog: QuestionCatalog) -> TemplateHeaderCatalog:
    """Return column identities from an accepted question catalog; never authorize writes."""
    if not isinstance(catalog,QuestionCatalog) or catalog.status is not ValidationState.PASS:
        raise ValueError('Accepted question catalog required')
    if catalog != identify_questions(catalog.source):
        raise ValueError('Question catalog differs from inspected evidence')
    sections = {s.section_id:s for s in catalog.source.sections}
    sheets = {s.name:s for s in catalog.source.inspection.sheets}
    results = tuple(_extract(sections[q.section_id],q,sheets[q.worksheet]) for q in catalog.sections)
    issues = tuple(i for s in results for i in s.issues)
    return TemplateHeaderCatalog(catalog.workbook_id,ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,
        catalog.preservation_status,results,issues,catalog)
