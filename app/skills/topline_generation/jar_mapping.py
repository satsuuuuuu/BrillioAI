"""Read-only JAR response group candidate discovery, not reporting approval.

A question-specific claim explicitly binds five source categories to three
reporting roles. Neither printed codes nor source row order prove membership.
Only exported nets and the explicit midpoint category are candidates.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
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
ROLES = ('JAR_UPPER', 'JAR_MIDPOINT', 'JAR_LOWER')


def _norm(raw: str) -> str:
    return ' '.join(raw.split()).casefold()


def _nonempty_strings(items, length=None):
    return (isinstance(items, tuple) and bool(items)
            and (length is None or len(items) == length)
            and all(isinstance(x,str) and _norm(x) for x in items))


@dataclass(frozen=True, slots=True)
class JarGroupClaim:
    """Unapproved 2/1/2 membership and meaning claim, scoped to one question.

    upper/lower are destination roles, not an inferred direction or intensity.
    `meanings` retains the question-specific interpretation of all three roles.
    Template header labels bind the intended roles to the actual printed text.
    """
    template_sha256: str
    panel_sha256: str
    question_id: str
    upper_members: tuple[str, str]
    midpoint: str
    lower_members: tuple[str, str]
    upper_export_label: str
    lower_export_label: str
    template_headers: tuple[str, str, str]
    meanings: tuple[str, str, str]
    evidence_ids: tuple[str, ...]

    def __post_init__(self):
        if any(not isinstance(x,str) or not re.fullmatch('[0-9a-f]{64}',x)
               for x in (self.template_sha256,self.panel_sha256)):
            raise ValueError('JAR_FINGERPRINT_REQUIRED')
        if not isinstance(self.question_id,str) or not re.fullmatch(r'Q[0-9]+(?:\.[0-9]+)*',self.question_id):
            raise ValueError('JAR_QUESTION_REQUIRED')
        if not _nonempty_strings(self.upper_members,2) or not _nonempty_strings(self.lower_members,2) or not _nonempty_strings((self.midpoint,),1):
            raise ValueError('JAR_EXPLICIT_2_1_2_MEMBERSHIP_REQUIRED')
        cats={_norm(x) for x in (*self.upper_members,self.midpoint,*self.lower_members)}
        if len(cats)!=5: raise ValueError('JAR_OVERLAPPING_GROUPS')
        if not _nonempty_strings((self.upper_export_label,self.lower_export_label),2):
            raise ValueError('JAR_EXPORTED_NET_LABEL_REQUIRED')
        nets={_norm(self.upper_export_label),_norm(self.lower_export_label)}
        if len(nets)!=2 or cats & nets: raise ValueError('JAR_NET_LABEL_CONFLICT')
        if not _nonempty_strings(self.template_headers,3) or len({_norm(x) for x in self.template_headers})!=3:
            raise ValueError('JAR_TEMPLATE_HEADERS_REQUIRED')
        if not _nonempty_strings(self.meanings,3): raise ValueError('JAR_QUESTION_SPECIFIC_MEANINGS_REQUIRED')
        if not _nonempty_strings(self.evidence_ids) or len(set(self.evidence_ids))!=len(self.evidence_ids):
            raise ValueError('JAR_EVIDENCE_REQUIRED')

    @property
    def key(self):
        return self.panel_sha256,self.question_id


@dataclass(frozen=True, slots=True)
class JarCandidates:
    base: BaseCandidate
    categories: tuple[IndexedSource,...]
    nets: tuple[IndexedSource,...]
    candidates: tuple[IndexedSource,...]
    claim: JarGroupClaim | None
    category_inventory_consistent: bool
    template_header_consistent: bool
    diagnostics: tuple[str,...]


@dataclass(frozen=True, slots=True)
class JarAssessment:
    destination_id: str
    role: str
    population: PopulationAssessment
    raw_template_header: str | None
    printed_code_tokens: tuple[str,...]
    groups: tuple[JarCandidates,...]
    diagnostics: tuple[str,...]

    @property
    def status(self) -> ValidationState:
        return ValidationState.FAILED if self.population.status is ValidationState.FAILED else REVIEW

    @property
    def write_authorized(self) -> bool: return False


@dataclass(frozen=True, slots=True)
class JarMapping:
    population: PopulationEquivalence
    assessments: tuple[JarAssessment,...]

    @property
    def status(self) -> ValidationState: return REVIEW

    @property
    def write_authorized(self) -> bool: return False


def _record(e: IndexedSource) -> SourceStatisticalRecord:
    if not isinstance(e.record,SourceStatisticalRecord): raise ValueError('JAR_STATISTICAL_RECORD_REQUIRED')
    return e.record


def _group(base: BaseCandidate, entries: tuple[IndexedSource,...], role: str,
           raw_header: str | None, claim: JarGroupClaim | None) -> JarCandidates:
    if role not in ROLES: raise ValueError('JAR_UNSUPPORTED_ROLE')
    categories=[]; nets=[]
    for e in entries:
        r=_record(e)
        if e.metric is not Metric.PERCENTAGE or r.base!=base.base or e.scope!=base.base.scope or e.key[0]!=base.reference.workbook_sha256:
            raise ValueError('JAR_STATISTIC_BASE_SCOPE_MISMATCH')
        if r.identity.response_kind is ResponseKind.CATEGORY: categories.append(e)
        elif r.identity.response_kind is ResponseKind.NET: nets.append(e)
    def label(e): return _norm(_record(e).response_label or '')
    diagnostics=[]; consistent=False; header_ok=False
    kind=categories if role=='JAR_MIDPOINT' else nets
    if claim is None:
        diagnostics.append('JAR_QUESTION_SPECIFIC_GROUP_DEFINITION_REQUIRED')
        chosen=kind # Unresolved alternatives only. No row-position inference.
    else:
        if claim.key!=(base.reference.workbook_sha256,base.base.scope.question_id): raise ValueError('JAR_CLAIM_SCOPE_MISMATCH')
        observed=[label(e) for e in categories]
        expected={_norm(x) for x in (*claim.upper_members,claim.midpoint,*claim.lower_members)}
        consistent=len(observed)==len(expected) and set(observed)==expected
        header_ok=raw_header is not None and _norm(raw_header)==_norm(claim.template_headers[ROLES.index(role)])
        if not consistent: diagnostics.append('JAR_CATEGORY_INVENTORY_CONFLICT')
        if not header_ok: diagnostics.append('JAR_TEMPLATE_HEADER_CONFLICT')
        target=(claim.upper_export_label,claim.midpoint,claim.lower_export_label)[ROLES.index(role)]
        chosen=[e for e in kind if label(e)==_norm(target)]
        diagnostics.append('JAR_GROUP_CLAIM_APPROVAL_REQUIRED')
        if role!='JAR_MIDPOINT': diagnostics.append('JAR_EXPORTED_NET_MEMBERSHIP_EVIDENCE_REQUIRED')
    if not chosen: diagnostics.append('JAR_NO_EXPORTED_CANDIDATE')
    if len(chosen)>1: diagnostics.append('JAR_MULTIPLE_CANDIDATES')
    if any(_record(e).value.state is not ValueState.PRESENT for e in chosen): diagnostics.append('JAR_VALUE_NOT_PRESENT')
    if any(_record(e).value.unit is not Unit.PERCENT for e in chosen): diagnostics.append('JAR_SOURCE_UNIT_REVIEW')
    if any(_record(e).value.normalized is not None and not 0<=_record(e).value.normalized<=100 for e in chosen):
        diagnostics.append('JAR_PERCENTAGE_RANGE_CONFLICT')
    return JarCandidates(base,tuple(categories),tuple(nets),tuple(chosen),claim,consistent,header_ok,tuple(dict.fromkeys(diagnostics)))


def assess_jar(template_item: WorkbookInput, template: TemplateParseResult,
        panel_items: tuple[WorkbookInput,...], batch: PanelBatchResult,
        claims: tuple[JarGroupClaim,...]=(), limits: InputLimits=DEFAULT_LIMITS) -> JarMapping:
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
        claims: tuple[JarGroupClaim,...]=()) -> JarMapping:
    """Internal path: only use a verified population from the current execution."""
    if pop.identity.template is not template: raise ValueError("POPULATION_TEMPLATE_BINDING_CONFLICT")
    manifest,inventory=template.manifest,template.inventory
    if manifest is None or inventory is None: raise ValueError('TEMPLATE_EVIDENCE_MISSING')
    index=pop.identity.source_index; stats=defaultdict(list)
    for e in index.entries.values():
        if e.key[1] is not SourceKind.STATISTIC or e.metric is not Metric.PERCENTAGE: continue
        r=_record(e)
        if r.base is None: raise ValueError('STATISTIC_BASE_MISSING')
        stats[(e.key[0],r.base.base_id)].append(e)
    pmap={a.destination_id:a for a in pop.assessments}
    targets=[d for d in inventory.source.source.destinations if d.record.section is SectionKind.JUST_RIGHT and d.request.requested_role in ROLES]
    admissible={(b.reference.workbook_sha256,b.base.scope.question_id) for d in targets for b in pmap[d.record.destination_id].candidates}
    supplied={}
    for c in claims:
        if not isinstance(c,JarGroupClaim) or c.template_sha256!=manifest.sha256 or c.key not in admissible or c.key in supplied:
            raise ValueError('JAR_FOREIGN_OR_DUPLICATE_CLAIM')
        supplied[c.key]=c
    outcomes=[]; cache={}
    for d in targets:
        a=pmap[d.record.destination_id]; req=d.request; role=req.requested_role
        if req.metric is not Metric.PERCENTAGE: raise ValueError('JAR_DESTINATION_METRIC_CONFLICT')
        groups=[]; diagnostics=list(a.diagnostics)
        for b in a.candidates:
            key=b.reference.key,role,req.raw_metric_label
            if key not in cache:
                sk=b.reference.workbook_sha256,b.base.base_id
                cache[key]=_group(b,tuple(stats.get(sk,())),role,req.raw_metric_label,supplied.get((sk[0],b.base.scope.question_id)))
            groups.append(cache[key]); diagnostics.extend(cache[key].diagnostics)
        if not groups: diagnostics.append('NO_POPULATION_CANDIDATES')
        diagnostics.append('DESTINATION_STORAGE_UNIT_REQUIRED')
        outcomes.append(JarAssessment(d.record.destination_id,role,a,req.raw_metric_label,req.printed_code_tokens,tuple(groups),tuple(dict.fromkeys(diagnostics))))
    return JarMapping(pop,tuple(outcomes))
