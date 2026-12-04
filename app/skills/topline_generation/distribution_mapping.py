"""Exact exported distribution candidates and source response omissions; no approval."""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from .contracts import Metric, ResponseKind, SourceStatisticalRecord, ValidationState, ValueState, Unit
from .destination_contracts import SectionKind
from .input_validation import DEFAULT_LIMITS, InputLimits, WorkbookInput, verify_fingerprint
from .mapping_contracts import SourceKind
from .panel_parser import PanelBatchResult
from .population_equivalence import BaseCandidate, PopulationAssessment, PopulationEquivalence, assess_population_equivalence
from .source_index import IndexedSource
from .template_parser import TemplateParseResult
from .template_metric_extraction import MetricRequest

SECTIONS = (SectionKind.PREFERENCE, SectionKind.OVERALL_LIKING, SectionKind.PURCHASE_INTENTION)
REVIEW = ValidationState.REVIEW_REQUIRED
RESPONSE_METRICS = (Metric.FREQUENCY, Metric.PERCENTAGE)
STATS = (Metric.MEAN, Metric.STANDARD_DEVIATION, Metric.STANDARD_ERROR)


def norm(raw: str) -> str:
    return ' '.join(raw.split()).casefold()


def response_key(request: MetricRequest):
    if request.metric in RESPONSE_METRICS:
        if request.response_kind not in (ResponseKind.CATEGORY, ResponseKind.NET) or not request.response_label:
            raise ValueError('DISTRIBUTION_RESPONSE_REQUIRED')
        return request.metric, request.response_kind, norm(request.response_label)
    if request.metric in (Metric.BASE, *STATS) and request.response_kind is ResponseKind.NONE:
        return request.metric, ResponseKind.NONE, None
    raise ValueError('DISTRIBUTION_METRIC_CONFLICT')


def source_key(entry: IndexedSource):
    if not isinstance(entry.record, SourceStatisticalRecord):
        raise ValueError('DISTRIBUTION_STATISTIC_REQUIRED')
    return entry.metric, entry.record.identity.response_kind, entry.record.identity.response_id


@dataclass(frozen=True, slots=True)
class DistributionGroup:
    base: BaseCandidate
    candidates: tuple[IndexedSource, ...]
    diagnostics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DistributionAssessment:
    destination_id: str
    section: SectionKind
    request: MetricRequest
    population: PopulationAssessment
    groups: tuple[DistributionGroup, ...]
    diagnostics: tuple[str, ...]

    @property
    def status(self) -> ValidationState:
        return ValidationState.FAILED if self.population.status is ValidationState.FAILED else REVIEW

    @property
    def write_authorized(self) -> bool: return False


@dataclass(frozen=True, slots=True)
class OmittedResponse:
    section_id: str
    column: int
    base: BaseCandidate
    source: IndexedSource
    reason: str = 'SOURCE_RESPONSE_WITHOUT_EXACT_DESTINATION'


@dataclass(frozen=True, slots=True)
class DistributionMapping:
    population: PopulationEquivalence
    assessments: tuple[DistributionAssessment, ...]
    omissions: tuple[OmittedResponse, ...]

    @property
    def status(self) -> ValidationState: return REVIEW

    @property
    def write_authorized(self) -> bool: return False


def _group(base: BaseCandidate, base_entry: IndexedSource, entries: tuple[IndexedSource, ...], request: MetricRequest) -> DistributionGroup:
    key = response_key(request)
    if base_entry.key != base.reference.key or base_entry.record != base.base or base_entry.reference != base.reference:
        raise ValueError('DISTRIBUTION_BASE_REFERENCE_CONFLICT')
    diagnostics = []
    if base.base.scope.subject_id != request.product_code:
        return DistributionGroup(base, (), ('DISTRIBUTION_SHARED_SCOPE_REVIEW',))
    for e in entries:
        if not isinstance(e.record, SourceStatisticalRecord) or e.record.base != base.base or e.scope != base.base.scope or e.key[0] != base.reference.workbook_sha256:
            raise ValueError('DISTRIBUTION_STATISTIC_BASE_SCOPE_MISMATCH')
    chosen = (base_entry,) if request.metric is Metric.BASE else tuple(e for e in entries if source_key(e) == key)
    if not chosen: diagnostics.append('DISTRIBUTION_NO_EXACT_EXPORTED_CANDIDATE')
    if len(chosen)>1: diagnostics.append('DISTRIBUTION_MULTIPLE_EXPORTED_CANDIDATES')
    if request.response_kind is ResponseKind.NET: diagnostics.append('DISTRIBUTION_EXPORTED_NET_MEMBERSHIP_REQUIRED')
    if request.response_kind is ResponseKind.CATEGORY: diagnostics.append('DISTRIBUTION_RESPONSE_EQUIVALENCE_REQUIRED')
    if request.metric in STATS: diagnostics.append('DISTRIBUTION_SCALE_AND_STATISTIC_DEFINITION_REQUIRED')
    for e in chosen:
        r = e.record
        value = base.base.value if e.key[1] is SourceKind.BASE else r.value if isinstance(r,SourceStatisticalRecord) else None
        if value is None: raise ValueError('DISTRIBUTION_VALUE_MISSING')
        if value.state is not ValueState.PRESENT: diagnostics.append('DISTRIBUTION_VALUE_NOT_PRESENT')
        if value.unit is Unit.UNKNOWN: diagnostics.append('DISTRIBUTION_SOURCE_UNIT_REQUIRED')
        n = value.normalized
        if n is not None and ((request.metric is Metric.PERCENTAGE and not 0<=n<=100) or (request.metric in (Metric.BASE,Metric.FREQUENCY,Metric.STANDARD_DEVIATION,Metric.STANDARD_ERROR) and n<0)):
            diagnostics.append('DISTRIBUTION_VALUE_RANGE_CONFLICT')
    return DistributionGroup(base, chosen, tuple(dict.fromkeys(diagnostics)))


def assess_distributions(template_item: WorkbookInput, template: TemplateParseResult,
        panel_items: tuple[WorkbookInput, ...], batch: PanelBatchResult,
        limits: InputLimits = DEFAULT_LIMITS) -> DistributionMapping:
    pop = assess_population_equivalence(template_item,template,panel_items,batch,limits=limits)
    result = _assess_with_population(template,pop)
    manifest=template.manifest
    if manifest is None: raise ValueError("TEMPLATE_EVIDENCE_MISSING")
    verify_fingerprint(template_item,manifest,limits)
    for item,p in zip(panel_items,batch.panels):
        if p.manifest is None: raise ValueError('PANEL_EVIDENCE_MISSING')
        verify_fingerprint(item,p.manifest,limits)
    return result


def _assess_with_population(template: TemplateParseResult, pop: PopulationEquivalence) -> DistributionMapping:
    """Internal path: only use a verified population from the current execution."""
    if pop.identity.template is not template: raise ValueError("POPULATION_TEMPLATE_BINDING_CONFLICT")
    manifest, inventory = template.manifest, template.inventory
    if manifest is None or inventory is None: raise ValueError('TEMPLATE_EVIDENCE_MISSING')
    index = pop.identity.source_index
    stats = defaultdict(list)
    for e in index.entries.values():
        if e.key[1] is not SourceKind.STATISTIC: continue
        r = e.record
        if not isinstance(r,SourceStatisticalRecord) or r.base is None: raise ValueError('DISTRIBUTION_STATISTIC_BASE_MISSING')
        stats[(e.key[0],r.base.base_id,e.scope)].append(e)
    pmap = {a.destination_id:a for a in pop.assessments}
    targets = [d for d in inventory.source.source.destinations if d.record.section in SECTIONS]
    requested = defaultdict(set)
    for d in targets: requested[(d.section_id,d.request.column)].add(response_key(d.request))
    outcomes = []; omissions = {}; cache = {}; audited = set()
    for d in targets:
        a = pmap[d.record.destination_id]; req = d.request
        groups = []; diagnostics = list(a.diagnostics)
        for b in a.candidates:
            key = b.reference.key, response_key(req), req.product_code
            entries = tuple(stats.get((b.reference.workbook_sha256,b.base.base_id,b.base.scope),()))
            if key not in cache: cache[key] = _group(b,index.resolve(b.reference),entries,req)
            g = cache[key]; groups.append(g); diagnostics.extend(g.diagnostics)
            audit_key = d.section_id, req.column, b.reference.key
            if b.base.scope.subject_id == req.product_code and audit_key not in audited:
                audited.add(audit_key)
                for e in entries:
                    if e.metric in RESPONSE_METRICS and source_key(e) not in requested[(d.section_id,req.column)]:
                        omissions[(d.section_id,req.column,e.key)] = OmittedResponse(d.section_id,req.column,b,e)
        if not groups: diagnostics.append('NO_POPULATION_CANDIDATES')
        diagnostics.append('DESTINATION_STORAGE_UNIT_REQUIRED')
        outcomes.append(DistributionAssessment(d.record.destination_id,d.record.section,req,a,tuple(groups),tuple(dict.fromkeys(diagnostics))))
    omitted_columns = {(o.section_id,o.column) for o in omissions.values()}
    outcomes = [DistributionAssessment(a.destination_id,a.section,a.request,a.population,a.groups,
                 (*a.diagnostics,'DISTRIBUTION_SOURCE_RESPONSE_OMISSION_REVIEW') if (a.request.section_id,a.request.column) in omitted_columns else a.diagnostics) for a in outcomes]
    if len({a.destination_id for a in outcomes}) != len(targets): raise ValueError('DISTRIBUTION_DESTINATION_COVERAGE')
    return DistributionMapping(pop,tuple(outcomes),tuple(omissions[k] for k in sorted(omissions)))
