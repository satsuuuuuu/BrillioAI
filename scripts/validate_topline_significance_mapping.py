"""Read-only reference marker assessment; no comparison approvals."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import argparse
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import Metric, Unit, ValidationState, ValueState
from app.skills.topline_generation.destination_contracts import SectionKind, ValueKind
from app.skills.topline_generation.hedonics_mapping import HedonicScaleClaim, ScalePoint, assess_hedonics
from app.skills.topline_generation.jar_mapping import JarGroupClaim, assess_jar
from app.skills.topline_generation.distribution_mapping import assess_distributions
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, read_verified_snapshot, verify_fingerprint
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from app.skills.topline_generation.significance_mapping import assess_significance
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
    h=assess_hedonics(item,t,panels,batch,tuple(hclaims));collect(h);del h
    j=assess_jar(item,t,panels,batch,tuple(jclaims));collect(j);del j
    d=assess_distributions(item,t,panels,batch);collect(d);index=d.population.identity.source_index
    print(f'CANDIDATE RETRIEVAL: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    inventory=t.inventory
    if inventory is None: raise SystemExit('FAIL: Missing marker inventory.')
    ids={s.numerical_destination_id for s in inventory.slots}
    start=perf_counter()
    result=assess_significance(inventory,index,tuple((did,ref) for did,ref in pairs if did in ids))
    slots=Counter(a.slot.state.value for a in result.assessments)
    states=Counter(c.marker.state.value if c.marker is not None else 'MISSING_RECORD' for a in result.assessments for c in a.candidates)
    cross=Counter((a.slot.state.value,c.marker.state.value if c.marker else 'MISSING_RECORD') for a in result.assessments for c in a.candidates)
    codes=Counter(code for a in result.assessments for c in a.candidates for code in c.diagnostics)
    group_sizes=Counter(len(a.candidates) for a in result.assessments)
    print('SLOT STATES:',dict(slots),'PARENT CANDIDATE GROUP SIZES:',dict(group_sizes),flush=True)
    print('SOURCE MARKER STATES:',dict(states),'SLOT AND SOURCE STATES:',dict(cross),flush=True)
    print('DIAGNOSTICS:',dict(codes),flush=True)
    require(slots=={'EXPLICIT_BLANK':679,'PRESENT':9,'ABSENT':74} and group_sizes=={16:762},'Slot coverage.')
    require(states=={'VERIFIED_BLANK':6999,'PRESENT':841,'ABSENT':4352},'Reference source marker states.')
    require(cross[('ABSENT','PRESENT')]==50 and codes['EXISTING_MARKER_DELETION_NOT_AUTHORIZED']==84 and codes['EXISTING_MARKER_REPLACEMENT_APPROVAL_REQUIRED']==16,'Reference review counts.')
    require(all(a.status is ValidationState.REVIEW_REQUIRED and not a.write_authorized for a in result.assessments),'Review preserved.')
    require(all(not c.claim_consistent and c.claim is None for a in result.assessments for c in a.candidates),'No implicit comparison claim.')
    require(not result.write_authorized,'No writes.')
    print(f'MARKER ASSESSMENT: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    checks=Counter();errors=Counter();exact=0
    by_wid={wid:[] for wid in bindings}
    for a in result.assessments:
        for c in a.candidates: by_wid[c.statistic.workbook_sha256].append(c)
    for wid,(p,pr) in bindings.items():
        cc,ee=audit_source(p,pr);checks.update(cc);errors.update(ee)
        if pr.manifest is None: raise SystemExit('FAIL: Missing manifest.')
        cells=read_cells(read_verified_snapshot(p,pr.manifest))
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
    print('INDEPENDENT SOURCE XML CHECKS:',dict(checks),'CANDIDATE MARKER CELL CHECKS:',exact,'ERRORS:',dict(errors),flush=True)
    print('INDEPENDENT TEMPLATE XML CHECKS:',dict(tc),'ERRORS:',dict(te),flush=True)
    require(checks=={'numeric':85845,'marker':29632} and exact==15680 and tc=={'cell_snapshots':1738,'existing_numbers':294,'style_associations':1738,'existing_markers':9,'occupied_numeric_coverage':294,'package_parts':18} and not errors and not te,'Independent audit.')
    verify_fingerprint(item,m)
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.9 reference significance candidate assessment.')

if __name__=='__main__':main()
