"""Read-only project, panel and product identity assessment, not statistical matching."""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from .contracts import SourceLocation, SubjectKind, ValidationState
from .destination_contracts import ValueKind, CellState
from .identity_extraction import IdentityEvidence, PanelIdentity, _project_key, product_identifier
from .input_validation import DEFAULT_LIMITS, InputLimits, InputRole, WorkbookInput, verify_fingerprint
from .panel_parser import PanelBatchResult
from .source_index import SourceIndex, build_source_index
from .template_header_extraction import TemplateColumn
from .template_inspection import _coordinate
from .template_parser import TemplateParseResult, _validate_integrity
from .template_significance_inventory import inventory_template_significance

PASS, REVIEW, FAILED = ValidationState.PASS, ValidationState.REVIEW_REQUIRED, ValidationState.FAILED


def _name(raw: str) -> str:
    return ' '.join(raw.split()).casefold()


@dataclass(frozen=True, slots=True)
class ProjectTitle:
    location: SourceLocation
    raw: str
    project_key: str
    hidden: bool | None


@dataclass(frozen=True, slots=True)
class ProjectAssessment:
    worksheet: str
    source_project_id: str
    titles: tuple[ProjectTitle, ...]
    status: ValidationState
    diagnostics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProductEvidence:
    workbook_id: str
    panel_id: str
    code: str
    names: tuple[str, ...]
    observations: tuple[IdentityEvidence, ...]
    indexed_product: bool


@dataclass(frozen=True, slots=True)
class ColumnEquivalence:
    worksheet: str
    header: TemplateColumn
    project: ProjectAssessment
    source_panel: PanelIdentity | None
    source_product: ProductEvidence | None
    panel_id_status: ValidationState
    product_code_status: ValidationState
    product_name_status: ValidationState
    diagnostics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DestinationIdentity:
    destination_id: str
    column: ColumnEquivalence
    subject_status: ValidationState
    status: ValidationState
    diagnostics: tuple[str, ...]

    @property
    def write_authorized(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class IdentityEquivalence:
    source_index: SourceIndex
    template: TemplateParseResult
    projects: tuple[ProjectAssessment, ...]
    products: tuple[ProductEvidence, ...]
    columns: tuple[ColumnEquivalence, ...]
    destinations: tuple[DestinationIdentity, ...]

    @property
    def status(self) -> ValidationState:
        return REVIEW

    @property
    def write_authorized(self) -> bool:
        return False


def _assess_project(sheet, worksheet_sections, project_id):
    """Supported layout: single standalone title above first section, optional JH tag."""
    first = min(s.bounds.min_row for s in worksheet_sections.sections)
    unassigned = set(worksheet_sections.unassigned_occupied_rows)
    titles = []
    extra = False
    for cell in sheet.cells.values():
        snap = cell.snapshot
        row, _ = _coordinate(snap.location.coordinate)
        if row not in unassigned or snap.state is CellState.BLANK:
            continue
        if row >= first or snap.state is not CellState.TEXT or not isinstance(snap.raw, str):
            extra = True
            continue
        raw = snap.raw.strip()
        if raw == 'JH':
            continue
        if raw.casefold().startswith('project:'):
            raw = raw[len('project:'):].strip()
        titles.append(ProjectTitle(snap.location, snap.raw, _project_key(raw), snap.hidden))
    titles.sort(key=lambda t: _coordinate(t.location.coordinate))
    visible = [t for t in titles if t.hidden is False]
    if len(visible) != 1:
        return ProjectAssessment(sheet.name, project_id, tuple(titles), REVIEW, ('PROJECT_TITLE_MISSING_OR_AMBIGUOUS',))
    if visible[0].project_key != project_id:
        return ProjectAssessment(sheet.name, project_id, tuple(titles), FAILED, ('PROJECT_TITLE_MISMATCH',))
    if any(t.hidden is not False and t.project_key != project_id for t in titles):
        return ProjectAssessment(sheet.name, project_id, tuple(titles), REVIEW, ('HIDDEN_OR_UNCERTAIN_PROJECT_TITLE_CONFLICT',))
    if extra:
        return ProjectAssessment(sheet.name, project_id, tuple(titles), REVIEW, ('UNASSIGNED_PROJECT_CONTEXT',))
    return ProjectAssessment(sheet.name, project_id, tuple(titles), PASS, ())


def _worst(*states):
    return FAILED if FAILED in states else REVIEW if any(s is not PASS for s in states) else PASS


def assess_identity_equivalence(template_item: WorkbookInput, template: TemplateParseResult,
                                panel_items: tuple[WorkbookInput, ...], batch: PanelBatchResult,
                                limits: InputLimits = DEFAULT_LIMITS) -> IdentityEquivalence:
    """Trusted in-process catalogs only; panel number is not population proof.

    Build verified source index once. Retain exact evidence for each destination.
    No source-statistic selection, inferred aliases, or write authorization.
    """
    manifest, inventory = template.manifest, template.inventory
    if (template_item.role is not InputRole.TEMPLATE or manifest is None or inventory is None
            or template.extraction_status is not PASS or not template.fingerprint_verified
            or manifest.role is not InputRole.TEMPLATE or inventory.status is not PASS):
        raise ValueError('TEMPLATE_NOT_ACCEPTED')
    verify_fingerprint(template_item, manifest, limits)
    if inventory_template_significance(inventory.source) != inventory:
        raise ValueError('TEMPLATE_EVIDENCE_MISMATCH')
    _validate_integrity(manifest, inventory)
    index = build_source_index(panel_items, batch, limits)
    panels = {}
    observations = defaultdict(dict)
    names = defaultdict(set)
    indexed_products = {(e.key[0], e.scope.panel_id, e.scope.subject_id) for e in index.entries.values()
                        if e.scope.subject_kind is SubjectKind.PRODUCT}
    for p in index.panels:
        ident = p.identities
        if ident is None or ident.panel is None or p.manifest is None:
            raise ValueError('PANEL_IDENTITY_MISSING')
        panel = ident.panel
        if panel.panel_id in panels:
            raise ValueError('DUPLICATE_PANEL_IDENTITY')
        panels[panel.panel_id] = panel
        for table in ident.tables:
            for column in table.columns:
                if column.product_code is None:
                    continue
                if (not isinstance(column.raw_label, str) or column.product_name is None
                        or product_identifier(column.raw_label) != (column.product_code, column.product_name)
                        or column.location.workbook_id != p.manifest.sha256):
                    raise ValueError('PRODUCT_EVIDENCE_MISMATCH')
                key = (p.manifest.sha256, panel.panel_id, column.product_code)
                evidence = IdentityEvidence(column.location, column.raw_label)
                old = observations[key].get(column.location)
                if old is not None and old != evidence:
                    raise ValueError('PRODUCT_LOCATION_CONFLICT')
                observations[key][column.location] = evidence
                names[key].add(_name(column.product_name))
    project_ids = {p.project_id for p in panels.values()}
    if len(project_ids) != 1:
        raise ValueError('SOURCE_PROJECT_CONFLICT')
    project_id = next(iter(project_ids))
    products = tuple(ProductEvidence(*key, tuple(sorted(names[key])),
        tuple(sorted(obs.values(), key=lambda x:(x.location.worksheet, x.location.coordinate))),
        key in indexed_products) for key, obs in sorted(observations.items()))
    by_product = {(p.panel_id,p.code):p for p in products}
    if len(by_product) != len(products):
        raise ValueError('PRODUCT_PANEL_COLLISION')
    dcat = inventory.source.source
    headers = dcat.source.source
    sections = headers.source.source
    sheets = {s.name:s for s in inventory.inspection.sheets}
    projects = tuple(_assess_project(sheets[w.worksheet],w,project_id)
                     for w in sections.worksheets if w.sections)
    by_project = {p.worksheet:p for p in projects}
    by_column = {}
    for sec in headers.sections:
        for h in sec.columns:
            panel = panels.get(h.panel_id)
            prod = by_product.get((h.panel_id,h.product_code))
            panel_state = PASS if panel is not None else REVIEW
            code_state = PASS if prod is not None and prod.indexed_product else REVIEW
            name_state = REVIEW
            diagnostics = []
            if panel_state is not PASS:
                diagnostics.append('PANEL_ID_NOT_FOUND')
            if code_state is not PASS:
                diagnostics.append('PRODUCT_CODE_NOT_FOUND_IN_PANEL')
            elif prod is not None and len(prod.names) != 1:
                diagnostics.append('SOURCE_PRODUCT_NAME_CONFLICT')
            elif prod is not None and h.product_name is not None and _name(h.product_name) in prod.names:
                name_state = PASS
            else:
                diagnostics.append('PRODUCT_NAME_EQUIVALENCE_REQUIRED')
            key = (h.section_id,h.column)
            if key in by_column:
                raise ValueError('DUPLICATE_COLUMN_IDENTITY')
            by_column[key] = ColumnEquivalence(sec.worksheet,h,by_project[sec.worksheet],panel,prod,
                                               panel_state,code_state,name_state,tuple(diagnostics))
    numeric = {d.record.destination_id:d for d in dcat.destinations}
    outcomes = []
    for r in inventory.canonical.records:
        parent = r.associated_destination_id if r.value_kind is ValueKind.SIGNIFICANCE else r.destination_id
        if parent not in numeric:
            raise ValueError('DESTINATION_IDENTITY_LINK_MISSING')
        d = numeric[parent]
        col = by_column[(d.section_id,d.header.column)]
        if d.header != col.header or r.scope.panel_id != col.header.panel_id:
            raise ValueError('DESTINATION_HEADER_MISMATCH')
        subject = REVIEW
        diagnostics = list(col.project.diagnostics + col.diagnostics)
        if r.scope.subject_kind is SubjectKind.PRODUCT and r.scope.subject_id == col.header.product_code:
            subject = _worst(col.product_code_status,col.product_name_status)
        elif r.scope.subject_kind is None and r.scope.subject_id is None:
            diagnostics.append('SHARED_SUBJECT_DEFINITION_REQUIRED')
        else:
            raise ValueError('DESTINATION_SUBJECT_MISMATCH')
        status = _worst(col.project.status,col.panel_id_status,col.product_code_status,col.product_name_status,subject)
        outcomes.append(DestinationIdentity(r.destination_id,col,subject,status,tuple(diagnostics)))
    if len({d.destination_id for d in outcomes}) != len(inventory.canonical.records):
        raise ValueError('DESTINATION_COVERAGE_MISMATCH')
    verify_fingerprint(template_item,manifest,limits)
    for item,p in zip(panel_items,batch.panels):
        if p.manifest is None:
            raise ValueError('PANEL_MANIFEST_MISSING')
        verify_fingerprint(item,p.manifest,limits)
    return IdentityEquivalence(index,template,projects,products,tuple(by_column.values()),tuple(outcomes))
