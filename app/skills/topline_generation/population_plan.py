"""TG-06.4: immutable, read-only population previews; never reserves or writes.

Only trusted backend inputs and mapping executions are supported. Plan digests
are integrity bindings, not signatures, execution permits or formatting checks.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Mapping

from .contracts import ValidationState
from .destination_contracts import CellState, DestinationRecord, ValueKind
from .destination_protection import ProcessingMode, ProtectionPolicy
from .distribution_mapping import OmittedResponse
from .equivalence_resolution import ApprovalBatch, ResolvedSelection, _Evidence, _digest
from .execution_authorization import (AuthorizationState, ExecutionGrant, OperationBinding,
    ReplayLedger, assess_execution_authorization, _clock)
from .input_validation import DEFAULT_LIMITS, InputLimits, WorkbookInput, inspect_workbook, verify_fingerprint
from .mapping_contracts import MappingStatus, SourceReference
from .mapping_engine import MappingExecution
from .population_contracts import PopulationDisposition
from .significance_mapping import MarkerAssessment


class PlanAction(StrEnum):
    INSPECT_ONLY = 'INSPECT_ONLY'
    PRESERVE = 'PRESERVE'
    BLOCKED = 'BLOCKED'
    UNRESOLVED = 'UNRESOLVED'
    SCOPE_REQUIRED = 'SCOPE_REQUIRED'
    NO_CHANGE = 'NO_CHANGE'
    PROPOSED_FILL = 'PROPOSED_FILL'
    PROPOSED_REPLACEMENT = 'PROPOSED_REPLACEMENT'


@dataclass(frozen=True, slots=True)
class PlanEntry:
    destination: DestinationRecord
    original_status: MappingStatus
    resolved_status: MappingStatus
    candidates: tuple[SourceReference, ...]
    protection: ProtectionPolicy
    action: PlanAction
    approval: ResolvedSelection | None
    proposed_value: Decimal | str | None
    operation: OperationBinding | None
    upstream_diagnostics: tuple[str, ...]
    diagnostics: tuple[str, ...]

    @property
    def destination_id(self): return self.destination.destination_id

    @property
    def write_authorized(self): return False


@dataclass(frozen=True, slots=True)
class PopulationPlan:
    template_sha256: str
    panel_sha256: tuple[str, ...]
    mapping_digest: str
    mode: ProcessingMode
    authorization_state: AuthorizationState
    grant: ExecutionGrant | None
    batches: tuple[ApprovalBatch, ...]
    entries: tuple[PlanEntry, ...]
    response_omissions: tuple[OmittedResponse, ...]
    absent_slots: tuple[MarkerAssessment, ...]
    ambiguous_slots: tuple[MarkerAssessment, ...]
    diagnostics: tuple[str, ...]

    @property
    def digest(self): return _digest(('BR-DP-003/population-plan/v1', self))

    @property
    def status(self): return ValidationState.REVIEW_REQUIRED

    @property
    def write_authorized(self): return False

    @property
    def proposed_change_count(self):
        return sum(e.action in (PlanAction.PROPOSED_FILL, PlanAction.PROPOSED_REPLACEMENT) for e in self.entries)


def _proposal(ev, d, approval):
    s=approval.selection
    if d.value_kind is ValueKind.NUMERIC:
        n=ev.numbers[(d.destination_id,s.source.key)]
        if n.destination!=d or n.source!=s.source or n.preview is None or n.claim is None or n.compatibility is not ValidationState.PASS:
            raise ValueError('PLAN_NUMERICAL_EVIDENCE_CONFLICT')
        return n.preview, _digest(('numeric',n.preview,n.claim))
    candidates=[c for c in ev.markers[d.destination_id].candidates if c.reference==s.source]
    if len(candidates)!=1: raise ValueError('PLAN_MARKER_EVIDENCE_CONFLICT')
    c=candidates[0]
    if c.marker is None or c.marker.raw_marker is None or c.claim is None or not c.claim_consistent:
        raise ValueError('PLAN_MARKER_EVIDENCE_CONFLICT')
    return c.marker.raw_marker, _digest(('marker',c.marker.raw_marker,c.claim))


def build_population_plan(template_item: WorkbookInput,panel_items: tuple[WorkbookInput,...],
        execution: MappingExecution,batches: tuple[ApprovalBatch,...]=(),
        mode: ProcessingMode=ProcessingMode.VALIDATE_ONLY,grant: ExecutionGrant | None=None,*,
        trusted_reviewer_keys: Mapping[str,bytes] | None=None,
        trusted_issuer_keys: Mapping[str,bytes] | None=None,
        actor_id: str | None=None,job_id: str | None=None,output_intent_id: str | None=None,
        ledger: ReplayLedger | None=None,now: int | None=None,
        limits: InputLimits=DEFAULT_LIMITS) -> PopulationPlan:
    """Revalidate approvals and scope; return a preview, never a reservation.

    Proposed changes require verified scope; no-approval candidates never become
    values. An approved but ungranted value may be displayed for review only.
    Exact no-ops retain original tokens and never imply marker deletion.
    """
    auth=assess_execution_authorization(template_item,panel_items,execution,batches,mode,grant,
        trusted_reviewer_keys=trusted_reviewer_keys,trusted_issuer_keys=trusted_issuer_keys,
        actor_id=actor_id,job_id=job_id,output_intent_id=output_intent_id,ledger=ledger,
        reserve=False,now=now,limits=limits)
    if auth.state not in (AuthorizationState.NO_GRANT,AuthorizationState.VERIFIED_SCOPE) or auth.write_authorized:
        raise ValueError('PLAN_AUTHORIZATION_STATE_CONFLICT')
    resolution=auth.resolution; policy=auth.policy; ev=_Evidence(execution); r=ev.r
    assert r is not None
    approved={a.selection.destination_id:a for a in resolution.approvals}
    resolved={m.destination.destination_id:m for m in resolution.catalog.records}
    operations={o.destination_id:o for o in grant.scope.operations} if grant is not None else {}
    if set(resolved)!=set(ev.records) or len(resolved)!=len(policy.records):
        raise ValueError('PLAN_DESTINATION_COVERAGE_CONFLICT')
    entries=[]; seen=set(); locations=set()
    for p in sorted(policy.records,key=lambda p:p.destination_id):
        m=p.mapping; d=m.destination; did=d.destination_id; cell=d.cell
        loc=(cell.location.worksheet,cell.location.coordinate)
        if did in seen or loc in locations or m!=ev.records.get(did) or resolved[did].destination!=d:
            raise ValueError('PLAN_DESTINATION_BINDING_CONFLICT')
        seen.add(did);locations.add(loc)
        a=approved.get(did); op=operations.get(did); rm=resolved[did]
        value=None; vd=None; codes=set()
        if (a is not None)!=(rm.status is MappingStatus.MATCHED): raise ValueError('PLAN_APPROVAL_BINDING_CONFLICT')
        if a is not None:
            if rm.sources!=(a.selection.source,): raise ValueError('PLAN_APPROVAL_BINDING_CONFLICT')
            value,vd=_proposal(ev,d,a)
        if op is not None:
            if (a is None or op.source!=a.selection.source or op.approval_digest!=a.approval_digest
                or op.evidence_digest!=a.selection.evidence_digest or op.snapshot_digest!=_digest(cell)
                or op.proposed_value_digest!=vd or op.replace_existing!=(p.protection is ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED)
                or p.disposition is not PopulationDisposition.REVIEW_REQUIRED):
                raise ValueError('PLAN_OPERATION_BINDING_CONFLICT')
        if p.disposition is PopulationDisposition.INSPECT_ONLY: action=PlanAction.INSPECT_ONLY
        elif p.disposition is PopulationDisposition.PRESERVE: action=PlanAction.PRESERVE
        elif p.disposition is PopulationDisposition.BLOCKED: action=PlanAction.BLOCKED
        elif a is None: action=PlanAction.UNRESOLVED;codes.add('STATISTICAL_APPROVAL_REQUIRED')
        elif op is None: action=PlanAction.SCOPE_REQUIRED;codes.add('EXECUTION_SCOPE_REQUIRED')
        elif ((cell.state is CellState.NUMBER and isinstance(value,Decimal) and cell.number==value)
              or (cell.state is CellState.TEXT and isinstance(value,str) and cell.raw==value)):
            action=PlanAction.NO_CHANGE
        elif p.protection is ProtectionPolicy.CONDITIONAL_FILL and cell.state is CellState.BLANK:
            action=PlanAction.PROPOSED_FILL
        elif p.protection is ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED and cell.state in (CellState.NUMBER,CellState.TEXT):
            action=PlanAction.PROPOSED_REPLACEMENT
        else: raise ValueError('PLAN_PROTECTION_BINDING_CONFLICT')
        if op is not None and action not in (PlanAction.NO_CHANGE,PlanAction.PROPOSED_FILL,PlanAction.PROPOSED_REPLACEMENT):
            raise ValueError('PLAN_OPERATION_NOT_APPLICABLE')
        if not cell.formatting_inventory_complete: codes.add('FORMATTING_INVENTORY_COMPLETION_REQUIRED')
        if action in (PlanAction.PROPOSED_FILL,PlanAction.PROPOSED_REPLACEMENT): codes.add('FINAL_PLAN_AUTHORIZATION_REQUIRED')
        entries.append(PlanEntry(d,m.status,rm.status,m.sources,p.protection,action,a,value,op,p.diagnostics,tuple(sorted(codes))))
    if seen!=set(resolved) or not set(operations).issubset(seen): raise ValueError('PLAN_DESTINATION_COVERAGE_CONFLICT')
    codes={'DRY_RUN_ONLY','FINAL_PLAN_AUTHORIZATION_REQUIRED','OUTPUT_PATH_BINDING_REQUIRED','PRESERVATION_GATE_REQUIRED'}
    if r.response_omissions: codes.add('RESPONSE_OMISSION_APPROVAL_REQUIRED')
    if r.absent_slots: codes.add('ABSENT_MARKER_SLOT_REVIEW_REQUIRED')
    if r.ambiguous_slots: codes.add('AMBIGUOUS_MARKER_SLOT_REVIEW_REQUIRED')
    if not grant: codes.add('NO_EXECUTION_GRANT')
    if any(e.resolved_status is not MappingStatus.MATCHED for e in entries): codes.add('UNRESOLVED_STATISTICAL_DESTINATIONS')
    plan=PopulationPlan(resolution.catalog.destination_catalog.workbook_sha256,tuple(sorted(resolution.catalog.panel_sha256)),
        resolution.mapping_digest,mode,auth.state,grant,resolution.batches,tuple(entries),r.response_omissions,r.absent_slots,r.ambiguous_slots,tuple(sorted(codes)))
    # Exercise deterministic serialization before returning. No external output.
    _=plan.digest
    pop=r.distributions.population
    manifest=pop.identity.template.manifest;assert manifest is not None
    verify_fingerprint(template_item,manifest,limits)
    expected={p.manifest.sha256:p.manifest for p in pop.identity.source_index.panels if p.manifest is not None}
    observed=set()
    for item in panel_items:
        sha=inspect_workbook(item,limits).sha256
        if sha in observed or sha not in expected: raise ValueError('PLAN_PANEL_BINDING_CONFLICT')
        verify_fingerprint(item,expected[sha],limits);observed.add(sha)
    if observed!=set(expected): raise ValueError('PLAN_PANEL_BINDING_CONFLICT')
    clock=_clock(now)
    if any(not b.issued_at<=clock<b.expires_at for b in batches) or (grant is not None and not grant.issued_at<=clock<grant.expires_at):
        raise ValueError('PLAN_APPROVAL_NOT_CURRENT')
    # Read-only replay check after construction; not a guarantee of exclusivity.
    if grant is not None:
        assert ledger is not None
        ledger._check_or_reserve(grant,False,now,min((grant.expires_at,*(b.expires_at for b in batches))),max((grant.issued_at,*(b.issued_at for b in batches))))
    return plan
