"""TG-06.2: authenticated review batches, separate from write authorization.

Trusted in-process mapping results and backend-owned reviewer keys only. No
key provisioning, signing endpoint, user authentication or workbook writing.
A signature authenticates an attestation, not the empirical truth of a study.
"""
from __future__ import annotations
from dataclasses import dataclass, fields, is_dataclass
from decimal import Decimal
from enum import Enum
from hashlib import sha256
import hmac
import json
import re
import time
from typing import Mapping

from .contracts import BaseKind, MarkerState, Metric, Unit, ValidationState, ValueState
from .destination_contracts import ValueKind
from .input_validation import DEFAULT_LIMITS, InputLimits, WorkbookInput
from .mapping_contracts import (MappingCatalog, MappingRecord, MappingStatus, MatchCheck,
    SourceReference, required_dimensions)
from .mapping_engine import MappingExecution
from .population_contracts import assess_population_policy
from .template_significance_inventory import SlotState

PASS, REVIEW = ValidationState.PASS, ValidationState.REVIEW_REQUIRED


def _sha(s):
    return isinstance(s,str) and re.fullmatch(r'[0-9a-f]{64}',s) is not None


def _text(s):
    return isinstance(s,str) and bool(s.strip()) and len(s)<=2048


def _canonical(x):
    # Explicit typed serialization of bounded evidence. Never hash repr(),
    # Python's process-local hash(), floats reconstructed from Excel or paths.
    if isinstance(x,Enum): return ['enum',type(x).__name__,x.value]
    if isinstance(x,Decimal): return ['decimal',str(x)]
    if is_dataclass(x) and not isinstance(x,type):
        return ['record',type(x).__name__,[[f.name,_canonical(getattr(x,f.name))] for f in fields(x)]]
    if isinstance(x,tuple): return ['tuple',[_canonical(v) for v in x]]
    if x is None or type(x) in (str,int,bool): return x
    raise ValueError('UNSUPPORTED_APPROVAL_EVIDENCE_TYPE')


def _bytes(x):
    return json.dumps(_canonical(x),ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')


def _digest(x): return sha256(_bytes(x)).hexdigest()


@dataclass(frozen=True, slots=True)
class PopulationAttestation:
    """Reviewed denominator definition, including explicitly supplied metadata."""
    context_destination_id: str
    base: SourceReference
    kind: BaseKind
    unit: Unit
    weighting_id: str | None
    eligibility_id: str
    evidence_ids: tuple[str,...]

    def __post_init__(self):
        from .mapping_contracts import SourceKind
        if (not _text(self.context_destination_id) or not isinstance(self.base,SourceReference)
            or self.base.kind is not SourceKind.BASE or self.kind not in (BaseKind.UNWEIGHTED_RESPONDENTS,BaseKind.WEIGHTED_RESPONDENTS,BaseKind.PRODUCT_EVALUATIONS)
            or not isinstance(self.kind,BaseKind) or not isinstance(self.unit,Unit)
            or self.unit is not (Unit.WEIGHTED_COUNT if self.kind is BaseKind.WEIGHTED_RESPONDENTS else Unit.COUNT)
            or (self.kind is BaseKind.WEIGHTED_RESPONDENTS and not _text(self.weighting_id))
            or (self.kind is not BaseKind.WEIGHTED_RESPONDENTS and self.weighting_id is not None)
            or not _text(self.eligibility_id) or not isinstance(self.evidence_ids,tuple) or not self.evidence_ids
            or not all(_text(e) for e in self.evidence_ids) or len(set(self.evidence_ids))!=len(self.evidence_ids)):
            raise ValueError('INVALID_POPULATION_ATTESTATION')


@dataclass(frozen=True, slots=True)
class ReviewSelection:
    destination_id: str
    source: SourceReference
    evidence_digest: str
    population: PopulationAttestation | None
    checks: tuple[MatchCheck,...]

    def __post_init__(self):
        if (not _text(self.destination_id) or not isinstance(self.source,SourceReference) or not _sha(self.evidence_digest)
            or (self.population is not None and not isinstance(self.population,PopulationAttestation))
            or not isinstance(self.checks,tuple) or not self.checks or not all(isinstance(c,MatchCheck) and c.status is PASS and all(_text(e) for e in c.evidence_ids) for c in self.checks)
            or len({c.dimension for c in self.checks})!=len(self.checks)):
            raise ValueError('INVALID_REVIEW_SELECTION')


@dataclass(frozen=True, slots=True)
class ApprovalBatch:
    approval_id: str
    reviewer_id: str
    template_sha256: str
    panel_sha256: tuple[str,...]
    mapping_digest: str
    issued_at: int
    expires_at: int
    selections: tuple[ReviewSelection,...]
    signature: str

    def __post_init__(self):
        if (not _text(self.approval_id) or not _text(self.reviewer_id) or not _sha(self.template_sha256)
            or not isinstance(self.panel_sha256,tuple) or not self.panel_sha256 or not all(_sha(s) for s in self.panel_sha256)
            or tuple(sorted(set(self.panel_sha256)))!=self.panel_sha256 or not _sha(self.mapping_digest)
            or type(self.issued_at) is not int or type(self.expires_at) is not int or not 0<=self.issued_at<self.expires_at
            or self.expires_at-self.issued_at>86400 or not isinstance(self.selections,tuple) or not self.selections
            or len(self.selections)>10000 or not all(isinstance(s,ReviewSelection) for s in self.selections)
            or len({s.destination_id for s in self.selections})!=len(self.selections) or not _sha(self.signature)):
            raise ValueError('INVALID_APPROVAL_BATCH')


def approval_message(batch: ApprovalBatch) -> bytes:
    """Domain-separated message for a trusted authority, not a signing API."""
    return _bytes(('BR-DP-003/statistical-review/v1',batch.approval_id,batch.reviewer_id,
        batch.template_sha256,batch.panel_sha256,batch.mapping_digest,batch.issued_at,batch.expires_at,batch.selections))


@dataclass(frozen=True, slots=True)
class ResolvedSelection:
    selection: ReviewSelection
    reviewer_id: str
    approval_id: str
    approval_digest: str


@dataclass(frozen=True, slots=True)
class EquivalenceResolution:
    original: MappingCatalog
    catalog: MappingCatalog
    approvals: tuple[ResolvedSelection,...]
    mapping_digest: str
    batches: tuple[ApprovalBatch,...]
    response_omission_count: int
    absent_marker_count: int
    ambiguous_marker_count: int

    @property
    def status(self): return REVIEW

    @property
    def write_authorized(self): return False


class _Evidence:
    def __init__(self, execution):
        self.r=execution.result
        if self.r is None: raise ValueError('MAPPING_RESULT_REQUIRED')
        r=self.r
        self.records={m.destination.destination_id:m for m in r.catalog.records}
        self.index=r.distributions.population.identity.source_index
        self.groups={a.destination_id:a for m in (r.hedonics,r.jar,r.distributions) for a in m.assessments}
        self.numbers={(n.destination.destination_id,n.source.key):n for n in r.numerical}
        self.markers={a.slot.record.destination_id:a for a in r.significance.assessments if a.slot.record is not None}

    def selected(self,did,source,population):
        m=self.records.get(did)
        if m is None or source not in m.sources or m.status is MappingStatus.CONFLICT:
            raise ValueError('REVIEW_SOURCE_NOT_ELIGIBLE')
        e=self.index.resolve(source)
        d=m.destination
        if d.value_kind is ValueKind.NUMERIC:
            a=self.groups.get(did); n=self.numbers.get((did,source.key))
            if a is None or n is None or n.source!=source or n.destination!=d or n.claim is None or n.preview is None or n.compatibility is not PASS or n.original.state is not ValueState.PRESENT:
                raise ValueError('NUMERICAL_REVIEW_NOT_READY')
            groups=[g for g in a.groups if any(c.reference==source for c in g.candidates)]
            if len(groups)!=1 or len(groups[0].candidates)!=1:
                raise ValueError('CANDIDATE_GROUP_NOT_UNIQUE')
            g=groups[0]
            if hasattr(g,'scale_inventory_consistent') and (g.claim is None or not g.scale_inventory_consistent):
                raise ValueError('HEDONIC_DEFINITION_REQUIRED')
            if hasattr(g,'category_inventory_consistent') and (g.claim is None or not g.category_inventory_consistent or not g.template_header_consistent):
                raise ValueError('JAR_DEFINITION_REQUIRED')
            if population is None or population.base!=g.base.reference or population.context_destination_id not in a.population.context_destination_ids:
                raise ValueError('POPULATION_ATTESTATION_BINDING_CONFLICT')
            b=g.base.base
            if (b.kind not in (BaseKind.UNKNOWN,population.kind) or b.value.unit not in (Unit.UNKNOWN,population.unit)
                or b.weighting_id not in (None,population.weighting_id) or b.value.state is not ValueState.PRESENT
                or b.value.normalized is None or b.value.normalized<0
                or (population.unit is Unit.COUNT and b.value.normalized!=b.value.normalized.to_integral_value())):
                raise ValueError('POPULATION_METADATA_CONFLICT')
            if d.metric in (Metric.BASE,Metric.FREQUENCY) and n.claim.source_unit is not population.unit:
                raise ValueError('BASE_UNIT_CONFLICT')
            # Include exact selected scope, base observations, source records,
            # scale/net definitions, identity evidence and storage claim.
            return _digest(('numerical/v1',m,e,a.population.identity,a.population.context_destination_ids,g,n,population)), None
        if population is not None: raise ValueError('MARKER_INHERITS_POPULATION')
        a=self.markers.get(did)
        if a is None or a.slot.state not in (SlotState.EXPLICIT_BLANK,SlotState.PRESENT):
            raise ValueError('MARKER_SLOT_NOT_ELIGIBLE')
        candidates=[c for c in a.candidates if c.reference==source]
        if len(candidates)!=1: raise ValueError('MARKER_CANDIDATE_NOT_UNIQUE')
        c=candidates[0]
        if c.marker is None or c.marker.state is not MarkerState.PRESENT or c.claim is None or not c.claim_consistent:
            raise ValueError('PRESENT_COMPARISON_DEFINITION_REQUIRED')
        return _digest(('marker/v1',m,e,a.slot,a.numerical,c)), (a,c)


def review_evidence_digest(execution: MappingExecution,destination_id: str,source: SourceReference,
                           population: PopulationAttestation | None) -> str:
    """Prepare a review binding for trusted callers; never signs/approves it."""
    return _Evidence(execution).selected(destination_id,source,population)[0]


def resolve_equivalence(template_item: WorkbookInput,panel_items: tuple[WorkbookInput,...],
        execution: MappingExecution,batches: tuple[ApprovalBatch,...]=(),*,
        trusted_reviewer_keys: Mapping[str,bytes] | None=None,now: int | None=None,
        limits: InputLimits=DEFAULT_LIMITS) -> EquivalenceResolution:
    """Resolve signed exact selections. Caller owns trusted key/clock boundary.

    An empty approval inventory preserves all original outcomes. Invalid or
    contradictory approvals fail the entire resolution. No execution permit.
    Do not expose trusted_reviewer_keys or now as request parameters.
    """
    policy=assess_population_policy(template_item,panel_items,execution,limits=limits)
    ev=_Evidence(execution); r=ev.r; assert r is not None
    if not isinstance(batches,tuple) or not all(isinstance(b,ApprovalBatch) for b in batches):
        raise ValueError('APPROVAL_BATCHES_REQUIRED')
    clock=int(time.time()) if now is None else now
    if type(clock) is not int: raise ValueError('INVALID_TRUSTED_CLOCK')
    keys={} if trusted_reviewer_keys is None else trusted_reviewer_keys
    selected={}; contexts={}; base_metadata={}; markers={}; ids=set()
    for batch in batches:
        key=keys.get(batch.reviewer_id)
        if not isinstance(key,bytes) or len(key)<32 or not hmac.compare_digest(hmac.new(key,approval_message(batch),'sha256').hexdigest(),batch.signature):
            raise ValueError('APPROVAL_AUTHENTICATION_FAILED')
        if not batch.issued_at<=clock<batch.expires_at: raise ValueError('APPROVAL_NOT_CURRENT')
        if batch.approval_id in ids: raise ValueError('DUPLICATE_APPROVAL_ID')
        ids.add(batch.approval_id)
        if (batch.template_sha256!=r.catalog.destination_catalog.workbook_sha256
            or batch.panel_sha256!=tuple(sorted(r.catalog.panel_sha256)) or batch.mapping_digest!=policy.mapping_digest):
            raise ValueError('APPROVAL_INPUT_BINDING_CONFLICT')
        batch_digest=sha256(approval_message(batch)+batch.signature.encode()).hexdigest()
        for s in batch.selections:
            if s.destination_id in selected: raise ValueError('DUPLICATE_DESTINATION_APPROVAL')
            digest,marker=ev.selected(s.destination_id,s.source,s.population)
            m=ev.records[s.destination_id]
            if digest!=s.evidence_digest: raise ValueError('APPROVAL_EVIDENCE_DIGEST_CONFLICT')
            if {c.dimension for c in s.checks}!=required_dimensions(m.destination):
                raise ValueError('APPROVAL_DIMENSION_COVERAGE_CONFLICT')
            if s.population is not None:
                p=s.population; binding=(p.base,p.kind,p.unit,p.weighting_id,p.eligibility_id)
                if base_metadata.setdefault(p.base.key,binding[1:])!=binding[1:]:
                    raise ValueError('APPROVED_BASE_METADATA_CONFLICT')
                if contexts.setdefault(p.context_destination_id,binding)!=binding:
                    raise ValueError('APPROVED_POPULATION_CONTEXT_CONFLICT')
            if marker is not None: markers[s.destination_id]=marker
            selected[s.destination_id]=ResolvedSelection(s,batch.reviewer_id,batch.approval_id,batch_digest)
    for did,(a,c) in markers.items():
        assert c.claim is not None
        required=((a.numerical.destination_id,c.statistic),*((t.numerical_destination_id,t.statistic) for t in c.claim.targets))
        if any(d not in selected or selected[d].selection.source!=ref for d,ref in required):
            raise ValueError('MARKER_APPROVED_NUMERICAL_PEER_REQUIRED')
        peers=[selected[d].selection.population for d,_ in required]
        if any(p is None for p in peers) or len({(p.kind,p.unit,p.weighting_id,p.eligibility_id) for p in peers if p is not None})!=1:
            raise ValueError('MARKER_APPROVED_POPULATION_CONFLICT')
    # If a denominator destination is itself selected, it must match the
    # exact base used by every approved statistic in that context.
    for did,binding in contexts.items():
        if did in selected and selected[did].selection.source!=binding[0]:
            raise ValueError('APPROVED_BASE_DESTINATION_CONFLICT')
    records=tuple(MappingRecord(m.destination,MappingStatus.MATCHED,(selected[m.destination.destination_id].selection.source,),selected[m.destination.destination_id].selection.checks)
        if m.destination.destination_id in selected else m for m in r.catalog.records)
    catalog=MappingCatalog(r.catalog.destination_catalog,r.catalog.panel_sha256,records)
    # Recheck original fingerprints and accepted execution after verification.
    assess_population_policy(template_item,panel_items,execution,limits=limits)
    final_clock=int(time.time()) if now is None else now
    if any(not b.issued_at<=final_clock<b.expires_at for b in batches):
        raise ValueError('APPROVAL_NOT_CURRENT')
    return EquivalenceResolution(r.catalog,catalog,tuple(selected[d] for d in sorted(selected)),policy.mapping_digest,batches,
        len(r.response_omissions),len(r.absent_slots),len(r.ambiguous_slots))
