"""Read-only marker candidates linked to exact numerical source candidates.

Comparison claims are hypotheses, not authenticated metadata or approvals.
No marker transformation, deletion, source selection or write payload.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass, replace
import re
from .contracts import MarkerState, SourceStatisticalRecord, SignificanceRecord, ValidationState, ValueState
from .destination_contracts import DestinationRecord, ValueKind
from .mapping_contracts import SourceReference, SourceKind
from .source_index import SourceIndex
from .template_significance_inventory import MarkerSlot, SlotState, SignificanceInventory

REVIEW = ValidationState.REVIEW_REQUIRED
LEGEND = '90% lower case or +, 95% upper case or ++'


def _norm(raw: str | None) -> str:
    return ' '.join((raw or '').split()).casefold()


def _tokens(raw: str | None) -> tuple[str, ...]:
    if not raw or not raw.strip(): return ()
    parts = tuple(re.split(r'[\s,;]+', raw.strip()))
    if len(set(parts)) != len(parts) or not all(re.fullmatch(r'[A-Za-z]|\+{1,2}', x) for x in parts): return ()
    return parts


def _confidence(legend: str | None, token: str) -> int | None:
    if _norm(legend) != LEGEND or not re.fullmatch(r'[A-Za-z]|\+{1,2}', token): return None
    return 90 if token == '+' or token.islower() else 95


@dataclass(frozen=True, slots=True)
class ComparisonTarget:
    token: str
    numerical_destination_id: str
    statistic: SourceReference

    def __post_init__(self):
        if (not isinstance(self.token, str) or not re.fullmatch(r'[A-Za-z]|\+{1,2}', self.token)
            or not isinstance(self.numerical_destination_id, str) or not self.numerical_destination_id.strip()
            or not isinstance(self.statistic, SourceReference) or self.statistic.kind is not SourceKind.STATISTIC):
            raise ValueError('INVALID_COMPARISON_TARGET')


@dataclass(frozen=True, slots=True)
class ComparisonClaim:
    template_sha256: str
    marker_destination_id: str
    marker: SourceReference
    group_id: str
    targets: tuple[ComparisonTarget, ...]
    evidence_ids: tuple[str, ...]

    def __post_init__(self):
        if (not isinstance(self.template_sha256, str) or not re.fullmatch('[0-9a-f]{64}', self.template_sha256)
            or not isinstance(self.marker, SourceReference) or self.marker.kind is not SourceKind.SIGNIFICANCE
            or not all(isinstance(x,str) and x.strip() for x in (self.marker_destination_id,self.group_id))
            or not isinstance(self.targets,tuple) or not self.targets or not all(isinstance(x,ComparisonTarget) for x in self.targets)
            or len({t.token for t in self.targets}) != len(self.targets)
            or len({t.statistic.key for t in self.targets}) != len(self.targets)
            or not isinstance(self.evidence_ids,tuple) or not self.evidence_ids
            or not all(isinstance(x,str) and x.strip() for x in self.evidence_ids)):
            raise ValueError('INVALID_COMPARISON_CLAIM')

    @property
    def key(self): return self.marker_destination_id, self.marker.key


@dataclass(frozen=True, slots=True)
class MarkerCandidate:
    statistic: SourceReference
    marker: SignificanceRecord | None
    reference: SourceReference | None
    confidence: tuple[tuple[str,int | None], ...]
    claim: ComparisonClaim | None
    claim_consistent: bool
    diagnostics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MarkerAssessment:
    slot: MarkerSlot
    numerical: DestinationRecord
    candidates: tuple[MarkerCandidate, ...]
    diagnostics: tuple[str, ...]

    @property
    def status(self): return REVIEW

    @property
    def write_authorized(self): return False


@dataclass(frozen=True, slots=True)
class SignificanceAssessment:
    inventory: SignificanceInventory
    assessments: tuple[MarkerAssessment, ...]

    @property
    def status(self): return REVIEW

    @property
    def write_authorized(self): return False


def assess_significance(inventory: SignificanceInventory, index: SourceIndex,
                        pairs: tuple[tuple[str,SourceReference], ...],
                        claims: tuple[ComparisonClaim, ...] = ()) -> SignificanceAssessment:
    """Consume trusted upstream candidate pairs for marker-eligible parents.

    Checks exact membership and receiving identity again. Target claims check
    same table, metric, response and source scope except product, and matching
    template row/header. Full group equivalence, population and approval remain
    unresolved. Non-letter translation and marker deletion are unsupported.
    Reverify original workbook fingerprints at orchestration boundaries.
    """
    cat=inventory.canonical
    if inventory.status is not ValidationState.PASS or inventory.workbook_id != cat.workbook_sha256:
        raise ValueError('SIGNIFICANCE_INVENTORY_NOT_ACCEPTED')
    dests={d.record.destination_id:d for d in inventory.source.source.destinations}
    slots={s.numerical_destination_id:s for s in inventory.slots}
    marker_ids={s.record.destination_id:s for s in slots.values() if s.record is not None}
    if (len(slots)!=len(inventory.slots) or len(marker_ids)!=len(inventory.marker_records)
        or set(marker_ids)!={d.destination_id for d in cat.records if d.value_kind is ValueKind.SIGNIFICANCE}
        or any(s.record is not None and (s.record.associated_destination_id!=did or s.record not in cat.records) for did,s in slots.items())):
        raise ValueError('MARKER_SLOT_BINDING_CONFLICT')
    buckets=defaultdict(list); pair_keys=set()
    for did,ref in pairs:
        if did not in slots or did not in dests: raise ValueError('UNKNOWN_MARKER_PARENT')
        d=dests[did];e=index.resolve(ref)
        if (ref.kind is not SourceKind.STATISTIC or not isinstance(e.record,SourceStatisticalRecord)
            or e.metric is not d.record.metric or e.scope.panel_id!=d.record.scope.panel_id
            or e.scope.question_id!=d.record.scope.question_id or e.scope.subject_id!=d.header.product_code):
            raise ValueError('MARKER_PARENT_IDENTITY_CONFLICT')
        key=(did,ref.key)
        if key in pair_keys: raise ValueError('DUPLICATE_MARKER_PARENT_CANDIDATE')
        pair_keys.add(key);buckets[did].append(ref)
    supplied={}
    for c in claims:
        if (not isinstance(c,ComparisonClaim) or c.template_sha256!=cat.workbook_sha256
            or c.marker_destination_id not in marker_ids or c.key in supplied):
            raise ValueError('FOREIGN_OR_DUPLICATE_COMPARISON_CLAIM')
        index.resolve(c.marker);supplied[c.key]=c
    used=set();out=[]
    for did,slot in slots.items():
        if did not in dests: raise ValueError('MARKER_PARENT_MISSING')
        d=dests[did]; candidates=[]; slot_codes=[]
        if not buckets[did]: slot_codes.append('NO_NUMERICAL_PARENT_CANDIDATE')
        if slot.state is SlotState.ABSENT: slot_codes.append('ABSENT_TEMPLATE_MARKER_SLOT')
        elif slot.state is SlotState.AMBIGUOUS: slot_codes.append('AMBIGUOUS_TEMPLATE_MARKER_SLOT')
        if slot.protection_reasons: slot_codes.append('MARKER_PROTECTION_REVIEW')
        for ref in sorted(buckets[did],key=lambda r:r.key):
            parent=index.resolve(ref);stat=parent.record
            if not isinstance(stat,SourceStatisticalRecord): raise ValueError('STATISTIC_REQUIRED')
            key=(ref.workbook_sha256,SourceKind.SIGNIFICANCE,ref.record_id)
            entry=index.entries.get(key)
            if entry is None:
                candidates.append(MarkerCandidate(ref,None,None,(),None,False,('SOURCE_MARKER_RECORD_MISSING',)));continue
            m=entry.record
            if (not isinstance(m,SignificanceRecord) or entry.scope!=parent.scope or entry.metric!=parent.metric
                or m.statistical_record_id!=ref.record_id or m.receiving_subject_id!=parent.scope.subject_id):
                raise ValueError('SOURCE_MARKER_PARENT_CONFLICT')
            mr=entry.reference;codes=['NUMERICAL_PARENT_EQUIVALENCE_REQUIRED'];tokens=_tokens(m.raw_marker)
            confidence=tuple((t,_confidence(m.confidence_legend,t)) for t in tokens) if m.state is MarkerState.PRESENT else ()
            claim=supplied.get((slot.record.destination_id,key)) if slot.record else None
            consistent=False
            if m.state is MarkerState.PRESENT:
                if mr is None or not tokens: raise ValueError('PRESENT_MARKER_EVIDENCE_INVALID')
                if stat.value.state is not ValueState.PRESENT: codes.append('NUMERICAL_PARENT_VALUE_UNAVAILABLE')
                if slot.state is SlotState.ABSENT: codes.append('SOURCE_MARKER_WITHOUT_TEMPLATE_SLOT')
                if _norm(slot.raw_legend)!=LEGEND or any(v is None for _,v in confidence): codes.append('CONFIDENCE_LEGEND_REVIEW')
                codes.append('COMPARISON_GROUP_EQUIVALENCE_REQUIRED')
                if claim is None: codes.append('COMPARISON_CLAIM_REQUIRED')
                else:
                    used.add(claim.key)
                    consistent=claim.marker==mr and set(tokens)=={t.token for t in claim.targets} and _norm(slot.raw_legend)==LEGEND and all(v is not None for _,v in confidence)
                    if m.comparison_group_id is not None and m.comparison_group_id!=claim.group_id: consistent=False
                    for target in claim.targets:
                        peer=dests.get(target.numerical_destination_id); ps=slots.get(target.numerical_destination_id)
                        te=index.resolve(target.statistic);ts=te.record
                        if (peer is None or ps is None or peer.record.destination_id==did
                            or (target.numerical_destination_id,target.statistic.key) not in pair_keys
                            or target.statistic.workbook_sha256!=ref.workbook_sha256
                            or not isinstance(ts,SourceStatisticalRecord) or te.scope.subject_id==parent.scope.subject_id
                            or replace(ts.identity,scope=replace(te.scope,subject_id=parent.scope.subject_id))!=stat.identity
                            or peer.section_id!=d.section_id or peer.request.row!=d.request.row
                            or peer.record.scope.panel_id!=d.record.scope.panel_id or peer.record.metric!=d.record.metric
                            or peer.record.response_id!=d.record.response_id or ps.comparison_header is None
                            or not re.fullmatch('[A-Za-z]',target.token)
                            or ps.comparison_header.raw.strip().casefold()!=f'({target.token.casefold()})'):
                            consistent=False
                    if m.referenced_subject_ids and set(m.referenced_subject_ids)!={index.resolve(t.statistic).scope.subject_id for t in claim.targets}: consistent=False
                    codes.append('COMPARISON_CLAIM_APPROVAL_REQUIRED' if consistent else 'COMPARISON_CLAIM_CONFLICT')
                if slot.state is SlotState.PRESENT and slot.record is not None and slot.record.cell.raw!=m.raw_marker:
                    codes.append('EXISTING_MARKER_REPLACEMENT_APPROVAL_REQUIRED')
            elif m.state is MarkerState.VERIFIED_BLANK:
                codes.append('SOURCE_VERIFIED_BLANK')
                if slot.state is SlotState.PRESENT: codes.append('EXISTING_MARKER_DELETION_NOT_AUTHORIZED')
            elif m.state is MarkerState.ABSENT:
                codes.append('SOURCE_MARKER_ABSENT')
                if slot.state is SlotState.PRESENT: codes.append('EXISTING_MARKER_RETAIN_FOR_REVIEW')
            else: codes.append('SOURCE_MARKER_'+m.state.value)
            candidates.append(MarkerCandidate(ref,m,mr,confidence,claim,consistent,tuple(codes)))
        out.append(MarkerAssessment(slot,d.record,tuple(candidates),tuple(slot_codes)))
    if supplied.keys()!=used: raise ValueError('UNUSED_COMPARISON_CLAIM')
    return SignificanceAssessment(inventory,tuple(out))
