"""Read-only template orchestration. Extraction PASS is not reporting approval."""
from __future__ import annotations
from dataclasses import dataclass
from time import perf_counter
from .contracts import Metric, ValidationState
from .destination_contracts import DestinationCatalog, Eligibility, ValueKind
from .input_validation import (DEFAULT_LIMITS, InputLimits, InputRole,
    InputValidationError, WorkbookInput, WorkbookManifest, inspect_workbook,
    verify_fingerprint)
from .panel_parser import ParserIssue, StageReport
from .template_inspection import inspect_template
from .section_identification import identify_sections
from .question_identification import identify_questions
from .template_header_extraction import extract_template_headers
from .template_metric_extraction import extract_template_metrics
from .destination_identification import identify_destinations
from .destination_protection import assess_destination_protection
from .template_significance_inventory import inventory_template_significance, SignificanceInventory

PASS = ValidationState.PASS
REVIEW = ValidationState.REVIEW_REQUIRED
FAILED = ValidationState.FAILED
NOT_VALIDATED = ValidationState.NOT_VALIDATED
_ORDER = {PASS: 0, NOT_VALIDATED: 1, REVIEW: 2, FAILED: 3}


def _worst(*states):
    return max(states, key=_ORDER.__getitem__)


@dataclass(frozen=True, slots=True)
class TemplateParseResult:
    manifest: WorkbookManifest | None
    inventory: SignificanceInventory | None
    extraction_status: ValidationState
    status: ValidationState
    semantic_status: ValidationState
    coverage_status: ValidationState
    preservation_status: ValidationState
    stages: tuple[StageReport, ...]
    issues: tuple[ParserIssue, ...]
    fingerprint_verified: bool
    seconds: float

    @property
    def catalog(self) -> DestinationCatalog | None:
        return self.inventory.canonical if self.inventory is not None else None

    @property
    def write_authorized(self):
        return False


def _diagnostic(stage, issue):
    # Preserve code and location, not arbitrary exception text or research labels.
    loc = getattr(issue, 'location', None)
    return ParserIssue(stage, issue.code, 'Template evidence requires assessment.',
        getattr(loc, 'worksheet', None) or getattr(issue, 'worksheet', None),
        getattr(loc, 'coordinate', None) or getattr(issue, 'coordinate', None))


def _validate_integrity(manifest, inventory):
    """Cross-catalog consistency; independent raw XML audit is in the validator."""
    cat = inventory.canonical
    numerical = inventory.source.source.records
    markers = inventory.marker_records
    if (inventory.workbook_id != manifest.file_id or cat.workbook_id != manifest.file_id
            or cat.workbook_sha256 != manifest.sha256 or inventory.inspection.manifest != manifest
            or not inventory.inspection.fingerprint_verified or not numerical
            or cat.records != (*numerical, *markers)):
        raise ValueError('Catalog integrity mismatch')
    by_id = {r.destination_id: r for r in cat.records}
    fmt = {f.destination_id: f for f in inventory.formatting}
    assessed = {a.destination_id: a for a in inventory.source.assessments}
    nums = {r.destination_id: r for r in numerical}
    if (len(by_id) != len(cat.records) or len(fmt) != len(inventory.formatting)
            or set(fmt) != set(by_id) or len(assessed) != len(inventory.source.assessments)
            or set(assessed) != set(nums)):
        raise ValueError('Incomplete or duplicate association')
    if any(r.eligibility is Eligibility.CANDIDATE for r in cat.records):
        raise ValueError('Unexpected candidate in extraction-only catalog')
    sheets = {s.name:s for s in inventory.inspection.sheets}
    for key, r in by_id.items():
        f = fmt[key]
        if (f.physical.snapshot != r.cell or not f.physical.explicit
                or sheets[r.cell.location.worksheet].cell_at(r.cell.location.coordinate) != f.physical):
            raise ValueError('Physical snapshot mismatch')
        if (f.style is None or f.style.style_id != r.cell.style_id
                or inventory.inspection.styles[f.style.style_id] != f.style):
            raise ValueError('Style evidence mismatch')
    if any(a.write_authorized or a.physical.snapshot != nums[k].cell for k,a in assessed.items()):
        raise ValueError('Invalid protection association')
    seen = set()
    for slot in inventory.slots:
        key = slot.numerical_destination_id
        if key in seen or key not in nums or slot.write_authorized:
            raise ValueError('Invalid marker association')
        seen.add(key)
        if slot.record is not None and (slot.record.value_kind is not ValueKind.SIGNIFICANCE
                or slot.record.associated_destination_id != key
                or slot.record.comparison_group_id is not None
                or by_id.get(slot.record.destination_id) != slot.record):
            raise ValueError('Invalid marker record')
    expected_slots = {r.destination_id for r in numerical if r.metric in (Metric.PERCENTAGE, Metric.MEAN)}
    if seen != expected_slots:
        raise ValueError('Incomplete marker assessment')


def parse_template(item: WorkbookInput, limits: InputLimits = DEFAULT_LIMITS) -> TemplateParseResult:
    """Fail closed on any non-PASS structural stage; preserve review-only states.

    Stage diagnostics are historical (not additive unique issue counts). The
    derived canonical catalog is authoritative for current destination issues.
    No usable catalog is returned after blocked extraction or fingerprint failure.
    """
    started = perf_counter()
    manifest = inventory = None
    extraction = readiness = PASS
    semantic = coverage = preservation = NOT_VALIDATED
    reports, issues = [], []
    verified = False

    def stage(name, operation):
        nonlocal extraction, readiness, semantic, coverage, preservation
        before = len(issues)
        now = perf_counter()
        result = None
        try:
            result = operation()
            state = getattr(result, 'status', PASS)
            stage_semantic = getattr(result, 'semantic_status', None)
            stage_coverage = getattr(result, 'coverage_status', None)
            stage_preservation = getattr(result, 'preservation_status', None)
            if stage_semantic is not None: semantic = stage_semantic
            if stage_coverage is not None: coverage = stage_coverage
            if stage_preservation is not None: preservation = stage_preservation
            diags = getattr(result, 'issues', None)
            if diags is None:
                diags = getattr(getattr(result, 'canonical', None), 'issues', ())
            issues.extend(_diagnostic(name, i) for i in diags)
            reporting = _worst(state, *(s for s in (stage_semantic, stage_coverage,
                stage_preservation, getattr(getattr(result,'canonical',None),'status',None)) if s is not None))
        except InputValidationError as exc:
            state = reporting = FAILED
            issues.append(ParserIssue(name, exc.code, 'Input validation failed.'))
        except Exception as exc:
            state = reporting = FAILED
            issues.append(ParserIssue(name, 'UNEXPECTED_STAGE_ERROR', f'Unexpected {type(exc).__name__} in {name}.'))
        extraction = _worst(extraction, state)
        readiness = _worst(readiness, reporting)
        reports.append(StageReport(name, state, reporting, perf_counter()-now, len(issues)-before))
        return result

    def preflight():
        if not isinstance(item, WorkbookInput) or item.role is not InputRole.TEMPLATE:
            raise InputValidationError('INVALID_INPUT_ROLE', 'Explicit template input required.')
        return inspect_workbook(item, limits)

    manifest = stage('input_validation', preflight)
    if extraction is PASS:
        inspection = stage('template_inspection', lambda: inspect_template(item, manifest, limits))
    if extraction is PASS:
        sections = stage('section_identification', lambda: identify_sections(inspection))
    if extraction is PASS:
        questions = stage('question_identification', lambda: identify_questions(sections))
    if extraction is PASS:
        headers = stage('template_header_extraction', lambda: extract_template_headers(questions))
    if extraction is PASS:
        metrics = stage('template_metric_extraction', lambda: extract_template_metrics(headers))
    if extraction is PASS:
        destinations = stage('destination_identification', lambda: identify_destinations(metrics))
    if extraction is PASS:
        protection = stage('destination_protection', lambda: assess_destination_protection(destinations))
    if extraction is PASS:
        inventory = stage('template_significance_inventory', lambda: inventory_template_significance(protection))
    if extraction is PASS:
        stage('catalog_integrity', lambda: _validate_integrity(manifest, inventory))
    if manifest is not None:
        stage('fingerprint_verification', lambda: verify_fingerprint(item, manifest, limits))
        verified = reports[-1].extraction_status is PASS
    if extraction is not PASS or not verified:
        inventory = None
    return TemplateParseResult(manifest, inventory, extraction, readiness, semantic, coverage,
        preservation, tuple(reports), tuple(issues), verified, perf_counter()-started)
