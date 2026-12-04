"""Read-only TG-05.11 integrated reference mapping; hypotheses are not approvals."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import argparse
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import Metric, Unit, ValidationState, ValueState, RespondentBase, SourceStatisticalRecord
from app.skills.topline_generation.destination_contracts import SectionKind, ValueKind
from app.skills.topline_generation.hedonics_mapping import HedonicScaleClaim, ScalePoint, assess_hedonics
from app.skills.topline_generation.jar_mapping import JarGroupClaim, assess_jar
from app.skills.topline_generation.distribution_mapping import assess_distributions
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, read_verified_snapshot, verify_fingerprint
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from app.skills.topline_generation.mapping_reconciliation import reconcile_mapping
from app.skills.topline_generation.mapping_engine import map_parsed, MappingClaims, decision_digest
from app.skills.topline_generation.numerical_resolution import UnitClaim
from app.skills.topline_generation.mapping_contracts import MappingStatus
from app.skills.topline_generation.contracts import MarkerState
from validate_topline_jar_mapping import REFERENCE_CATEGORIES, HEADERS
from validate_topline_panel_parser import audit_source, read_cells
from validate_topline_template_parser import audit_template


def require(ok,message):
    if not ok: raise SystemExit('FAIL: '+message)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('template',type=Path);ap.add_argument('panel_folder',type=Path)
    args=ap.parse_args();start=perf_counter()
    item=WorkbookInput(args.template,InputRole.TEMPLATE)
    panels=tuple(WorkbookInput(args.panel_folder/f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx',InputRole.PANEL) for i in range(1,4))
    t=parse_template(item);batch=parse_panels(panels);catalog=t.catalog;m=t.manifest
    if catalog is None or m is None: raise SystemExit('FAIL: Missing template evidence.')
    require(t.extraction_status is ValidationState.PASS and batch.extraction_status is ValidationState.PASS,'Extraction.')
    print(f'PANEL AND TEMPLATE EXTRACTION: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    dests={d.destination_id:d for d in catalog.records if d.value_kind is ValueKind.NUMERIC}
    questions=sorted({d.scope.question_id for d in dests.values() if d.section is SectionKind.HEDONICS and d.metric is not Metric.BASE and d.scope.question_id is not None})
    labels=('Like extremely','Like very much','Like slightly','Neither like nor dislike','Dislike slightly','Dislike very much','Dislike extremely')
    points=tuple(ScalePoint(label,Decimal(7-i)) for i,label in enumerate(labels))
    hclaims=[];jclaims=[];bindings={}
    for p,r in zip(panels,batch.panels):
        if r.manifest is None or r.catalog is None: raise SystemExit('FAIL: Missing panel evidence.')
        wid=r.manifest.sha256;bindings[wid]=(p,r)
        hclaims.extend(HedonicScaleClaim(m.sha256,wid,q,points,'Top 2 Box (NET)',('reference hypothesis; no approval',)) for q in questions)
        for q,ls in REFERENCE_CATEGORIES.items():
            jclaims.append(JarGroupClaim(m.sha256,wid,q,ls[:2],ls[2],ls[3:], 'Top 2 Box (NET)','Bottom 2 Box (NET)',HEADERS,(' / '.join(ls[:2]),ls[2],' / '.join(ls[3:])),('reference hypothesis; no approval',)))
    pairs=[]
    def collect(result):
        for a in result.assessments:
            require(a.status is ValidationState.REVIEW_REQUIRED and not a.write_authorized,'Upstream review.')
            for g in a.groups:
                require(len(g.candidates)==1,'Reference candidate group.')
                e=g.candidates[0];ref=e.reference
                if ref is None: raise SystemExit('FAIL: Missing reference.')
                require(result.population.identity.source_index.resolve(ref)==e,'Exact candidate membership.')
                pairs.append((a.destination_id,ref))
    start=perf_counter()
    baseline_start=start
    h=assess_hedonics(item,t,panels,batch,tuple(hclaims));collect(h)
    j=assess_jar(item,t,panels,batch,tuple(jclaims));collect(j)
    d=assess_distributions(item,t,panels,batch);collect(d);index=d.population.identity.source_index
    print(f'CANDIDATE RETRIEVAL: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    inventory=t.inventory
    if inventory is None: raise SystemExit('FAIL: Missing marker inventory.')
    ids={s.numerical_destination_id for s in inventory.slots}
    start=perf_counter()
    claims=[]
    for did,ref in pairs:
        entry=index.resolve(ref)
        if isinstance(entry.record,(RespondentBase,SourceStatisticalRecord)) and entry.record.value.unit in (Unit.PERCENT,Unit.SCALE_POINT):
            claims.append(UnitClaim(m.sha256,did,ref,entry.record.value.unit,entry.record.value.unit,('reference hypothesis; no approval',)))
    baseline=reconcile_mapping(t,h,j,d,tuple(claims))
    baseline_seconds=perf_counter()-baseline_start
    print(f'BASELINE MAPPING: PASS; seconds={baseline_seconds:.3f}',flush=True)
    integrated_start=perf_counter()
    execution=map_parsed(item,panels,t,batch,MappingClaims(tuple(hclaims),tuple(jclaims),tuple(claims)))
    integrated_seconds=perf_counter()-integrated_start
    print('INTEGRATED STAGES:',[(s.name,s.status.value,round(s.seconds,3),s.diagnostic) for s in execution.stages],flush=True)
    reconciled=execution.result
    if reconciled is None: raise SystemExit('FAIL: Integrated mapping returned no catalog.')
    require(execution.execution_status is ValidationState.PASS and execution.reporting_status is ValidationState.REVIEW_REQUIRED and execution.fingerprint_verified and not execution.write_authorized,'Integrated acceptance.')
    require(len(execution.stages)==10 and all(s.status is ValidationState.PASS for s in execution.stages),'Stage acceptance.')
    require(reconciled==baseline,'Full reconciliation evidence equivalence.')
    require(execution.decision_digest==decision_digest(baseline),'Decision digest equivalence.')
    require(reconciled.hedonics.population is reconciled.jar.population is reconciled.distributions.population,'Shared population identity.')
    print(f'INTEGRATED MAPPING: PASS; seconds={integrated_seconds:.3f}; baseline_seconds={baseline_seconds:.3f}',flush=True)
    print('FULL EVIDENCE EQUIVALENCE: PASS; SHARED POPULATION: PASS; DECISION DIGEST:',execution.decision_digest,flush=True)
    del baseline,h,j,d
    index=reconciled.distributions.population.identity.source_index
    result=reconciled.significance
    outcomes=Counter(r.status.value for r in reconciled.catalog.records)
    by_kind=Counter((r.destination.value_kind.value,r.status.value) for r in reconciled.catalog.records)
    print('MAPPING OUTCOMES:',dict(outcomes),'BY KIND:',dict(by_kind),flush=True)
    print('PHYSICAL DESTINATIONS:',len(reconciled.catalog.records),'PHYSICAL CANDIDATE REFERENCES:',sum(len(r.sources) for r in reconciled.catalog.records),flush=True)
    print('NUMERICAL CANDIDATES:',len(reconciled.numerical),'MARKER CANDIDATES:',sum(len(a.candidates) for a in result.assessments),flush=True)
    print('OMISSION RECORDS:',len(reconciled.response_omissions),'ABSENT SLOTS:',len(reconciled.absent_slots),'AMBIGUOUS SLOTS:',len(reconciled.ambiguous_slots),flush=True)
    print('ABSENT SLOT PRESENT MARKER OCCURRENCES:',sum(c.marker is not None and c.marker.state is MarkerState.PRESENT for a in reconciled.absent_slots for c in a.candidates),flush=True)
    require(outcomes=={'UNMATCHED':373,'AMBIGUOUS':1365} and by_kind=={('NUMERIC','UNMATCHED'):144,('NUMERIC','AMBIGUOUS'):906,('SIGNIFICANCE','AMBIGUOUS'):459,('SIGNIFICANCE','UNMATCHED'):229},'Reference mapping outcomes.')
    require(sum(len(r.sources) for r in reconciled.catalog.records)==21840,'Physical reference coverage.')
    require(len(reconciled.catalog.records)==1738 and len(reconciled.numerical)==14496,'Destination and numerical coverage.')
    require(len(reconciled.response_omissions)==192 and len(reconciled.absent_slots)==74 and not reconciled.ambiguous_slots,'Omission coverage.')
    require(not outcomes.get('MATCHED') and all(not r.write_authorized for r in reconciled.catalog.records) and not reconciled.write_authorized,'No approved matches or writes.')
    require(all(index.resolve(ref).reference==ref for r in reconciled.catalog.records for ref in r.sources),'All physical source references resolve.')
    require(sum(len(a.candidates) for a in result.assessments)==12192,'Marker candidate coverage.')
    require(sum(c.marker is not None and c.marker.state is MarkerState.PRESENT for a in reconciled.absent_slots for c in a.candidates)==50,'Marker omission evidence.')
    print('INTEGRATED RECONCILIATION INVENTORY: PASS',flush=True)
    checks=Counter();errors=Counter();exact=0;numeric_exact=0;omission_exact=0
    numeric_by_wid={wid:[] for wid in bindings}; omission_by_wid={wid:[] for wid in bindings}
    for n in reconciled.numerical: numeric_by_wid[n.source.workbook_sha256].append(n)
    for o in reconciled.response_omissions: omission_by_wid[o.source.key[0]].append(o)
    by_wid={wid:[] for wid in bindings}
    for a in result.assessments:
        for c in a.candidates: by_wid[c.statistic.workbook_sha256].append(c)
    for wid,(p,pr) in bindings.items():
        cc,ee=audit_source(p,pr);checks.update(cc);errors.update(ee)
        if pr.manifest is None: raise SystemExit('FAIL: Missing manifest.')
        cells=read_cells(read_verified_snapshot(p,pr.manifest))
        for n in numeric_by_wid[wid]:
            loc=n.source.locations[0];kind,raw=cells[loc.worksheet].get(loc.coordinate,('',None))
            if n.original.state is not ValueState.PRESENT or kind!='n' or raw is None or raw!=n.original.raw or Decimal(raw)!=n.original.normalized: errors['NUMERIC_CANDIDATE_TOKEN_MISMATCH']+=1
            numeric_exact+=1
        for o in omission_by_wid[wid]:
            ref=o.source.reference; r=o.source.record
            if ref is None or not isinstance(r,SourceStatisticalRecord): errors['OMISSION_SOURCE_MISSING']+=1;continue
            loc=ref.locations[0];kind,raw=cells[loc.worksheet].get(loc.coordinate,('',None))
            if r.value.state is not ValueState.PRESENT or kind!='n' or raw is None or raw!=r.value.raw or Decimal(raw)!=r.value.normalized: errors['OMISSION_TOKEN_MISMATCH']+=1
            omission_exact+=1
        for c in by_wid[wid]:
            marker=c.marker
            if marker is None: errors['MISSING_MARKER_RECORD']+=1;continue
            if marker.state is MarkerState.ABSENT:
                if c.reference is not None or marker.provenance:errors['INVENTED_MARKER_REFERENCE']+=1
                continue
            if c.reference is None or index.resolve(c.reference).record!=marker:errors['MARKER_REFERENCE_MISMATCH']+=1
            for loc in marker.provenance:
                kind,raw=cells[loc.worksheet].get(loc.coordinate,('n',None))
                if kind=='formula' or (raw or None)!=(marker.raw_marker or None):errors['MARKER_TOKEN_MISMATCH']+=1
                exact+=1
        verify_fingerprint(p,pr.manifest)
    tc,te=audit_template(item,t)
    print('INDEPENDENT SOURCE XML CHECKS:',dict(checks),'CANDIDATE MARKER CELL CHECKS:',exact,'NUMERICAL TOKEN CHECKS:',numeric_exact,'OMISSION TOKEN CHECKS:',omission_exact,'ERRORS:',dict(errors),flush=True)
    print('INDEPENDENT TEMPLATE XML CHECKS:',dict(tc),'ERRORS:',dict(te),flush=True)
    require(checks=={'numeric':85845,'marker':29632} and exact==15680 and numeric_exact==14496 and omission_exact==192 and tc=={'cell_snapshots':1738,'existing_numbers':294,'style_associations':1738,'existing_markers':9,'occupied_numeric_coverage':294,'package_parts':18} and not errors and not te,'Independent audit.')
    verify_fingerprint(item,m)
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.11 integrated reference mapping assessment.')

if __name__=='__main__':main()
