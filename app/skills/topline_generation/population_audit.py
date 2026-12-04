"""TG-06.9 read-only audit evidence for trusted plans and synthetic publications.

Never reserves, signs, writes files or certifies reporting readiness. Historical
receipt verification requires original inputs, trusted keys and intact ledger.
"""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
import hmac
from pathlib import Path
import sqlite3
from contextlib import closing
from decimal import Decimal

from .contracts import ValidationState
from .destination_contracts import DestinationRecord, ValueKind
from .destination_protection import ProcessingMode, ProtectionPolicy
from .equivalence_resolution import ResolvedSelection, _Evidence, _bytes, _digest
from .execution_authorization import ReplayLedger, grant_message, prepare_execution_scope
from .input_validation import DEFAULT_LIMITS, inspect_workbook, read_verified_snapshot, verify_fingerprint
from .mapping_contracts import SourceReference, MappingStatus
from .population_plan import PopulationPlan, PlanAction, build_population_plan
from .numerical_population import _stage_numeric_preview
from .significance_population import _stage_mixed_preview
from .output_transaction import PublicationPermit, PublicationReceipt, _permit, _plain, _root_identity
from .source_index import IndexedSource
from .distribution_mapping import OmittedResponse
from .significance_mapping import MarkerAssessment, MarkerCandidate
from .numerical_resolution import NumericalResolution
import stat

CHANGES=(PlanAction.PROPOSED_FILL,PlanAction.PROPOSED_REPLACEMENT)

@dataclass(frozen=True,slots=True)
class CellAudit:
    destination: DestinationRecord
    action: PlanAction
    protection: ProtectionPolicy
    original_status: MappingStatus
    resolved_status: MappingStatus
    candidates: tuple[SourceReference,...]
    approval: ResolvedSelection | None
    selected_source: IndexedSource | None
    selected_evidence: NumericalResolution | MarkerCandidate | None
    proposed: Decimal | str | None
    stored_observed: bool
    stored: str | bool | None
    changed: bool
    operation_digest: str | None
    diagnostics: tuple[str,...]

    @property
    def destination_id(self):return self.destination.destination_id

@dataclass(frozen=True,slots=True)
class PublicationEvidence:
    output_path: str
    output_sha256: str
    permit_digest: str
    publisher_id: str
    grant_id: str
    job_id: str
    reserved_at: int
    modifications: int
    cleanup_pending: bool

@dataclass(frozen=True,slots=True)
class PopulationAudit:
    template_sha256: str
    panel_sha256: tuple[str,...]
    mapping_digest: str
    plan_digest: str
    mode: ProcessingMode
    grant_digest: str | None
    grant_identity: tuple[str,str,str,str,str] | None
    approval_batches: tuple[tuple[str,str,str],...]
    entries: tuple[CellAudit,...]
    response_omissions: tuple[OmittedResponse,...]
    absent_slots: tuple[MarkerAssessment,...]
    ambiguous_slots: tuple[MarkerAssessment,...]
    diagnostics: tuple[str,...]
    publication: PublicationEvidence | None

    @property
    def digest(self):return _digest(('BR-DP-003/population-audit/v1',self))
    @property
    def status(self):return ValidationState.REVIEW_REQUIRED
    @property
    def reporting_ready(self):return False
    @property
    def write_authorized(self):return False
    @property
    def modification_count(self):return sum(e.changed for e in self.entries)


def audit_manifest_bytes(audit: PopulationAudit) -> bytes:
    """Canonical typed JSON envelope; caller owns protected storage/export."""
    if not isinstance(audit,PopulationAudit):raise ValueError('AUDIT_REQUIRED')
    return _bytes(('BR-DP-003/population-audit-manifest/v1',audit.digest,audit))


def _assemble(execution,plan,stage=None,publication=None):
    ev=_Evidence(execution);r=ev.r
    assert r is not None
    if (execution.execution_status is not ValidationState.PASS or not execution.fingerprint_verified
            or execution.decision_digest!=plan.mapping_digest
            or plan.template_sha256!=r.catalog.destination_catalog.workbook_sha256
            or plan.panel_sha256!=tuple(sorted(r.catalog.panel_sha256))
            or (plan.response_omissions,plan.absent_slots,plan.ambiguous_slots)!=(r.response_omissions,r.absent_slots,r.ambiguous_slots)):
        raise ValueError('AUDIT_MAPPING_CONFLICT')
    if (stage is None)!=(publication is None):raise ValueError('AUDIT_PUBLICATION_CONFLICT')
    records=() if stage is None else (stage.records if hasattr(stage,'records') else (*stage.numerical_records,*stage.marker_records))
    changes={m.destination_id:m for m in records}
    if len(changes)!=len(records) or (stage is not None and set(changes)!={e.destination_id for e in plan.entries if e.action in CHANGES}):
        raise ValueError('AUDIT_MODIFICATION_COVERAGE_CONFLICT')
    entries=[];seen=set();locations=set()
    for e in sorted(plan.entries,key=lambda x:x.destination_id):
        d=e.destination;c=d.cell;did=e.destination_id;loc=(c.location.worksheet,c.location.coordinate)
        m=ev.records.get(did)
        if m is None or did in seen or loc in locations or (m.destination,m.status,m.sources)!=(d,e.original_status,e.candidates):
            raise ValueError('AUDIT_DESTINATION_CONFLICT')
        seen.add(did);locations.add(loc)
        for candidate in e.candidates:ev.index.resolve(candidate)
        source=None;selected_evidence=None
        if e.approval is not None:
            a=e.approval.selection
            if a.destination_id!=did or a.source not in e.candidates or e.resolved_status is not MappingStatus.MATCHED:
                raise ValueError('AUDIT_APPROVAL_CONFLICT')
            source=ev.index.resolve(a.source)
            if d.value_kind is ValueKind.NUMERIC:
                selected_evidence=ev.numbers[(did,a.source.key)]
            else:
                matches=[x for x in ev.markers[did].candidates if x.reference==a.source]
                if len(matches)!=1:raise ValueError("AUDIT_MARKER_EVIDENCE_CONFLICT")
                selected_evidence=matches[0]
        elif e.resolved_status is MappingStatus.MATCHED:raise ValueError('AUDIT_APPROVAL_CONFLICT')
        record=changes.get(did)
        if record is not None and ((record.worksheet,record.coordinate,record.before)!=(*loc,c.raw) or source is None):
            raise ValueError('AUDIT_STORED_VALUE_CONFLICT')
        # For unchanged destinations, complete package preservation was verified
        # by staging; original snapshot is the observed retained content.
        entries.append(CellAudit(d,e.action,e.protection,e.original_status,e.resolved_status,e.candidates,e.approval,source,selected_evidence,
            e.proposed_value,stage is not None,record.stored if record is not None else (c.raw if stage is not None else None),
            record is not None,_digest(e.operation) if e.operation is not None else None,
            tuple(sorted(set((*e.diagnostics,*e.upstream_diagnostics))))))
    if seen!=set(ev.records):raise ValueError('AUDIT_DESTINATION_COVERAGE_CONFLICT')
    return PopulationAudit(plan.template_sha256,plan.panel_sha256,plan.mapping_digest,plan.digest,plan.mode,
        _digest(plan.grant) if plan.grant is not None else None,
        (plan.grant.grant_id,plan.grant.issuer_id,plan.grant.actor_id,plan.grant.job_id,plan.grant.output_intent_id) if plan.grant is not None else None,        tuple(sorted((b.approval_id,b.reviewer_id,_digest(b)) for b in plan.batches)),tuple(entries),
        plan.response_omissions,plan.absent_slots,plan.ambiguous_slots,plan.diagnostics,publication)


def audit_preview(template_item,panel_items,execution,batches=(),mode=ProcessingMode.VALIDATE_ONLY,grant=None,**kwargs):
    """Build a freshly verified preview and its audit. No stored-value claims."""
    plan=build_population_plan(template_item,panel_items,execution,batches,mode,grant,**kwargs)
    return plan,_assemble(execution,plan)


def _reservation(ledger,grant):
    if not isinstance(ledger,ReplayLedger) or not stat.S_ISREG(_plain(ledger.path).st_mode):raise ValueError('AUDIT_LEDGER_REQUIRED')
    try:
        with closing(sqlite3.connect(ledger.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            row=db.execute('SELECT grant_id,job_id,grant_digest,reserved_at FROM consumed WHERE grant_id=? OR job_id=?',(grant.grant_id,grant.job_id)).fetchall()
    except sqlite3.Error as exc:raise ValueError('AUDIT_LEDGER_UNAVAILABLE') from exc
    if len(row)!=1 or row[0][:3]!=(grant.grant_id,grant.job_id,_digest(grant)) or type(row[0][3]) is not int:
        raise ValueError('AUDIT_RESERVATION_CONFLICT')
    return row[0][3]


def audit_publication(template_item,panel_items,execution,plan,permit,receipt,*,ledger,
        trusted_reviewer_keys,trusted_issuer_keys,trusted_publication_keys,limits=DEFAULT_LIMITS):
    """Verify historical synthetic receipt and output; does not renew a grant.

    Reservation time is evidence of consumption, not an independently attested
    publication timestamp. Trusted backend supplies original receipt and keys.
    """
    if not isinstance(plan,PopulationPlan) or plan.grant is None or not isinstance(permit,PublicationPermit) or not isinstance(receipt,PublicationReceipt):
        raise ValueError('AUDIT_PUBLICATION_REQUIRED')
    g=plan.grant
    if (not isinstance(receipt.path,Path) or (receipt.plan_digest,receipt.staged_sha256,receipt.grant_id,receipt.job_id,receipt.modifications)!=(plan.digest,permit.staged_sha256,g.grant_id,g.job_id,plan.proposed_change_count)
            or not receipt.modifications or type(receipt.cleanup_pending) is not bool):raise ValueError('AUDIT_RECEIPT_CONFLICT')
    if not isinstance(ledger,ReplayLedger):raise ValueError('AUDIT_LEDGER_REQUIRED')
    target=receipt.path;identity=_root_identity(target.parent)
    if not stat.S_ISREG(_plain(target).st_mode):raise ValueError('AUDIT_OUTPUT_NOT_REGULAR')
    for path in (template_item.path,*(p.path for p in panel_items),ledger.path):
        if target.samefile(path):raise ValueError('AUDIT_OUTPUT_INPUT_ALIAS')
    reserved=_reservation(ledger,g)
    _permit(permit,plan,target,trusted_reviewer_keys,trusted_issuer_keys,trusted_publication_keys,reserved)
    key=trusted_issuer_keys.get(g.issuer_id)
    if (not isinstance(key,bytes) or len(key)<32 or any(isinstance(k,bytes) and hmac.compare_digest(k,key) for k in trusted_reviewer_keys.values())
            or not hmac.compare_digest(hmac.new(key,grant_message(g),'sha256').hexdigest(),g.signature)):
        raise ValueError('AUDIT_GRANT_SIGNATURE_INVALID')
    scope=prepare_execution_scope(template_item,panel_items,execution,plan.batches,plan.mode,
        tuple(o.destination_id for o in g.scope.operations),trusted_reviewer_keys=trusted_reviewer_keys,now=reserved,limits=limits)
    if scope!=g.scope:raise ValueError('AUDIT_SCOPE_CONFLICT')
    manifests=tuple(inspect_workbook(i,limits) for i in (template_item,*panel_items))
    if manifests[0].sha256!=plan.template_sha256 or tuple(sorted(m.sha256 for m in manifests[1:]))!=plan.panel_sha256:
        raise ValueError('AUDIT_INPUT_CONFLICT')
    source=read_verified_snapshot(template_item,manifests[0],limits)
    mixed=any(e.operation is not None and e.destination.value_kind is ValueKind.SIGNIFICANCE for e in plan.entries)
    stage=(_stage_mixed_preview if mixed else _stage_numeric_preview)(source,execution,plan,plan.digest)
    with target.open('rb') as stream:data=stream.read(limits.max_file_bytes+1)
    if (len(data)>limits.max_file_bytes or data!=stage.staged_bytes or sha256(data).hexdigest()!=permit.staged_sha256 or stage.plan_digest!=plan.digest):
        raise ValueError('AUDIT_OUTPUT_CONTENT_CONFLICT')
    for item,m in zip((template_item,*panel_items),manifests):verify_fingerprint(item,m,limits)
    if _root_identity(target.parent)!=identity:raise ValueError('AUDIT_OUTPUT_ROOT_CHANGED')
    evidence=PublicationEvidence(str(target),permit.staged_sha256,_digest(permit),permit.issuer_id,g.grant_id,g.job_id,reserved,receipt.modifications,receipt.cleanup_pending)
    audit=_assemble(execution,plan,stage,evidence)
    if audit.modification_count!=receipt.modifications:raise ValueError('AUDIT_MODIFICATION_COUNT_CONFLICT')
    return audit
