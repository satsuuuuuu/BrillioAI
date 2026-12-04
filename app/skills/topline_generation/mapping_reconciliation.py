"""Reconcile trusted in-process candidate assessments without choosing values.

All approvals remain external to this checkpoint. A unique physical candidate
is not a verified match. Contradictory evidence is conservatively blocking.
The orchestrator must verify original input fingerprints at its boundaries.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass

from .contracts import Metric, MarkerState, RespondentBase, SourceStatisticalRecord, ValidationState
from .destination_contracts import DestinationRecord, SectionKind, ValueKind
from .distribution_mapping import DistributionMapping, DistributionAssessment, OmittedResponse, SECTIONS, response_key, source_key, _group as distribution_group
from .hedonics_mapping import HedonicMapping, HedonicAssessment, _group as hedonic_group
from .jar_mapping import JarMapping, JarAssessment, _group as jar_group
from .mapping_contracts import MappingCatalog, MappingRecord, MappingStatus, SourceKind, SourceReference
from .numerical_resolution import NumericalResolution, UnitClaim, assess_numerical_units
from .significance_mapping import ComparisonClaim, MarkerAssessment, SignificanceAssessment, assess_significance
from .template_parser import TemplateParseResult
from .template_significance_inventory import SlotState

# Explicit contradictions, not merely uncertain/missing metadata. In particular
# a hidden project title requiring review is not a confirmed project mismatch.
CONFLICT_CODES = frozenset({
    'SCALE_CATEGORY_INVENTORY_CONFLICT', 'MEAN_OUTSIDE_CLAIMED_SCALE',
    'JAR_CATEGORY_INVENTORY_CONFLICT', 'JAR_TEMPLATE_HEADER_CONFLICT',
    'JAR_PERCENTAGE_RANGE_CONFLICT', 'DISTRIBUTION_VALUE_RANGE_CONFLICT',
    'COMPARISON_CLAIM_CONFLICT', 'SOURCE_PRODUCT_NAME_CONFLICT',
})

@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    catalog: MappingCatalog
    hedonics: HedonicMapping
    jar: JarMapping
    distributions: DistributionMapping
    numerical: tuple[NumericalResolution, ...]
    significance: SignificanceAssessment
    response_omissions: tuple[OmittedResponse, ...]
    absent_slots: tuple[MarkerAssessment, ...]
    ambiguous_slots: tuple[MarkerAssessment, ...]

    @property
    def status(self): return ValidationState.REVIEW_REQUIRED

    @property
    def write_authorized(self): return False


def _decision(destination: DestinationRecord, refs: tuple[SourceReference, ...],
              diagnostics: tuple[str, ...], conflict: bool = False) -> MappingRecord:
    """Only unresolved outcomes: no authenticated approval exists here."""
    if len({r.key for r in refs}) != len(refs):
        raise ValueError('DUPLICATE_RECONCILIATION_SOURCE')
    codes = set(diagnostics)
    codes.add('AUTHENTICATED_EQUIVALENCE_REQUIRED')
    if conflict or codes & CONFLICT_CODES:
        state = MappingStatus.CONFLICT
        codes.add('INCOMPATIBLE_EVIDENCE_REVIEW')
    elif len(refs) > 1:
        state = MappingStatus.AMBIGUOUS
        codes.add('MULTIPLE_PHYSICAL_SOURCE_CANDIDATES')
    else:
        state = MappingStatus.UNMATCHED
        codes.add('UNIQUE_CANDIDATE_NOT_APPROVED' if refs else 'NO_PHYSICAL_SOURCE_CANDIDATE')
    return MappingRecord(destination, state, tuple(sorted(refs, key=lambda r:r.key)), diagnostics=tuple(sorted(codes)))


def reconcile_mapping(template: TemplateParseResult, hedonics: HedonicMapping,
                      jar: JarMapping, distributions: DistributionMapping,
                      unit_claims: tuple[UnitClaim, ...] = (),
                      comparison_claims: tuple[ComparisonClaim, ...] = ()) -> ReconciliationResult:
    inventory, catalog, manifest = template.inventory, template.catalog, template.manifest
    if (inventory is None or catalog is None or manifest is None
        or template.extraction_status is not ValidationState.PASS or not template.fingerprint_verified
        or inventory.status is not ValidationState.PASS or catalog.workbook_sha256 != manifest.sha256):
        raise ValueError('RECONCILIATION_TEMPLATE_NOT_ACCEPTED')
    pop = distributions.population
    index = pop.identity.source_index
    # Current upstream modules independently derive the same population catalog.
    # Reject divergent evidence rather than mixing different interpretations.
    if pop.identity.template != template or hedonics.population != pop or jar.population != pop:
        raise ValueError('RECONCILIATION_POPULATION_BINDING_CONFLICT')
    panels = tuple(sorted({p.manifest.sha256 for p in index.panels if p.manifest is not None}))
    if not panels or len(panels) != len(index.panels):
        raise ValueError('RECONCILIATION_PANEL_BINDING_CONFLICT')
    dests = {d.record.destination_id:d for d in inventory.source.source.destinations}
    all_dests = {d.destination_id:d for d in catalog.records}
    pops = {a.destination_id:a for a in pop.assessments}
    if (len(pops)!=len(pop.assessments) or set(pops)!=set(all_dests)
        or set(dests)!={d.destination_id for d in catalog.records if d.value_kind is ValueKind.NUMERIC}):
        raise ValueError('RECONCILIATION_DESTINATION_COVERAGE')
    candidates = defaultdict(list)
    diagnostics = {did:set(a.diagnostics) for did,a in pops.items()}
    conflicts = {did:a.status is ValidationState.FAILED for did,a in pops.items()}
    stats_by_base=defaultdict(list)
    for e in index.entries.values():
        if isinstance(e.record,SourceStatisticalRecord):
            if e.record.base is None: raise ValueError('RECONCILIATION_SOURCE_BASE_MISSING')
            stats_by_base[(e.key[0],e.record.base.base_id)].append(e)
    seen = set()
    for stage, sections in ((hedonics,(SectionKind.HEDONICS,)), (jar,(SectionKind.JUST_RIGHT,)), (distributions,SECTIONS)):
        expected = {did for did,d in dests.items() if d.record.section in sections
                    and (d.record.metric is not Metric.BASE or d.record.section in SECTIONS)}
        actual = {a.destination_id for a in stage.assessments}
        if actual!=expected or len(actual)!=len(stage.assessments) or seen & actual:
            raise ValueError('RECONCILIATION_STAGE_COVERAGE')
        seen.update(actual)
        for a in stage.assessments:
            did=a.destination_id; d=dests[did]; p=pops[did]
            if a.population!=p or a.write_authorized:
                raise ValueError('RECONCILIATION_STAGE_BINDING_CONFLICT')
            if (len(a.groups)!=len(p.candidates) or {g.base.reference.key for g in a.groups}!={b.reference.key for b in p.candidates}):
                raise ValueError('RECONCILIATION_BASE_GROUP_COVERAGE')
            diagnostics[did].update(a.diagnostics)
            conflicts[did] |= a.status is ValidationState.FAILED
            for g in a.groups:
                if g.base not in p.candidates or index.resolve(g.base.reference).record!=g.base.base:
                    raise ValueError('RECONCILIATION_BASE_BINDING_CONFLICT')
                entries=tuple(stats_by_base[(g.base.reference.workbook_sha256,g.base.base.base_id)])
                # Rebuild the stage group against canonical records; membership
                # alone would not detect a wrong response in the same scope.
                if isinstance(a,HedonicAssessment):
                    if a.role!=d.request.requested_role: raise ValueError('RECONCILIATION_REQUEST_CONFLICT')
                    if g.claim is not None and g.claim.template_sha256!=manifest.sha256: raise ValueError('RECONCILIATION_CLAIM_CONFLICT')
                    expected_group=hedonic_group(g.base,tuple(e for e in entries if e.metric in (Metric.PERCENTAGE,Metric.MEAN)),a.role,g.claim)
                elif isinstance(a,JarAssessment):
                    if a.role!=d.request.requested_role or a.raw_template_header!=d.request.raw_metric_label or a.printed_code_tokens!=d.request.printed_code_tokens: raise ValueError('RECONCILIATION_REQUEST_CONFLICT')
                    if g.claim is not None and g.claim.template_sha256!=manifest.sha256: raise ValueError('RECONCILIATION_CLAIM_CONFLICT')
                    expected_group=jar_group(g.base,tuple(e for e in entries if e.metric is Metric.PERCENTAGE),a.role,a.raw_template_header,g.claim)
                elif isinstance(a,DistributionAssessment):
                    if a.request!=d.request or a.section!=d.record.section: raise ValueError('RECONCILIATION_REQUEST_CONFLICT')
                    expected_group=distribution_group(g.base,index.resolve(g.base.reference),tuple(e for e in entries if e.scope==g.base.base.scope),d.request)
                else: raise ValueError('RECONCILIATION_STAGE_TYPE_CONFLICT')
                if expected_group!=g: raise ValueError('RECONCILIATION_CANDIDATE_BINDING_CONFLICT')
                diagnostics[did].update(g.diagnostics)
                for e in g.candidates:
                    ref=e.reference
                    if (ref is None or index.resolve(ref)!=e or ref.workbook_sha256!=g.base.reference.workbook_sha256
                        or e.metric is not d.record.metric or e.scope!=g.base.base.scope
                        or e.scope.panel_id!=d.record.scope.panel_id or e.scope.question_id!=d.request.question_id
                        or e.scope.subject_id!=d.header.product_code):
                        raise ValueError('RECONCILIATION_CANDIDATE_BINDING_CONFLICT')
                    if d.record.metric is Metric.BASE:
                        if ref!=g.base.reference or not isinstance(e.record,RespondentBase):
                            raise ValueError('RECONCILIATION_BASE_SOURCE_CONFLICT')
                    elif not isinstance(e.record,SourceStatisticalRecord) or e.record.base!=g.base.base:
                        raise ValueError('RECONCILIATION_STATISTIC_BASE_CONFLICT')
                    candidates[did].append(ref)
    for did in set(dests)-seen:
        if dests[did].record.metric is not Metric.BASE or dests[did].record.section not in (SectionKind.HEDONICS,SectionKind.JUST_RIGHT):
            raise ValueError('RECONCILIATION_UNSUPPORTED_DESTINATION')
        diagnostics[did].add('MATRIX_BASE_ASSOCIATION_REQUIRED')
    # Check omissions against exact requested response labels and source scope.
    requested=defaultdict(set); contexts={}; omitted_expected={}; stats=defaultdict(list)
    for e in index.entries.values():
        if e.key[1] is SourceKind.STATISTIC and e.metric in (Metric.FREQUENCY,Metric.PERCENTAGE):
            stats[(e.key[0],e.scope)].append(e)
    for a in distributions.assessments:
        d=dests[a.destination_id]; k=(d.section_id,d.request.column)
        requested[k].add(response_key(d.request))
        context=(d.header.product_code,a.population.candidates)
        if k in contexts and contexts[k]!=context:
            raise ValueError('RECONCILIATION_DISTRIBUTION_CONTEXT_CONFLICT')
        contexts[k]=context
    for k, (product_code,bases) in contexts.items():
        # All rows in a supported distribution column share its one question.
        for b in bases:
            for e in stats[(b.reference.workbook_sha256,b.base.scope)]:
                if e.scope.subject_id!=product_code: continue
                if source_key(e) not in requested[k]:
                    omitted_expected[(*k,e.key)]=OmittedResponse(*k,b,e)
    omitted_actual={(o.section_id,o.column,o.source.key):o for o in distributions.omissions}
    if len(omitted_actual)!=len(distributions.omissions) or omitted_actual!=omitted_expected:
        raise ValueError('RECONCILIATION_OMISSION_INVENTORY_CONFLICT')
    pairs=tuple((did,r) for did in sorted(candidates) for r in sorted(candidates[did],key=lambda x:x.key))
    numerical=assess_numerical_units(catalog,index,pairs,unit_claims)
    for u in numerical:
        did=u.destination.destination_id
        diagnostics[did].update(u.diagnostics)
        conflicts[did] |= u.compatibility is ValidationState.FAILED
    slots={s.numerical_destination_id for s in inventory.slots}
    significance=assess_significance(inventory,index,tuple((did,r) for did,r in pairs if did in slots),comparison_claims)
    records={}
    for did,d in dests.items():
        if d.record.requires_replacement_approval: diagnostics[did].add('EXISTING_VALUE_REPLACEMENT_APPROVAL_REQUIRED')
        records[did]=_decision(d.record,tuple(candidates[did]),tuple(diagnostics[did]),conflicts[did])
    absent=[]; ambiguous=[]
    for a in significance.assessments:
        if a.slot.state is SlotState.ABSENT: absent.append(a)
        if a.slot.state is SlotState.AMBIGUOUS: ambiguous.append(a)
        d=a.slot.record
        if d is None: continue # no invented physical destination
        parent=records[a.numerical.destination_id]
        refs=[]; codes=set(diagnostics[d.destination_id]); codes.update(a.diagnostics); codes.update('PARENT_'+code for code in parent.diagnostics)
        conflict=parent.status is MappingStatus.CONFLICT or conflicts[d.destination_id]
        for c in a.candidates:
            codes.update(c.diagnostics)
            if c.reference is not None: refs.append(c.reference)
            if c.marker is not None and c.marker.state is MarkerState.ABSENT and c.reference is not None:
                raise ValueError('RECONCILIATION_INVENTED_MARKER_REFERENCE')
        records[d.destination_id]=_decision(d,tuple(refs),tuple(codes),conflict)
    result=MappingCatalog(catalog,panels,tuple(records[d.destination_id] for d in catalog.records))
    return ReconciliationResult(result,hedonics,jar,distributions,numerical,significance,
        tuple(omitted_actual[k] for k in sorted(omitted_actual)),tuple(absent),tuple(ambiguous))
