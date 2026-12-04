"""TG-06.1: read-only population policy, not an authorization or write plan.

Consumes trusted in-process TG-05 results. No candidate selection, payload,
output path or approval token is accepted here. Recheck original fingerprints.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
from .contracts import ValidationState
from .destination_contracts import CellState, DestinationRecord, Eligibility, ValueKind
from .destination_protection import DestinationProtection, ProcessingMode, ProtectionPolicy
from .input_validation import DEFAULT_LIMITS, InputLimits, InputRole, WorkbookInput, inspect_workbook, verify_fingerprint
from .mapping_contracts import MappingCatalog, MappingRecord, MappingStatus
from .mapping_engine import MappingExecution, decision_digest
from .template_significance_inventory import MarkerSlot, SlotState

PASS, REVIEW = ValidationState.PASS, ValidationState.REVIEW_REQUIRED


class PopulationDisposition(StrEnum):
    INSPECT_ONLY = 'INSPECT_ONLY'
    PRESERVE = 'PRESERVE'
    BLOCKED = 'BLOCKED'
    REVIEW_REQUIRED = 'REVIEW_REQUIRED'


@dataclass(frozen=True, slots=True)
class PopulationPolicyRecord:
    mapping: MappingRecord
    mode: ProcessingMode
    protection: ProtectionPolicy
    disposition: PopulationDisposition
    diagnostics: tuple[str, ...]

    @property
    def destination_id(self) -> str:
        return self.mapping.destination.destination_id

    @property
    def write_authorized(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class PopulationPolicyCatalog:
    mapping: MappingCatalog
    mapping_digest: str
    mode: ProcessingMode
    records: tuple[PopulationPolicyRecord, ...]
    diagnostics: tuple[str, ...]
    absent_marker_parent_ids: tuple[str, ...]
    ambiguous_marker_parent_ids: tuple[str, ...]
    response_omission_count: int

    @property
    def status(self) -> ValidationState:
        return REVIEW

    @property
    def write_authorized(self) -> bool:
        return False


def _physical_clear(d: DestinationRecord) -> bool:
    # Structural restrictions only. Formatting preservation is a separate,
    # mandatory review gate, not implied by a conditional physical policy.
    c = d.cell
    return (c.merged is False and c.hidden is False and c.sheet_protected is False
            and c.locked is not None and c.style_id is not None and c.number_format is not None)


def _marker_policy(record: MappingRecord, slot: MarkerSlot, parent: DestinationProtection, mode: ProcessingMode) -> ProtectionPolicy:
    d = record.destination
    if mode is ProcessingMode.VALIDATE_ONLY:
        return ProtectionPolicy.INSPECT_ONLY
    if (slot.protection_reasons or parent.refresh_policy is ProtectionPolicy.BLOCKED
        or slot.state not in (SlotState.EXPLICIT_BLANK, SlotState.PRESENT)
        or slot.physical is None or not slot.physical.explicit
        or d.eligibility in (Eligibility.PROTECTED, Eligibility.EXCLUDED)
        or not _physical_clear(d)):
        return ProtectionPolicy.BLOCKED
    if d.cell.state is CellState.BLANK and slot.state is SlotState.EXPLICIT_BLANK:
        return ProtectionPolicy.CONDITIONAL_FILL
    if d.cell.state is CellState.TEXT and slot.state is SlotState.PRESENT:
        return (ProtectionPolicy.PRESERVE if mode is ProcessingMode.FILL_BLANKS
                else ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED)
    return ProtectionPolicy.BLOCKED


def assess_population_policy(template_item: WorkbookInput, panel_items: tuple[WorkbookInput, ...],
                             execution: MappingExecution,
                             mode: ProcessingMode = ProcessingMode.VALIDATE_ONLY,
                             limits: InputLimits = DEFAULT_LIMITS) -> PopulationPolicyCatalog:
    """Classify every physical destination under the requested mode.

    Structural protection is not approval. A REVIEW_REQUIRED disposition is
    never a write plan. This foundation rejects all MATCHED claims because the
    accepted TG-05 engine cannot produce authenticated matches yet.
    """
    if not isinstance(mode, ProcessingMode):
        raise ValueError('EXPLICIT_PROCESSING_MODE_REQUIRED')
    if (not isinstance(execution, MappingExecution) or execution.execution_status is not PASS
        or execution.reporting_status is not REVIEW or not execution.fingerprint_verified
        or execution.result is None or execution.decision_digest is None or execution.write_authorized):
        raise ValueError('ACCEPTED_MAPPING_EXECUTION_REQUIRED')
    expected_stages = ('input_validation','template_extraction','panel_extraction','shared_population',
                       'hedonics','just_right','distributions','reconciliation','catalog_integrity','fingerprint_verification')
    if tuple(s.name for s in execution.stages) != expected_stages or any(s.status is not PASS for s in execution.stages):
        raise ValueError('MAPPING_STAGE_INTEGRITY_CONFLICT')
    r = execution.result
    if execution.decision_digest != decision_digest(r):
        raise ValueError('MAPPING_DIGEST_CONFLICT')
    if (r.write_authorized or r.catalog.write_authorized or not r.catalog.records
        or any(m.status is MappingStatus.MATCHED or m.write_authorized for m in r.catalog.records)):
        raise ValueError('AUTHENTICATED_MATCH_RESOLUTION_NOT_IMPLEMENTED')
    pop = r.distributions.population
    if r.hedonics.population is not pop or r.jar.population is not pop:
        raise ValueError('POPULATION_BINDING_CONFLICT')
    t = pop.identity.template
    inventory, manifest = t.inventory, t.manifest
    if (inventory is None or manifest is None or t.extraction_status is not PASS
        or not t.fingerprint_verified or inventory.status is not PASS
        or r.catalog.destination_catalog != inventory.canonical
        or manifest.sha256 != r.catalog.destination_catalog.workbook_sha256):
        raise ValueError('TEMPLATE_BINDING_CONFLICT')
    if (template_item.role is not InputRole.TEMPLATE or not isinstance(panel_items, tuple)
        or not panel_items or len(panel_items)+1 > limits.max_inputs
        or any(p.role is not InputRole.PANEL for p in panel_items)):
        raise ValueError('INPUT_ROLE_OR_LIMIT')
    paths = [p.path.resolve() for p in (template_item, *panel_items)]
    if len(set(paths)) != len(paths):
        raise ValueError('DUPLICATE_INPUT_PATH')
    index = pop.identity.source_index
    expected = {}
    for p in index.panels:
        if p.manifest is None or p.manifest.sha256 in expected:
            raise ValueError('PANEL_BINDING_CONFLICT')
        expected[p.manifest.sha256] = p.manifest
    if set(expected) != set(r.catalog.panel_sha256) or len(expected) != len(panel_items):
        raise ValueError('PANEL_BINDING_CONFLICT')
    def fingerprints():
        verify_fingerprint(template_item, manifest, limits)
        seen = set()
        for p in panel_items:
            observed = inspect_workbook(p, limits)
            sha = observed.sha256
            if sha not in expected or sha in seen:
                raise ValueError('PANEL_BINDING_CONFLICT')
            verify_fingerprint(p, expected[sha], limits)
            seen.add(sha)
        if seen != set(expected):
            raise ValueError('PANEL_BINDING_CONFLICT')
    fingerprints()
    numerical = {a.destination_id:a for a in inventory.source.assessments}
    markers = {s.record.destination_id:s for s in inventory.slots if s.record is not None}
    dests = {m.destination.destination_id:m for m in r.catalog.records}
    if (len(numerical) != len(inventory.source.assessments)
        or len(markers) != sum(s.record is not None for s in inventory.slots)
        or set(numerical)&set(markers) or set(numerical)|set(markers) != set(dests)):
        raise ValueError('PROTECTION_COVERAGE_CONFLICT')
    if {s.numerical_destination_id for s in inventory.slots if s.state is SlotState.ABSENT} != {a.numerical.destination_id for a in r.absent_slots}:
        raise ValueError('ABSENT_SLOT_COVERAGE_CONFLICT')
    if {s.numerical_destination_id for s in inventory.slots if s.state is SlotState.AMBIGUOUS} != {a.numerical.destination_id for a in r.ambiguous_slots}:
        raise ValueError('AMBIGUOUS_SLOT_COVERAGE_CONFLICT')
    records = []
    for m in r.catalog.records:
        d = m.destination
        for ref in m.sources:
            index.resolve(ref)  # Exact original physical source membership.
        if d.value_kind is ValueKind.NUMERIC:
            a = numerical[d.destination_id]
            if a.physical.snapshot != d.cell:
                raise ValueError('NUMERICAL_PROTECTION_SNAPSHOT_CONFLICT')
            protection = a.policy(mode)
            if mode is not ProcessingMode.VALIDATE_ONLY and (d.eligibility in (Eligibility.PROTECTED, Eligibility.EXCLUDED) or not _physical_clear(d)):
                protection = ProtectionPolicy.BLOCKED
        else:
            s = markers[d.destination_id]
            if s.record != d or s.physical is None or s.physical.snapshot != d.cell or s.numerical_destination_id != d.associated_destination_id:
                raise ValueError('MARKER_PROTECTION_SNAPSHOT_CONFLICT')
            protection = _marker_policy(m,s,numerical[s.numerical_destination_id],mode)
        codes = set(m.diagnostics)
        codes.add('NO_EXECUTION_AUTHORIZATION')
        if not d.cell.formatting_inventory_complete:
            codes.add('FORMATTING_INVENTORY_COMPLETION_REQUIRED')
        if mode is ProcessingMode.VALIDATE_ONLY:
            disposition = PopulationDisposition.INSPECT_ONLY
            codes.add('VALIDATE_ONLY_NO_WRITES')
        elif protection is ProtectionPolicy.BLOCKED:
            disposition = PopulationDisposition.BLOCKED
            codes.add('DESTINATION_PROTECTION_BLOCKED')
        elif protection is ProtectionPolicy.PRESERVE:
            disposition = PopulationDisposition.PRESERVE
            codes.add('EXISTING_CONTENT_PRESERVED')
        elif m.status is MappingStatus.CONFLICT:
            disposition = PopulationDisposition.BLOCKED
            codes.add('MAPPING_CONFLICT_BLOCKED')
        else:
            disposition = PopulationDisposition.REVIEW_REQUIRED
            codes.add('AUTHENTICATED_EQUIVALENCE_REQUIRED')
            if protection is ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED:
                codes.add('EXPLICIT_REPLACEMENT_APPROVAL_REQUIRED')
        records.append(PopulationPolicyRecord(m,mode,protection,disposition,tuple(sorted(codes))))
    fingerprints()
    diagnostics = {'AUTHENTICATED_EQUIVALENCE_REQUIRED','NO_EXECUTION_AUTHORIZATION'}
    if inventory.preservation_status is not PASS: diagnostics.add('WORKBOOK_PRESERVATION_REVIEW_REQUIRED')
    if inventory.coverage_status is not PASS: diagnostics.add('TEMPLATE_COVERAGE_REVIEW_REQUIRED')
    if r.response_omissions: diagnostics.add('RESPONSE_OMISSION_APPROVAL_REQUIRED')
    if r.absent_slots: diagnostics.add('ABSENT_MARKER_SLOT_REVIEW_REQUIRED')
    if r.ambiguous_slots: diagnostics.add('AMBIGUOUS_MARKER_SLOT_REVIEW_REQUIRED')
    return PopulationPolicyCatalog(r.catalog,execution.decision_digest,mode,tuple(records),tuple(sorted(diagnostics)),
        tuple(sorted(a.numerical.destination_id for a in r.absent_slots)),
        tuple(sorted(a.numerical.destination_id for a in r.ambiguous_slots)),len(r.response_omissions))
