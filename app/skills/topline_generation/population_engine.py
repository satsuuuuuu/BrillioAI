"""TG-06.10 trusted in-process orchestration, no live routing or production writes."""
from __future__ import annotations
from dataclasses import dataclass
from .contracts import ValidationState
from .destination_protection import ProcessingMode
from .input_validation import DEFAULT_LIMITS
from .mapping_engine import MappingClaims, MappingExecution, map_workbooks
from .population_plan import PopulationPlan
from .population_audit import PopulationAudit,audit_preview,audit_publication
from .compact_audit import compact_audit_bytes
from .output_transaction import PublicationReceipt,_publish_synthetic_preview

@dataclass(frozen=True,slots=True)
class PopulationPreview:
    mapping: MappingExecution
    plan: PopulationPlan
    audit: PopulationAudit
    compact_manifest: bytes
    @property
    def reporting_ready(self):return False
    @property
    def write_authorized(self):return False

@dataclass(frozen=True,slots=True)
class AuditedPublication:
    receipt: PublicationReceipt
    audit: PopulationAudit
    compact_manifest: bytes
    @property
    def reporting_ready(self):return False

class PublishedAuditError(RuntimeError):
    """Publication committed; caller must reconcile using the retained receipt."""
    def __init__(self,receipt):
        super().__init__('PUBLICATION_COMMITTED_AUDIT_INCOMPLETE')
        self.receipt=receipt


def preview_mapped(template_item,panel_items,execution,batches=(),mode=ProcessingMode.VALIDATE_ONLY,grant=None,**kwargs):
    if not isinstance(execution,MappingExecution) or execution.execution_status is not ValidationState.PASS or not execution.fingerprint_verified:
        raise ValueError('POPULATION_MAPPING_NOT_ACCEPTED')
    plan,audit=audit_preview(template_item,panel_items,execution,batches,mode,grant,**kwargs)
    return PopulationPreview(execution,plan,audit,compact_audit_bytes(audit))


def preview_workbooks(template_item,panel_items,*,claims=MappingClaims(),batches=(),mode=ProcessingMode.VALIDATE_ONLY,grant=None,limits=DEFAULT_LIMITS,**kwargs):
    execution=map_workbooks(template_item,panel_items,claims,limits)
    return preview_mapped(template_item,panel_items,execution,batches,mode,grant,limits=limits,**kwargs)


def _publish_and_audit_synthetic(template_item,panel_items,preview,permit,*,output_root,filename,
        trusted_reviewer_keys,trusted_issuer_keys,trusted_publication_keys,actor_id,job_id,output_intent_id,ledger,now=None,limits=DEFAULT_LIMITS):
    """Synthetic only. Existing publisher revalidates plan, keys and reservation.

    A post-commit audit failure is not a rollback; retain receipt for recovery.
    No combined workbook/manifest atomic transaction is claimed.
    """
    if not isinstance(preview,PopulationPreview):raise ValueError('POPULATION_PREVIEW_REQUIRED')
    keys=dict(trusted_reviewer_keys=trusted_reviewer_keys,trusted_issuer_keys=trusted_issuer_keys,trusted_publication_keys=trusted_publication_keys)
    receipt=_publish_synthetic_preview(template_item,panel_items,preview.mapping,preview.plan,permit,
        output_root=output_root,filename=filename,actor_id=actor_id,job_id=job_id,output_intent_id=output_intent_id,ledger=ledger,now=now,limits=limits,**keys)
    try:
        audit=audit_publication(template_item,panel_items,preview.mapping,preview.plan,permit,receipt,ledger=ledger,limits=limits,**keys)
        return AuditedPublication(receipt,audit,compact_audit_bytes(audit))
    except Exception as exc:raise PublishedAuditError(receipt) from exc
