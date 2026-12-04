"""Read-only banner and base candidates. Explicit claims are not approvals."""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from .contracts import BaseKind, Metric, RespondentBase, StatisticalScope, Unit, ValidationState, ValueState
from .base_extraction import BaseObservation
from .destination_contracts import ValueKind
from .identity_equivalence import IdentityEquivalence, DestinationIdentity, assess_identity_equivalence
from .input_validation import DEFAULT_LIMITS, InputLimits, WorkbookInput, verify_fingerprint
from .mapping_contracts import SourceKind, SourceReference
from .panel_parser import PanelBatchResult
from .template_parser import TemplateParseResult

PASS, REVIEW, FAILED = ValidationState.PASS, ValidationState.REVIEW_REQUIRED, ValidationState.FAILED

@dataclass(frozen=True, slots=True)
class BaseCandidate:
    reference: SourceReference
    base: RespondentBase
    observations: tuple[BaseObservation, ...]
    metadata_resolved: bool
    product_codes: tuple[str, ...]

    @property
    def total_product_tried(self) -> bool:
        return bool(self.observations) and all(o.column.is_total_product_tried for o in self.observations)

@dataclass(frozen=True, slots=True)
class PopulationDefinition:
    """Fingerprint-bound claim for one question and base context."""
    template_sha256: str
    destination_id: str
    context_destination_id: str
    source: SourceReference
    scope: StatisticalScope
    kind: BaseKind
    unit: Unit
    weighting_id: str | None
    evidence_ids: tuple[str, ...]

    def __post_init__(self):
        if (not isinstance(self.evidence_ids, tuple) or not self.evidence_ids
                or any(not isinstance(x,str) or not x.strip() for x in self.evidence_ids)
                or len(set(self.evidence_ids)) != len(self.evidence_ids)):
            raise ValueError('POPULATION_DEFINITION_EVIDENCE_REQUIRED')
        if self.source.kind is not SourceKind.BASE:
            raise ValueError('POPULATION_DEFINITION_BASE_REQUIRED')

@dataclass(frozen=True, slots=True)
class PopulationAssessment:
    destination_id: str
    numerical_destination_id: str
    identity: DestinationIdentity
    question_id: str | None
    template_banner: tuple[str, ...]
    context_destination_ids: tuple[str, ...]
    candidates: tuple[BaseCandidate, ...]
    definition: PopulationDefinition | None
    definition_consistent: bool
    status: ValidationState
    diagnostics: tuple[str, ...]

    @property
    def write_authorized(self) -> bool:
        return False

@dataclass(frozen=True, slots=True)
class PopulationEquivalence:
    identity: IdentityEquivalence
    bases: tuple[BaseCandidate, ...]
    assessments: tuple[PopulationAssessment, ...]

    @property
    def status(self) -> ValidationState:
        return REVIEW

    @property
    def write_authorized(self) -> bool:
        return False


def assess_population_equivalence(template_item: WorkbookInput, template: TemplateParseResult,
        panel_items: tuple[WorkbookInput, ...], batch: PanelBatchResult,
        definitions: tuple[PopulationDefinition, ...] = (),
        limits: InputLimits = DEFAULT_LIMITS) -> PopulationEquivalence:
    """Retain all exact question/product candidates, not a chosen denominator.

    Explicit claims are consistency checked only. No cross-question or shared
    population approval, no inference from equal counts, no statistical selection.
    """
    identity = assess_identity_equivalence(template_item, template, panel_items, batch, limits)
    inventory, manifest = template.inventory, template.manifest
    if inventory is None or manifest is None:
        raise ValueError('TEMPLATE_EVIDENCE_MISSING')
    index = identity.source_index
    bases = []
    buckets = defaultdict(list)
    for panel in index.panels:
        cat = panel.catalog
        if cat is None:
            raise ValueError('BASE_CATALOG_MISSING')
        for row in cat.bases:
            b = row.canonical
            entry = index.entries[(cat.workbook_id, SourceKind.BASE, b.base_id)]
            ref = entry.reference
            obs = tuple(o for m in row.members for o in m.observations)
            if (ref is None or entry.record != b or not obs
                    or any(o.question_id != b.scope.question_id or str(o.table_number) != b.scope.table_id
                           or o.column.banner_path != b.scope.banner_path or o.location.workbook_id != cat.workbook_id
                           for o in obs)):
                raise ValueError('BASE_EVIDENCE_MISMATCH')
            codes = tuple(sorted({o.column.identity.product_code for o in obs if o.column.identity.product_code is not None}))
            c = BaseCandidate(ref,b,obs,all(m.metadata_resolved for m in row.members),codes)
            bases.append(c)
            for code in codes:
                buckets[(cat.workbook_id,b.scope.project_id,b.scope.panel_id,b.scope.question_id,code)].append(c)
    bases.sort(key=lambda x:x.reference.key)
    if len(bases) != sum(k[1] is SourceKind.BASE for k in index.entries):
        raise ValueError('BASE_INDEX_COVERAGE')
    for bucket in buckets.values():
        bucket.sort(key=lambda x:x.reference.key)
    dcat = inventory.source.source
    numeric = {d.record.destination_id:d for d in dcat.destinations}
    identities = {d.destination_id:d for d in identity.destinations}
    contexts = defaultdict(list)
    for d in numeric.values():
        if d.request.metric is Metric.BASE:
            contexts[(d.section_id,d.request.column)].append(d.record.destination_id)
    supplied = {}
    for definition in definitions:
        if (not isinstance(definition,PopulationDefinition) or definition.template_sha256 != manifest.sha256
                or definition.destination_id not in numeric or definition.destination_id in supplied):
            raise ValueError('FOREIGN_OR_DUPLICATE_POPULATION_DEFINITION')
        supplied[definition.destination_id] = definition
    outcomes = {}
    for did,d in numeric.items():
        idn = identities[did]; col = idn.column; q = d.request.question_id
        ctx = tuple(contexts[(d.section_id,d.request.column)])
        prod = col.source_product
        candidates = () if q is None or prod is None else tuple(buckets.get((prod.workbook_id,
            col.project.source_project_id,prod.panel_id,q,prod.code),()))
        diagnostics = list(idn.diagnostics)
        diagnostics.append('FULL_BANNER_EQUIVALENCE_REQUIRED' if d.record.scope.banner_path else 'TEMPLATE_BANNER_DEFINITION_REQUIRED')
        if q is None:
            diagnostics.append('QUESTION_BASE_CONTEXT_ASSOCIATION_REQUIRED')
        elif not candidates:
            diagnostics.append('NO_EXACT_QUESTION_PRODUCT_BASE')
        if not ctx:
            diagnostics.append('TEMPLATE_BASE_CONTEXT_MISSING')
        elif len(ctx)>1:
            diagnostics.append('CONDITIONAL_CONTEXT_ASSOCIATION_REQUIRED')
        diagnostics.append('POPULATION_CONDITION_DEFINITION_REQUIRED')
        if not candidates or any(not c.metadata_resolved or c.base.kind is BaseKind.UNKNOWN for c in candidates):
            diagnostics.append('BASE_WEIGHTING_ELIGIBILITY_REQUIRED')
        definition = supplied.get(did); consistent = False
        if definition is not None:
            resolved = index.resolve(definition.source)
            selected = next((c for c in candidates if c.reference==definition.source),None)
            if (selected is None or resolved.record != selected.base or definition.context_destination_id not in ctx
                    or q is None or idn.status is not PASS or d.record.scope.subject_id is None
                    or selected.base.scope.subject_id != d.record.scope.subject_id
                    or selected.base.scope.subject_kind != d.record.scope.subject_kind
                    or selected.base.scope != definition.scope or selected.base.kind is not definition.kind
                    or selected.base.value.unit is not definition.unit or selected.base.weighting_id != definition.weighting_id):
                raise ValueError('POPULATION_DEFINITION_CONFLICT')
            if numeric[definition.context_destination_id].request.question_id not in (None,q):
                raise ValueError('POPULATION_CONTEXT_QUESTION_CONFLICT')
            if (not selected.metadata_resolved or selected.base.kind is BaseKind.UNKNOWN
                    or selected.base.value.unit is Unit.UNKNOWN or selected.base.value.state is not ValueState.PRESENT):
                diagnostics.append('SOURCE_POPULATION_METADATA_UNRESOLVED')
            else:
                consistent = True
            diagnostics.append('POPULATION_DEFINITION_APPROVAL_REQUIRED')
        outcomes[did] = PopulationAssessment(did,did,idn,q,d.record.scope.banner_path,ctx,candidates,
            definition,consistent,FAILED if idn.status is FAILED else REVIEW,tuple(dict.fromkeys(diagnostics)))
    claimed = defaultdict(set)
    for d in supplied.values():
        claimed[d.context_destination_id].add(d.source.key)
    if any(len(keys)>1 for keys in claimed.values()):
        raise ValueError('CROSS_QUESTION_OR_BASE_CONTEXT_CONFLICT')
    ordered = []
    for rec in inventory.canonical.records:
        if rec.value_kind is ValueKind.NUMERIC:
            ordered.append(outcomes[rec.destination_id]); continue
        parent = rec.associated_destination_id
        if parent is None or parent not in outcomes:
            raise ValueError('MARKER_POPULATION_PARENT_MISSING')
        a = outcomes[parent]
        if identities[rec.destination_id].column != a.identity.column:
            raise ValueError('MARKER_POPULATION_IDENTITY_CONFLICT')
        ordered.append(PopulationAssessment(rec.destination_id,parent,identities[rec.destination_id],a.question_id,
            a.template_banner,a.context_destination_ids,a.candidates,a.definition,a.definition_consistent,a.status,a.diagnostics))
    verify_fingerprint(template_item,manifest,limits)
    for item,p in zip(panel_items,batch.panels):
        if p.manifest is None: raise ValueError('PANEL_MANIFEST_MISSING')
        verify_fingerprint(item,p.manifest,limits)
    return PopulationEquivalence(identity,tuple(bases),tuple(ordered))
