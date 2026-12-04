"""Integrated read-only mapping. No approval or write payload is produced."""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
import json
from time import perf_counter
from typing import Callable, TypeVar
from .contracts import ValidationState
from .input_validation import DEFAULT_LIMITS, InputLimits, WorkbookInput, InputRole, verify_fingerprint
from .panel_parser import PanelBatchResult, parse_panels
from .template_parser import TemplateParseResult, parse_template
from .population_equivalence import assess_population_equivalence
from .hedonics_mapping import HedonicScaleClaim, _assess_with_population as assess_hedonics
from .jar_mapping import JarGroupClaim, _assess_with_population as assess_jar
from .distribution_mapping import _assess_with_population as assess_distributions
from .numerical_resolution import UnitClaim
from .significance_mapping import ComparisonClaim
from .mapping_reconciliation import ReconciliationResult, reconcile_mapping

PASS, REVIEW, FAILED = ValidationState.PASS, ValidationState.REVIEW_REQUIRED, ValidationState.FAILED
T = TypeVar('T')

@dataclass(frozen=True, slots=True)
class MappingClaims:
    hedonics: tuple[HedonicScaleClaim, ...] = ()
    jar: tuple[JarGroupClaim, ...] = ()
    units: tuple[UnitClaim, ...] = ()
    comparisons: tuple[ComparisonClaim, ...] = ()

@dataclass(frozen=True, slots=True)
class MappingStage:
    name: str
    status: ValidationState
    seconds: float
    diagnostic: str | None = None

@dataclass(frozen=True, slots=True)
class MappingExecution:
    execution_status: ValidationState
    reporting_status: ValidationState
    stages: tuple[MappingStage, ...]
    result: ReconciliationResult | None
    fingerprint_verified: bool
    decision_digest: str | None

    @property
    def write_authorized(self) -> bool:
        return False


def decision_digest(result: ReconciliationResult) -> str:
    """Digest mapping decisions, source locators and omission identities only.

    This is not a digest of every retained upstream evidence object. Original
    workbook hashes and independent audit remain separate requirements.
    """
    def ref(r):
        return (r.workbook_sha256, r.kind.value, r.key[2],
                sorted((x.workbook_id,x.worksheet,x.coordinate) for x in r.locations))
    payload = {
        'template':result.catalog.destination_catalog.workbook_sha256,
        'panels':sorted(result.catalog.panel_sha256),
        'decisions':sorted((r.destination.destination_id,r.status.value,
                    sorted(ref(s) for s in r.sources),sorted(r.diagnostics)) for r in result.catalog.records),
        'omissions':sorted((o.section_id,o.column,ref(o.source.reference)) for o in result.response_omissions if o.source.reference is not None),
        'slots':sorted((a.numerical.destination_id,a.slot.state.value,
                 sorted((ref(c.statistic),c.marker.state.value if c.marker is not None else '',
                         c.marker.raw_marker or '' if c.marker is not None else '') for c in a.candidates))
                  for a in result.significance.assessments),
    }
    return sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def _run(template_item: WorkbookInput, panel_items: tuple[WorkbookInput,...],
         claims: MappingClaims, limits: InputLimits,
         parsed: tuple[TemplateParseResult,PanelBatchResult] | None) -> MappingExecution:
    stages: list[MappingStage] = []
    def stage(name: str, fn: Callable[[],T]) -> T:
        started=perf_counter()
        try:
            value=fn()
        except Exception as exc:
            # No exception text: it can contain private research data or paths.
            stages.append(MappingStage(name,FAILED,perf_counter()-started,type(exc).__name__))
            raise
        stages.append(MappingStage(name,PASS,perf_counter()-started))
        return value
    def validate_inputs():
        if (template_item.role is not InputRole.TEMPLATE or not panel_items
            or len(panel_items)+1>limits.max_inputs or any(p.role is not InputRole.PANEL for p in panel_items)):
            raise ValueError('INPUT_ROLE_OR_LIMIT')
        paths=[p.path.resolve() for p in (template_item,*panel_items)]
        if len(set(paths))!=len(paths): raise ValueError('DUPLICATE_INPUT_PATH')
    def accepted_template():
        t=parsed[0] if parsed is not None else parse_template(template_item,limits)
        if t.extraction_status is not PASS or not t.fingerprint_verified or t.manifest is None or t.catalog is None:
            raise ValueError('TEMPLATE_NOT_ACCEPTED')
        return t
    def accepted_panels():
        b=parsed[1] if parsed is not None else parse_panels(panel_items,limits)
        if b.extraction_status is not PASS or len(b.panels)!=len(panel_items) or len(b.catalogs)!=len(panel_items):
            raise ValueError('PANELS_NOT_ACCEPTED')
        return b
    try:
        stage('input_validation',validate_inputs)
        t=stage('template_extraction',accepted_template)
        b=stage('panel_extraction',accepted_panels)
        pop=stage('shared_population',lambda:assess_population_equivalence(template_item,t,panel_items,b,limits=limits))
        h=stage('hedonics',lambda:assess_hedonics(t,pop,claims.hedonics))
        j=stage('just_right',lambda:assess_jar(t,pop,claims.jar))
        d=stage('distributions',lambda:assess_distributions(t,pop))
        r=stage('reconciliation',lambda:reconcile_mapping(t,h,j,d,claims.units,claims.comparisons))
        def integrity():
            if (h.population is not pop or j.population is not pop or d.population is not pop
                or r.catalog.destination_catalog!=t.catalog or r.write_authorized
                or any(x.write_authorized or x.status.value=='MATCHED' for x in r.catalog.records)):
                raise ValueError('MAPPING_INTEGRITY')
            return decision_digest(r)
        digest=stage('catalog_integrity',integrity)
        def fingerprints():
            if t.manifest is None: raise ValueError('TEMPLATE_MANIFEST_MISSING')
            verify_fingerprint(template_item,t.manifest,limits)
            for item,p in zip(panel_items,b.panels):
                if p.manifest is None: raise ValueError('PANEL_MANIFEST_MISSING')
                verify_fingerprint(item,p.manifest,limits)
        stage('fingerprint_verification',fingerprints)
    except Exception:
        return MappingExecution(FAILED,FAILED,tuple(stages),None,False,None)
    return MappingExecution(PASS,REVIEW,tuple(stages),r,True,digest)


def map_workbooks(template_item: WorkbookInput, panel_items: tuple[WorkbookInput,...],
                  claims: MappingClaims=MappingClaims(), limits: InputLimits=DEFAULT_LIMITS) -> MappingExecution:
    """Parse each input once and run one shared population assessment."""
    return _run(template_item,panel_items,claims,limits,None)


def map_parsed(template_item: WorkbookInput, panel_items: tuple[WorkbookInput,...],
               template: TemplateParseResult, batch: PanelBatchResult,
               claims: MappingClaims=MappingClaims(), limits: InputLimits=DEFAULT_LIMITS) -> MappingExecution:
    """Reuse trusted in-process parser outputs; verify evidence and fingerprints."""
    return _run(template_item,panel_items,claims,limits,(template,batch))
