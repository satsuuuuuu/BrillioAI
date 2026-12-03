"""Offline panel parser orchestration; extraction is not reporting authorization."""
from __future__ import annotations

from dataclasses import dataclass, replace
from time import perf_counter
from typing import Callable

from .contracts import ValidationState
from .input_validation import (DEFAULT_LIMITS, InputLimits, InputRole,
    InputValidationError, WorkbookInput, WorkbookManifest, inspect_workbook,
    verify_fingerprint)
from .table_discovery import discover_panel_tables
from .identity_extraction import IdentityCatalog, extract_panel_identities, validate_panel_set
from .banner_extraction import extract_banners
from .base_extraction import BaseMetadata, extract_bases
from .statistical_extraction import extract_statistics
from .significance_extraction import ComparisonMetadata, extract_significance
from .record_deduplication import CanonicalCatalog, consolidate_records


@dataclass(frozen=True, slots=True)
class ParserIssue:
    stage: str
    code: str
    message: str
    worksheet: str | None = None
    coordinate: str | None = None


@dataclass(frozen=True, slots=True)
class StageReport:
    stage: str
    extraction_status: ValidationState
    status: ValidationState
    seconds: float
    issue_count: int


@dataclass(frozen=True, slots=True)
class PanelParseResult:
    manifest: WorkbookManifest | None
    identities: IdentityCatalog | None
    catalog: CanonicalCatalog | None
    extraction_status: ValidationState
    status: ValidationState
    stages: tuple[StageReport, ...]
    issues: tuple[ParserIssue, ...]
    fingerprint_verified: bool
    seconds: float


@dataclass(frozen=True, slots=True)
class PanelBatchResult:
    panels: tuple[PanelParseResult, ...]
    extraction_status: ValidationState
    status: ValidationState
    issues: tuple[ParserIssue, ...]
    seconds: float

    @property
    def catalogs(self) -> tuple[CanonicalCatalog, ...]:
        """Withhold publishable extraction catalogs after any batch-level failure.

        Individual panel results are diagnostic evidence only. Even an extraction
        PASS is not permission to write or report any statistic.
        """
        if self.extraction_status is not ValidationState.PASS:
            return ()
        return tuple(p.catalog for p in self.panels if p.catalog is not None)


_ORDER = {ValidationState.PASS: 0, ValidationState.NOT_VALIDATED: 1,
          ValidationState.REVIEW_REQUIRED: 2, ValidationState.FAILED: 3}


def _worst(*states):
    return max(states, key=_ORDER.__getitem__)


def _issue(stage, issue):
    coordinate = getattr(issue, 'coordinate', None)
    if coordinate is None and getattr(issue, 'row', None) is not None:
        coordinate = str(issue.row)
    return ParserIssue(stage, issue.code, issue.message,
                       getattr(issue, 'worksheet', None), coordinate)


def parse_panel(item: WorkbookInput, limits: InputLimits = DEFAULT_LIMITS, *,
                base_metadata: BaseMetadata | None = None,
                comparison_metadata: ComparisonMetadata | None = None) -> PanelParseResult:
    """Run each stage against the same validated fingerprint.

    Reporting-review conditions do not prevent extraction. Any non-PASS extraction
    stage blocks downstream execution; no canonical catalog is returned on failure.
    Final fingerprint verification is attempted even after a blocked stage whenever
    a manifest exists. Exceptions are converted to safe structured diagnostics.
    """
    started = perf_counter()
    manifest = identities = catalog = None
    reports, issues = [], []
    extraction = readiness = ValidationState.PASS
    verified = False

    def stage(name: str, operation: Callable):
        nonlocal extraction, readiness
        before = len(issues)
        now = perf_counter()
        result = None
        try:
            result = operation()
            status = getattr(result, 'status', ValidationState.PASS)
            extracted = getattr(result, 'extraction_status', status)
            issues.extend(_issue(name, i) for i in getattr(result, 'issues', ()))
        except InputValidationError as exc:
            status = extracted = ValidationState.FAILED
            issues.append(ParserIssue(name, exc.code, str(exc)))
        except Exception as exc:
            status = extracted = ValidationState.FAILED
            # Do not expose arbitrary exception text, paths or research data.
            issues.append(ParserIssue(name, 'UNEXPECTED_STAGE_ERROR',
                                      f'Unexpected {type(exc).__name__} in {name}.'))
        extraction = _worst(extraction, extracted)
        readiness = _worst(readiness, status, extracted)
        reports.append(StageReport(name, extracted, status, perf_counter()-now,
                                   len(issues)-before))
        return result

    def preflight():
        if not isinstance(item, WorkbookInput) or item.role is not InputRole.PANEL:
            raise InputValidationError('INVALID_INPUT_ROLES', 'Explicit panel input required.')
        return inspect_workbook(item, limits)

    manifest = stage('input_validation', preflight)
    if extraction is ValidationState.PASS:
        discovery = stage('table_discovery', lambda: discover_panel_tables(item, manifest, limits))
    if extraction is ValidationState.PASS:
        identities = stage('identity_extraction', lambda: extract_panel_identities(item, manifest, discovery, limits))
    if extraction is ValidationState.PASS:
        banners = stage('banner_extraction', lambda: extract_banners(item, manifest, identities, limits))
    if extraction is ValidationState.PASS:
        bases = stage('base_extraction', lambda: extract_bases(item, manifest, banners, limits, metadata=base_metadata))
    if extraction is ValidationState.PASS:
        statistics = stage('statistical_extraction', lambda: extract_statistics(item, manifest, banners, bases, limits))
    if extraction is ValidationState.PASS:
        significance = stage('significance_extraction', lambda: extract_significance(item, manifest, banners, statistics, comparison_metadata, limits))
    if extraction is ValidationState.PASS:
        catalog = stage('record_deduplication', lambda: consolidate_records(bases, statistics, significance))
    if manifest is not None:
        stage('fingerprint_verification', lambda: verify_fingerprint(item, manifest, limits))
        verified = reports[-1].extraction_status is ValidationState.PASS
    if extraction is not ValidationState.PASS or not verified:
        catalog = None
    return PanelParseResult(manifest, identities, catalog, extraction, readiness,
                            tuple(reports), tuple(issues), verified, perf_counter()-started)


def parse_panels(items: tuple[WorkbookInput, ...], limits: InputLimits = DEFAULT_LIMITS) -> PanelBatchResult:
    """Sequential panel-only batch validation, with no cross-panel consolidation.

    The run-level template/input manifest remains a separate responsibility.
    Batch results are held in memory; use bounded input sets. No output is written.
    Metadata-aware single panel parsing is available through parse_panel.
    """
    started = perf_counter()
    panels, issues = [], []
    extraction = readiness = ValidationState.PASS
    if not items or len(items) > limits.max_inputs:
        issues.append(ParserIssue('panel_set', 'INPUT_LIMIT', 'Panel count outside configured limits.'))
        extraction = readiness = ValidationState.FAILED
    else:
        seen = set()
        for item in items:
            result = parse_panel(item, limits)
            panels.append(result)
            extraction = _worst(extraction, result.extraction_status)
            readiness = _worst(readiness, result.status)
            if result.manifest is not None:
                fingerprint = result.manifest.sha256
                if fingerprint in seen:
                    issues.append(ParserIssue('panel_set', 'DUPLICATE_CONTENT', 'Duplicate panel workbook content.'))
                    extraction = _worst(extraction, ValidationState.REVIEW_REQUIRED)
                seen.add(fingerprint)
            if extraction is not ValidationState.PASS:
                break
        if extraction is ValidationState.PASS:
            identity_issues = validate_panel_set(tuple(p.identities for p in panels))
            if identity_issues:
                issues.extend(_issue('panel_set', i) for i in identity_issues)
                extraction = ValidationState.REVIEW_REQUIRED
        # Reverify all consumed inputs at the batch boundary, not just the last one.
        for index, (item, result) in enumerate(zip(items, panels)):
            if result.manifest is None:
                continue
            try:
                verify_fingerprint(item, result.manifest, limits)
            except InputValidationError as exc:
                issues.append(ParserIssue('batch_fingerprint', exc.code, str(exc)))
                extraction = ValidationState.FAILED
                # Remove a now-stale individual canonical catalog too.
                panels[index] = replace(result, catalog=None,
                    fingerprint_verified=False, extraction_status=ValidationState.FAILED,
                    status=ValidationState.FAILED)
        readiness = _worst(readiness, extraction)
    return PanelBatchResult(tuple(panels), extraction, readiness, tuple(issues), perf_counter()-started)
