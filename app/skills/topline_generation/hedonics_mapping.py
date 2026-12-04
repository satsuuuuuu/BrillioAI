"""Hedonics candidate discovery with explicit, unapproved scale claims.

No inferred scale scores, computed nets, selected denominator or write payload.
A matching label/inventory is not proof of statistical or scale equivalence.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re
from .contracts import Metric, ResponseKind, SourceStatisticalRecord, Unit, ValidationState, ValueState
from .destination_contracts import SectionKind
from .input_validation import DEFAULT_LIMITS, InputLimits, WorkbookInput, verify_fingerprint
from .mapping_contracts import SourceKind
from .panel_parser import PanelBatchResult
from .population_equivalence import BaseCandidate, PopulationAssessment, PopulationEquivalence, assess_population_equivalence
from .source_index import IndexedSource
from .template_parser import TemplateParseResult

REVIEW = ValidationState.REVIEW_REQUIRED
ROLES = ('TOP_BOX', 'TOP_2_BOX', 'MEAN')


def _norm(raw: str) -> str:
    return ' '.join(raw.split()).casefold()


@dataclass(frozen=True, slots=True)
class ScalePoint:
    label: str
    score: Decimal

    def __post_init__(self):
        if not isinstance(self.label, str) or not _norm(self.label):
            raise ValueError('SCALE_LABEL_REQUIRED')
        if not isinstance(self.score, Decimal) or not self.score.is_finite():
            raise ValueError('FINITE_DECIMAL_SCALE_SCORE_REQUIRED')


@dataclass(frozen=True, slots=True)
class HedonicScaleClaim:
    """Unapproved definition, best-to-worst, bound to both input fingerprints.

    The explicit ordered points assert category order and scores; top two
    members are the first two points. An exported net label does not prove
    membership. Evidence IDs are claims, not verified approvals.
    """
    template_sha256: str
    panel_sha256: str
    question_id: str
    points: tuple[ScalePoint, ...]
    top_two_export_label: str
    evidence_ids: tuple[str, ...]

    def __post_init__(self):
        if any(not isinstance(x, str) or not re.fullmatch('[0-9a-f]{64}', x)
               for x in (self.template_sha256, self.panel_sha256)):
            raise ValueError('SCALE_FINGERPRINT_REQUIRED')
        if not isinstance(self.question_id, str) or not re.fullmatch(r'Q[0-9]+(?:\.[0-9]+)*', self.question_id):
            raise ValueError('SCALE_QUESTION_REQUIRED')
        if not isinstance(self.points, tuple) or len(self.points)<2 or not all(isinstance(x, ScalePoint) for x in self.points):
            raise ValueError('SCALE_POINTS_REQUIRED')
        if len({_norm(x.label) for x in self.points}) != len(self.points):
            raise ValueError('DUPLICATE_SCALE_LABEL')
        scores = [x.score for x in self.points]
        if not (all(a>b for a,b in zip(scores,scores[1:])) or all(a<b for a,b in zip(scores,scores[1:]))):
            raise ValueError('SCALE_SCORE_ORDER_CONFLICT')
        if not isinstance(self.top_two_export_label, str) or not _norm(self.top_two_export_label):
            raise ValueError('EXPORTED_NET_LABEL_REQUIRED')
        if _norm(self.top_two_export_label) in {_norm(x.label) for x in self.points}:
            raise ValueError('NET_CATEGORY_LABEL_CONFLICT')
        if (not isinstance(self.evidence_ids,tuple) or not self.evidence_ids
                or any(not isinstance(x,str) or not x.strip() for x in self.evidence_ids)
                or len(set(self.evidence_ids))!=len(self.evidence_ids)):
            raise ValueError('SCALE_EVIDENCE_REQUIRED')

    @property
    def key(self):
        return self.panel_sha256,self.question_id


@dataclass(frozen=True, slots=True)
class HedonicCandidates:
    base: BaseCandidate
    categories: tuple[IndexedSource, ...]
    nets: tuple[IndexedSource, ...]
    means: tuple[IndexedSource, ...]
    candidates: tuple[IndexedSource, ...]
    claim: HedonicScaleClaim | None
    scale_inventory_consistent: bool
    diagnostics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HedonicAssessment:
    destination_id: str
    role: str
    population: PopulationAssessment
    groups: tuple[HedonicCandidates, ...]
    diagnostics: tuple[str, ...]

    @property
    def status(self) -> ValidationState:
        return ValidationState.FAILED if self.population.status is ValidationState.FAILED else REVIEW

    @property
    def write_authorized(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class HedonicMapping:
    population: PopulationEquivalence
    assessments: tuple[HedonicAssessment, ...]

    @property
    def status(self) -> ValidationState:
        return REVIEW

    @property
    def write_authorized(self) -> bool:
        return False


def _record(entry: IndexedSource) -> SourceStatisticalRecord:
    if not isinstance(entry.record, SourceStatisticalRecord):
        raise ValueError('STATISTICAL_RECORD_REQUIRED')
    return entry.record


def _group(base: BaseCandidate, entries: tuple[IndexedSource,...], role: str,
           claim: HedonicScaleClaim | None) -> HedonicCandidates:
    if role not in ROLES:
        raise ValueError('UNSUPPORTED_HEDONIC_ROLE')
    categories, nets, means = [], [], []
    for e in entries:
        r = _record(e)
        if r.base != base.base or e.scope != base.base.scope or e.key[0] != base.reference.workbook_sha256:
            raise ValueError('STATISTIC_BASE_SCOPE_MISMATCH')
        if e.metric is Metric.PERCENTAGE:
            if r.identity.response_kind is ResponseKind.CATEGORY: categories.append(e)
            elif r.identity.response_kind is ResponseKind.NET: nets.append(e)
        elif e.metric is Metric.MEAN and r.identity.response_kind is ResponseKind.NONE:
            means.append(e)
    def label(e: IndexedSource) -> str:
        return _norm(_record(e).response_label or '')
    diagnostics=[]; consistent=False
    if claim is None:
        diagnostics.append('SCALE_AND_RESPONSE_DEFINITION_REQUIRED')
        # Retain possible categories/nets, never infer the best response from order.
        chosen = categories if role=='TOP_BOX' else nets if role=='TOP_2_BOX' else means
    else:
        if claim.key != (base.reference.workbook_sha256,base.base.scope.question_id):
            raise ValueError('SCALE_SCOPE_MISMATCH')
        observed = [label(e) for e in categories]
        expected = {_norm(p.label) for p in claim.points}
        consistent = len(observed)==len(expected) and set(observed)==expected
        if not consistent: diagnostics.append('SCALE_CATEGORY_INVENTORY_CONFLICT')
        chosen = ([e for e in categories if label(e)==_norm(claim.points[0].label)] if role=='TOP_BOX'
                  else [e for e in nets if label(e)==_norm(claim.top_two_export_label)] if role=='TOP_2_BOX'
                  else means)
        diagnostics.append('SCALE_CLAIM_APPROVAL_REQUIRED')
        if role=='TOP_2_BOX': diagnostics.append('EXPORTED_NET_MEMBERSHIP_EVIDENCE_REQUIRED')
        if role=='MEAN':
            scores=[p.score for p in claim.points]
            for e in means:
                v=_record(e).value
                if v.normalized is not None and not min(scores)<=v.normalized<=max(scores):
                    diagnostics.append('MEAN_OUTSIDE_CLAIMED_SCALE')
    if not chosen: diagnostics.append('NO_EXPORTED_HEDONIC_CANDIDATE')
    if len(chosen)>1: diagnostics.append('MULTIPLE_HEDONIC_CANDIDATES')
    if any(_record(e).value.state is not ValueState.PRESENT for e in chosen):
        diagnostics.append('HEDONIC_VALUE_NOT_PRESENT')
    unit=Unit.SCALE_POINT if role=='MEAN' else Unit.PERCENT
    if any(_record(e).value.unit is not unit for e in chosen):
        diagnostics.append('SOURCE_UNIT_REQUIRES_REVIEW')
    return HedonicCandidates(base,tuple(categories),tuple(nets),tuple(means),tuple(chosen),claim,consistent,tuple(dict.fromkeys(diagnostics)))


def assess_hedonics(template_item: WorkbookInput, template: TemplateParseResult,
        panel_items: tuple[WorkbookInput,...], batch: PanelBatchResult,
        claims: tuple[HedonicScaleClaim,...]=(), limits: InputLimits=DEFAULT_LIMITS) -> HedonicMapping:
    """Assess numerical Hedonics scores only; retain base and marker inventories upstream."""
    pop=assess_population_equivalence(template_item,template,panel_items,batch,limits=limits)
    result = _assess_with_population(template,pop,claims)
    manifest=template.manifest
    if manifest is None: raise ValueError("TEMPLATE_EVIDENCE_MISSING")
    verify_fingerprint(template_item,manifest,limits)
    for item,p in zip(panel_items,batch.panels):
        if p.manifest is None: raise ValueError('PANEL_MANIFEST_MISSING')
        verify_fingerprint(item,p.manifest,limits)
    return result


def _assess_with_population(template: TemplateParseResult, pop: PopulationEquivalence,
        claims: tuple[HedonicScaleClaim,...]=()) -> HedonicMapping:
    """Internal path: only use a verified population from the current execution."""
    if pop.identity.template is not template: raise ValueError("POPULATION_TEMPLATE_BINDING_CONFLICT")
    manifest,inventory=template.manifest,template.inventory
    if manifest is None or inventory is None: raise ValueError('TEMPLATE_EVIDENCE_MISSING')
    index=pop.identity.source_index
    stats=defaultdict(list)
    for e in index.entries.values():
        if e.key[1] is not SourceKind.STATISTIC or e.metric not in (Metric.PERCENTAGE,Metric.MEAN): continue
        r=_record(e)
        if r.base is None: raise ValueError('STATISTIC_BASE_MISSING')
        stats[(e.key[0],r.base.base_id)].append(e)
    pmap={a.destination_id:a for a in pop.assessments}
    targets=[d for d in inventory.source.source.destinations if d.record.section is SectionKind.HEDONICS and d.request.requested_role in ROLES]
    admissible={(b.reference.workbook_sha256,b.base.scope.question_id) for d in targets for b in pmap[d.record.destination_id].candidates}
    supplied={}
    for c in claims:
        if (not isinstance(c,HedonicScaleClaim) or c.template_sha256!=manifest.sha256 or c.key not in admissible or c.key in supplied):
            raise ValueError('FOREIGN_OR_DUPLICATE_SCALE_CLAIM')
        supplied[c.key]=c
    outcomes=[]; cache={}
    for d in targets:
        a=pmap[d.record.destination_id]; role=d.request.requested_role
        expected=Metric.MEAN if role=='MEAN' else Metric.PERCENTAGE
        if d.request.metric is not expected: raise ValueError('DESTINATION_METRIC_CONFLICT')
        groups=[]; diagnostics=list(a.diagnostics)
        for b in a.candidates:
            key=b.reference.key,role
            if key not in cache:
                sk=(b.reference.workbook_sha256,b.base.base_id)
                cache[key]=_group(b,tuple(stats.get(sk,())),role,supplied.get((sk[0],b.base.scope.question_id)))
            groups.append(cache[key]); diagnostics.extend(cache[key].diagnostics)
        if not groups: diagnostics.append('NO_POPULATION_CANDIDATES')
        diagnostics.append('DESTINATION_STORAGE_UNIT_REQUIRED')
        outcomes.append(HedonicAssessment(d.record.destination_id,role,a,tuple(groups),tuple(dict.fromkeys(diagnostics))))
    return HedonicMapping(pop,tuple(outcomes))
