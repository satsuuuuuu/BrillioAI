"""TG-06.3: signed scope verification and durable single-use reservations.

Trusted backend inputs only. This is not a plan approval, output permit or
writer. No user-supplied key, clock, actor identity or ledger path is trusted.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
import hmac
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time
from typing import Mapping

from .contracts import ValidationState
from .destination_contracts import ValueKind
from .destination_protection import ProcessingMode, ProtectionPolicy
from .equivalence_resolution import (ApprovalBatch, EquivalenceResolution, _Evidence,
    _bytes, _digest, _sha, _text, resolve_equivalence)
from .input_validation import DEFAULT_LIMITS, InputLimits, WorkbookInput, inspect_workbook, verify_fingerprint
from .mapping_contracts import SourceReference
from .mapping_engine import MappingExecution
from .population_contracts import PopulationPolicyCatalog, PopulationDisposition, assess_population_policy

PASS = ValidationState.PASS
REVIEW = ValidationState.REVIEW_REQUIRED


class AuthorizationState(StrEnum):
    NO_GRANT = 'NO_GRANT'
    VERIFIED_SCOPE = 'VERIFIED_SCOPE'
    RESERVED_SCOPE = 'RESERVED_SCOPE'


@dataclass(frozen=True, slots=True)
class OperationBinding:
    destination_id: str
    source: SourceReference
    approval_digest: str
    evidence_digest: str
    snapshot_digest: str
    proposed_value_digest: str
    replace_existing: bool

    def __post_init__(self):
        if (not _text(self.destination_id) or not isinstance(self.source, SourceReference)
            or not all(_sha(s) for s in (self.approval_digest, self.evidence_digest,
                                        self.snapshot_digest, self.proposed_value_digest))
            or type(self.replace_existing) is not bool):
            raise ValueError('INVALID_OPERATION_BINDING')


@dataclass(frozen=True, slots=True)
class ExecutionScope:
    template_sha256: str
    panel_sha256: tuple[str, ...]
    mapping_digest: str
    resolution_digest: str
    mode: ProcessingMode
    operations: tuple[OperationBinding, ...]

    def __post_init__(self):
        if (not all(_sha(s) for s in (self.template_sha256,self.mapping_digest,self.resolution_digest))
            or not isinstance(self.panel_sha256,tuple) or not self.panel_sha256
            or not all(_sha(s) for s in self.panel_sha256)
            or tuple(sorted(set(self.panel_sha256))) != self.panel_sha256
            or not isinstance(self.mode,ProcessingMode) or self.mode is ProcessingMode.VALIDATE_ONLY
            or not isinstance(self.operations,tuple) or not 1<=len(self.operations)<=10000
            or not all(isinstance(o,OperationBinding) for o in self.operations)
            or tuple(sorted({o.destination_id for o in self.operations}))!=tuple(o.destination_id for o in self.operations)
            or (self.mode is ProcessingMode.FILL_BLANKS and any(o.replace_existing for o in self.operations))):
            raise ValueError('INVALID_EXECUTION_SCOPE')


@dataclass(frozen=True, slots=True)
class ExecutionGrant:
    grant_id: str
    issuer_id: str
    actor_id: str
    job_id: str
    output_intent_id: str
    issued_at: int
    expires_at: int
    scope: ExecutionScope
    signature: str

    def __post_init__(self):
        if (not all(_text(s) for s in (self.grant_id,self.issuer_id,self.actor_id,self.job_id,self.output_intent_id))
            or type(self.issued_at) is not int or type(self.expires_at) is not int
            or not 0<=self.issued_at<self.expires_at or self.expires_at-self.issued_at>900
            or not isinstance(self.scope,ExecutionScope) or not _sha(self.signature)):
            raise ValueError('INVALID_EXECUTION_GRANT')


def grant_message(grant: ExecutionGrant) -> bytes:
    return _bytes(('BR-DP-003/execution-scope/v1', grant.grant_id, grant.issuer_id,
        grant.actor_id,grant.job_id,grant.output_intent_id,grant.issued_at,grant.expires_at,grant.scope))


@dataclass(frozen=True, slots=True)
class AuthorizationAssessment:
    resolution: EquivalenceResolution
    policy: PopulationPolicyCatalog
    state: AuthorizationState
    grant: ExecutionGrant | None = None

    @property
    def status(self): return REVIEW

    @property
    def write_authorized(self): return False

    @property
    def verified_scope_count(self): return len(self.grant.scope.operations) if self.grant is not None else 0


class ReplayLedger:
    """Trusted local SQLite ledger. Provision once, never recreate on missing DB.

    A reservation burns both the grant ID and job ID, even if a later stage
    fails. SQLite unique constraints arbitrate concurrent reservations. Backend
    must protect the DB, journal, path and backups from deletion/rollback.
    """
    def __init__(self,path: Path):
        self.path=Path(path).absolute()

    @classmethod
    def initialize(cls,path: Path) -> ReplayLedger:
        ledger=cls(path)
        fd=os.open(ledger.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        try:
            with closing(ledger._connect()) as conn, conn:
                conn.execute('CREATE TABLE consumed (grant_id TEXT PRIMARY KEY NOT NULL, job_id TEXT UNIQUE NOT NULL, grant_digest TEXT NOT NULL, reserved_at INTEGER NOT NULL)')
        except BaseException:
            # Do not automatically replace/delete a ledger after failed initialization.
            raise
        return ledger

    def _connect(self):
        if self.path.is_symlink() or not self.path.is_file():
            raise ValueError('REPLAY_LEDGER_UNAVAILABLE')
        return sqlite3.connect(self.path.resolve().as_uri()+'?mode=rw',uri=True,timeout=5)

    def _check_or_reserve(self, grant: ExecutionGrant, reserve: bool, now: int | None, deadline: int, not_before: int):
        try:
            with closing(self._connect()) as conn:
                with conn:
                    if reserve:
                        conn.execute('BEGIN IMMEDIATE')
                    if conn.execute('SELECT 1 FROM consumed WHERE grant_id=? OR job_id=?',(grant.grant_id,grant.job_id)).fetchone():
                        raise ValueError('EXECUTION_GRANT_REPLAY')
                    clock=_clock(now)
                    if not not_before<=clock<deadline:
                        raise ValueError('EXECUTION_GRANT_NOT_CURRENT')
                    if reserve:
                        conn.execute('INSERT INTO consumed VALUES (?,?,?,?)', (grant.grant_id,grant.job_id,_digest(grant),clock))
        except sqlite3.IntegrityError as exc:
            raise ValueError('EXECUTION_GRANT_REPLAY') from exc
        except sqlite3.Error as exc:
            raise ValueError('REPLAY_LEDGER_UNAVAILABLE') from exc


def _clock(now):
    v=int(time.time()) if now is None else now
    if type(v) is not int or v<0: raise ValueError('INVALID_TRUSTED_CLOCK')
    return v


def _scope(execution,resolution,policy,destination_ids):
    if (not isinstance(destination_ids,tuple) or not destination_ids or len(destination_ids)>10000
        or not all(_text(d) for d in destination_ids) or len(set(destination_ids))!=len(destination_ids)):
        raise ValueError('EXPLICIT_SCOPE_REQUIRED')
    if policy.mode is ProcessingMode.VALIDATE_ONLY: raise ValueError('VALIDATE_ONLY_NO_GRANT')
    ev=_Evidence(execution); r=ev.r
    assert r is not None
    approved={a.selection.destination_id:a for a in resolution.approvals}
    records={p.destination_id:p for p in policy.records}
    ops=[]
    for did in sorted(destination_ids):
        p=records.get(did); a=approved.get(did)
        if p is None or a is None: raise ValueError('STATISTICAL_APPROVAL_REQUIRED')
        if p.disposition is not PopulationDisposition.REVIEW_REQUIRED or p.protection not in (ProtectionPolicy.CONDITIONAL_FILL,ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED):
            raise ValueError('EXECUTION_POLICY_BLOCKED')
        s=a.selection; d=p.mapping.destination
        # Exact proposed content, never a caller-supplied Excel value.
        if d.value_kind is ValueKind.NUMERIC:
            n=ev.numbers[(did,s.source.key)]
            if n.preview is None or n.compatibility is not PASS: raise ValueError('NUMERICAL_PREVIEW_REQUIRED')
            value=('numeric',n.preview,n.claim)
        else:
            c=next(c for c in ev.markers[did].candidates if c.reference==s.source)
            if c.marker is None or c.marker.raw_marker is None or c.claim is None: raise ValueError('PRESENT_MARKER_REQUIRED')
            # Until final-value verification exists, require all compared
            # numerical destinations in the same scope.
            parents={ev.markers[did].numerical.destination_id,*(t.numerical_destination_id for t in c.claim.targets)}
            if not parents.issubset(destination_ids): raise ValueError('MARKER_NUMERICAL_SCOPE_REQUIRED')
            value=('marker',c.marker.raw_marker,c.claim)
        ops.append(OperationBinding(did,s.source,a.approval_digest,s.evidence_digest,_digest(d.cell),_digest(value),p.protection is ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED))
    # Bind all review batches, complete resolved decisions and omission evidence;
    # recording omissions is not the same as approving them.
    digest=_digest(('resolution/v1',resolution.catalog,resolution.approvals,resolution.batches,
        r.response_omissions,r.absent_slots,r.ambiguous_slots,policy.diagnostics))
    return ExecutionScope(resolution.catalog.destination_catalog.workbook_sha256,
        tuple(sorted(resolution.catalog.panel_sha256)),resolution.mapping_digest,digest,policy.mode,tuple(ops))


def prepare_execution_scope(template_item: WorkbookInput,panel_items: tuple[WorkbookInput,...],
        execution: MappingExecution,batches: tuple[ApprovalBatch,...],mode: ProcessingMode,
        destination_ids: tuple[str,...],*,trusted_reviewer_keys: Mapping[str,bytes],
        now: int | None=None,limits: InputLimits=DEFAULT_LIMITS) -> ExecutionScope:
    """Trusted review helper. Produces a signable scope, not a grant."""
    policy=assess_population_policy(template_item,panel_items,execution,mode,limits)
    resolution=resolve_equivalence(template_item,panel_items,execution,batches,
        trusted_reviewer_keys=trusted_reviewer_keys,now=now,limits=limits)
    scope=_scope(execution,resolution,policy,destination_ids)
    if any(not b.issued_at<=_clock(now)<b.expires_at for b in batches): raise ValueError('APPROVAL_NOT_CURRENT')
    return scope


def assess_execution_authorization(template_item: WorkbookInput,panel_items: tuple[WorkbookInput,...],
        execution: MappingExecution,batches: tuple[ApprovalBatch,...]=(),
        mode: ProcessingMode=ProcessingMode.VALIDATE_ONLY,grant: ExecutionGrant | None=None,*,
        trusted_reviewer_keys: Mapping[str,bytes] | None=None,
        trusted_issuer_keys: Mapping[str,bytes] | None=None,
        actor_id: str | None=None,job_id: str | None=None,output_intent_id: str | None=None,
        ledger: ReplayLedger | None=None,reserve: bool=False,now: int | None=None,
        limits: InputLimits=DEFAULT_LIMITS) -> AuthorizationAssessment:
    """Reverify statistical approvals and exact scope; optionally reserve once.

    No workbook write authorization, even after successful reservation. The
    final plan/output/omission/preservation gates are separate future work.
    """
    clock=_clock(now)
    if type(reserve) is not bool: raise ValueError('INVALID_RESERVATION_MODE')
    if not isinstance(mode,ProcessingMode): raise ValueError('EXPLICIT_PROCESSING_MODE_REQUIRED')
    if grant is None:
        if reserve: raise ValueError('EXECUTION_GRANT_REQUIRED')
    else:
        if not isinstance(grant,ExecutionGrant): raise ValueError('INVALID_EXECUTION_GRANT')
        if mode is ProcessingMode.VALIDATE_ONLY or grant.scope.mode is not mode: raise ValueError('EXECUTION_MODE_CONFLICT')
        if (actor_id,job_id,output_intent_id)!=(grant.actor_id,grant.job_id,grant.output_intent_id): raise ValueError('EXECUTION_CONTEXT_CONFLICT')
        keys={} if trusted_issuer_keys is None else trusted_issuer_keys
        reviewers={} if trusted_reviewer_keys is None else trusted_reviewer_keys
        key=keys.get(grant.issuer_id)
        if (not isinstance(key,bytes) or len(key)<32 or any(isinstance(k,bytes) and hmac.compare_digest(key,k) for k in reviewers.values())
            or not hmac.compare_digest(hmac.new(key,grant_message(grant),'sha256').hexdigest(),grant.signature)):
            raise ValueError('EXECUTION_GRANT_AUTHENTICATION_FAILED')
        if not grant.issued_at<=clock<grant.expires_at: raise ValueError('EXECUTION_GRANT_NOT_CURRENT')
        if not isinstance(ledger,ReplayLedger): raise ValueError('REPLAY_LEDGER_REQUIRED')
        ledger._check_or_reserve(grant,False,now,grant.expires_at,grant.issued_at)
    policy=assess_population_policy(template_item,panel_items,execution,mode,limits)
    resolution=resolve_equivalence(template_item,panel_items,execution,batches,
        trusted_reviewer_keys=trusted_reviewer_keys,now=now,limits=limits)
    if grant is None: return AuthorizationAssessment(resolution,policy,AuthorizationState.NO_GRANT)
    scope=_scope(execution,resolution,policy,tuple(o.destination_id for o in grant.scope.operations))
    if scope!=grant.scope: raise ValueError('EXECUTION_SCOPE_BINDING_CONFLICT')
    # Bind the final verified scope to fresh input hashes, not filenames.
    r=execution.result; assert r is not None
    pop=r.distributions.population
    manifest=pop.identity.template.manifest; assert manifest is not None
    verify_fingerprint(template_item,manifest,limits)
    expected={p.manifest.sha256:p.manifest for p in pop.identity.source_index.panels if p.manifest is not None}
    seen=set()
    for item in panel_items:
        observed=inspect_workbook(item,limits)
        if observed.sha256 not in expected or observed.sha256 in seen: raise ValueError('PANEL_BINDING_CONFLICT')
        verify_fingerprint(item,expected[observed.sha256],limits);seen.add(observed.sha256)
    if seen!=set(expected): raise ValueError('PANEL_BINDING_CONFLICT')
    final_clock=_clock(now)
    if not grant.issued_at<=final_clock<grant.expires_at or any(not b.issued_at<=final_clock<b.expires_at for b in batches):
        raise ValueError('EXECUTION_GRANT_NOT_CURRENT')
    assert ledger is not None
    deadline=min((grant.expires_at,*(b.expires_at for b in batches)))
    not_before=max((grant.issued_at,*(b.issued_at for b in batches)))
    ledger._check_or_reserve(grant,reserve,now,deadline,not_before)
    return AuthorizationAssessment(resolution,policy,AuthorizationState.RESERVED_SCOPE if reserve else AuthorizationState.VERIFIED_SCOPE,grant)
