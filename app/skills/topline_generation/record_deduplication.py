"""Conservative single-workbook consolidation of accepted extraction catalogs.

Table scope is deliberately retained. Cross-table candidates need approved
semantic equivalence; numerical equality is not such evidence. No reporting
approval, arithmetic, marker rewriting or source modification is performed.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass, replace
from .base_extraction import BaseCatalog, BaseRecord
from .contracts import (Metric, RespondentBase, SourceStatisticalRecord,
    SignificanceRecord, SubjectKind, ValidationState, ValueState)
from .statistical_extraction import StatisticalCatalog
from .significance_extraction import SignificanceCatalog, MarkerInterpretation


@dataclass(frozen=True, slots=True)
class DeduplicationIssue:
    code: str
    record_ids: tuple[str, ...]
    message: str


@dataclass(frozen=True, slots=True)
class DeduplicatedBase:
    canonical: RespondentBase
    members: tuple[BaseRecord, ...]


@dataclass(frozen=True, slots=True)
class DeduplicatedStatistic:
    canonical: SourceStatisticalRecord
    members: tuple[SourceStatisticalRecord, ...]


@dataclass(frozen=True, slots=True)
class DeduplicatedSignificance:
    canonical: SignificanceRecord
    members: tuple[SignificanceRecord, ...]
    interpretations: tuple[MarkerInterpretation, ...]


@dataclass(frozen=True, slots=True)
class CanonicalCatalog:
    workbook_id: str
    status: ValidationState
    extraction_status: ValidationState
    bases: tuple[DeduplicatedBase, ...]
    statistics: tuple[DeduplicatedStatistic, ...]
    significance: tuple[DeduplicatedSignificance, ...]
    issues: tuple[DeduplicationIssue, ...]
    # Original evidence stays accessible, including rejected records, XML tokens,
    # flags, legends, exclusions and upstream review diagnostics.
    source_bases: BaseCatalog
    source_statistics: StatisticalCatalog
    source_significance: SignificanceCatalog


def _value(v):
    return v.state, v.unit, v.normalized, v.raw if v.state is not ValueState.PRESENT else None


def _norm(s):
    return ' '.join(s.split()).casefold() if isinstance(s,str) else s


def _base_key(r):
    # RT label distinguishes different exported base types in the same scope.
    return r.base.scope, tuple(sorted({_norm(o.raw_label) for o in r.observations}))


def _base_signature(r):
    b=r.base
    return (b.kind,b.weighting_id,_value(b.value),r.metadata_resolved,
            frozenset(o.definition for o in r.observations))


def _base_link_signature(b):
    return b.scope,b.kind,b.weighting_id,_value(b.value)


def _locations(records):
    # Preserve selected primary location first; append other evidence stably.
    return tuple(dict.fromkeys(p for r in records for p in r.provenance))


def _worst(states):
    order={ValidationState.PASS:0,ValidationState.NOT_VALIDATED:1,
           ValidationState.REVIEW_REQUIRED:2,ValidationState.FAILED:3}
    return max(states,key=order.__getitem__)


def _group(rows,key):
    groups=defaultdict(list)
    for r in rows: groups[key(r)].append(r)
    return groups


def _ordered(rows,key):
    return tuple(sorted(rows,key=lambda r:(key(r),repr(r))))


def consolidate_records(bases: BaseCatalog, statistics: StatisticalCatalog,
                        significance: SignificanceCatalog) -> CanonicalCatalog:
    """Consolidate exact semantic identities; retain full original catalogs.

    Call once per fingerprint-verified panel. This pure function is deterministic
    with respect to input ordering of the derived records. It does not re-read
    files; the pipeline must reverify input fingerprints at its boundaries.
    """
    wid=bases.workbook_id
    if not wid or statistics.workbook_id!=wid or significance.workbook_id!=wid:
        raise ValueError('Catalog fingerprints must match.')
    issues=[]; bs=[]; ss=[]; ms=[]
    def issue(code,ids,message):
        issues.append(DeduplicationIssue(code,tuple(sorted(set(ids))),message))
    def result():
        extraction=ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS
        status=_worst((extraction,bases.status,statistics.status,significance.status,
                       *(r.canonical.validation for r in ss),*(r.canonical.validation for r in ms)))
        return CanonicalCatalog(wid,status,extraction,tuple(bs),tuple(ss),tuple(ms),
            tuple(sorted(set(issues),key=lambda i:(i.code,i.record_ids,i.message))),bases,statistics,significance)
    if any(c.extraction_status is not ValidationState.PASS for c in (bases,statistics,significance)):
        issue('PREREQUISITES_NOT_ACCEPTED',(),'Upstream extraction must pass before consolidation.')
        return result()
    if not bases.records or not statistics.records or not significance.records:
        issue('EMPTY_CATALOG',(),'Required extraction records are missing.');return result()
    if statistics.excluded_tables!=significance.excluded_tables:
        issue('EXCLUSION_MISMATCH',(),'Numerical and marker table exclusions disagree.');return result()
    def valid_loc(ps): return all(p.workbook_id==wid for p in ps)
    # Validate provenance, including marker flags and legends, before accepting any group.
    if (any(not valid_loc(r.base.provenance) or any(not valid_loc((o.location,o.label_location)) for o in r.observations) for r in bases.records)
        or any(not valid_loc(r.provenance) or r.base is not None and not valid_loc(r.base.provenance) for r in statistics.records)
        or any(not valid_loc(r.provenance) for r in significance.records)
        or any(not valid_loc((o.location,o.label_location)) for o in statistics.observations)
        or any(not valid_loc((o.location,o.label_location)) for o in bases.observations)
        or any(not valid_loc((o.location,o.statistic.location,o.statistic.label_location)) for o in significance.observations)
        or any(not valid_loc((x.location,)) for x in (*significance.flags,*significance.legends))):
        issue('FOREIGN_PROVENANCE',(),'A source location belongs to another workbook.');return result()
    scopes={(r.base.scope.project_id,r.base.scope.panel_id) for r in bases.records}|{(r.identity.scope.project_id,r.identity.scope.panel_id) for r in statistics.records}
    if len(scopes)!=1:
        issue('MIXED_PANEL_SCOPE',(),'One project/panel scope is required per workbook.');return result()
    bad_b={k for k,g in _group(bases.records,lambda r:r.base.base_id).items() if len({_base_key(r) for r in g})!=1}
    for k in bad_b: issue('BASE_ID_COLLISION',(k,),'Base ID identifies distinct scopes or labels.')
    base_alias={}; base_original={}; base_subjects={}
    for key,g in sorted(_group(bases.records,_base_key).items(),key=lambda p:repr(p[0])):
        ids=tuple(r.base.base_id for r in g)
        if bad_b.intersection(ids):continue
        if len({_base_signature(r) for r in g})!=1:
            issue('BASE_CONFLICT',ids,'Equivalent base identities disagree in value or methodology.');continue
        members=_ordered(g,lambda r:r.base.base_id) if len(g)>1 else tuple(g)
        if any(not r.observations for r in members):
            issue('BASE_EVIDENCE_MISSING',ids,'Base observation evidence is required.');continue
        first=members[0].base
        canonical=replace(first,provenance=_locations(tuple(r.base for r in members)))
        bs.append(DeduplicatedBase(canonical,members))
        for r in members:
            base_alias[r.base.base_id]=canonical;base_original[r.base.base_id]=r.base
            base_subjects[r.base.base_id]={
                (SubjectKind.PRODUCT,o.column.identity.product_code) if o.column.identity.product_code is not None
                else (SubjectKind.SHARED_GROUP,'column:'+_norm(str(o.column.identity.raw_label)))
                for member in members for o in member.observations}

    bad_s={k for k,g in _group(statistics.records,lambda r:r.record_id).items() if len({r.identity for r in g})!=1}
    for k in bad_s:issue('STATISTIC_ID_COLLISION',(k,),'Record ID identifies distinct statistical scopes.')
    bad_locations={loc for loc,g in _group(statistics.records,lambda r:r.provenance[0]).items() if len({r.identity for r in g})!=1}
    for loc in bad_locations:
        issue('PRIMARY_LOCATION_COLLISION',tuple(r.record_id for r in statistics.records if r.provenance[0]==loc),'One primary cell identifies distinct statistics.')
    stat_alias={}; originals={}
    for key,g in sorted(_group(statistics.records,lambda r:r.identity).items(),key=lambda p:repr(p[0])):
        ids=tuple(r.record_id for r in g)
        if bad_s.intersection(ids) or any(r.provenance[0] in bad_locations for r in g):continue
        if any(r.base is None or r.base.base_id not in base_alias or _base_link_signature(r.base)!=_base_link_signature(base_original[r.base.base_id]) for r in g):
            issue('BASE_LINK_UNRESOLVED',ids,'Statistical base does not match accepted base evidence.');continue
        if any((r.base.scope.project_id,r.base.scope.panel_id,r.base.scope.question_id,r.base.scope.table_id,r.base.scope.banner_path,r.base.scope.condition_id)!=(key.scope.project_id,key.scope.panel_id,key.scope.question_id,key.scope.table_id,key.scope.banner_path,key.scope.condition_id) for r in g):
            issue('BASE_SCOPE_MISMATCH',ids,'Base scope does not match statistic.');continue
        if any((key.scope.subject_kind,key.scope.subject_id) not in base_subjects[r.base.base_id] for r in g):
            issue('BASE_SUBJECT_MISMATCH',ids,'Base evidence does not include the statistic subject.');continue
        signatures={(_value(r.value),base_alias[r.base.base_id].base_id,_norm(r.question_label),_norm(r.response_label)) for r in g}
        if len(signatures)!=1:
            issue('STATISTIC_CONFLICT',ids,'Equivalent statistic identities disagree in value, unit, label or base.');continue
        members=_ordered(g,lambda r:r.record_id) if len(g)>1 else tuple(g)
        first=members[0]
        canonical=replace(first,base=base_alias[first.base.base_id],provenance=_locations(members),validation=_worst(r.validation for r in members))
        ss.append(DeduplicatedStatistic(canonical,members))
        for r in members:stat_alias[r.record_id]=canonical;originals[r.record_id]=r
    # Same non-table identity is only a candidate, never proof of equivalent table populations.
    def candidate(r):
        i=r.canonical.identity
        return replace(i,scope=replace(i.scope,table_id='candidate'))
    for group in _group(ss,candidate).values():
        if len({r.canonical.identity.scope.table_id for r in group})>1:
            issue('CROSS_TABLE_EQUIVALENCE_REQUIRED',tuple(r.canonical.record_id for r in group),'Different table identities retained; approved equivalence required.')
    marker_groups=_group(significance.records,lambda r:r.statistical_record_id)
    interpretations=_group(significance.interpretations,lambda r:r.statistical_record_id)
    applicable={Metric.PERCENTAGE,Metric.MEAN,Metric.STANDARD_DEVIATION,Metric.STANDARD_ERROR}
    for id in set(marker_groups)|set(interpretations):
        if id not in stat_alias or originals[id].identity.metric not in applicable:
            issue('ORPHAN_SIGNIFICANCE',(id,),'Marker or interpretation lacks an accepted applicable statistical record.')
        elif id not in marker_groups:
            issue('ORPHAN_INTERPRETATION',(id,),'Interpretation lacks an observed marker record.')
    for s in ss:
        first=s.canonical
        if first.identity.metric not in applicable:continue
        ids=tuple(sorted({r.record_id for r in s.members}))
        if any(id not in marker_groups for id in ids):
            issue('MISSING_SIGNIFICANCE',ids,'Every applicable original statistic needs an explicit marker state.');continue
        members=tuple(m for id in ids for m in _ordered(marker_groups[id],lambda r:r.statistical_record_id))
        if any(m.receiving_subject_id!=first.identity.scope.subject_id for m in members):
            issue('SIGNIFICANCE_SUBJECT_MISMATCH',ids,'Marker receiver does not match statistic.');continue
        def marker_signature(m):
            return (m.state,m.raw_marker,m.receiving_subject_id,m.comparison_group_id,m.referenced_subject_ids,m.confidence_legend)
        def interp_signature(id):
            return frozenset(replace(x,statistical_record_id=first.record_id) for x in interpretations.get(id,()))
        if len({marker_signature(m) for m in members})!=1 or len({interp_signature(id) for id in ids})!=1:
            issue('SIGNIFICANCE_CONFLICT',ids,'Equivalent markers or full comparison interpretations differ.');continue
        canonical=replace(members[0],statistical_record_id=first.record_id,provenance=_locations(members),validation=_worst(m.validation for m in members))
        ms.append(DeduplicatedSignificance(canonical,members,tuple(sorted(interp_signature(ids[0]),key=repr))))
    return result()
