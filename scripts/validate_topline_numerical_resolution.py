"""Read-only reference assessment. Unit claims here are test hypotheses only."""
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
from app.skills.topline_generation.numerical_resolution import UnitClaim, assess_numerical_units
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
    require(len(dests)==1050 and len(pairs)==14496 and len({did for did,_ in pairs})==906,'Reference coverage.')
    formats=Counter((dest.metric.value if dest.metric else 'NONE',dest.cell.number_format) for dest in dests.values())
    print('DESTINATION FORMATS:',dict(formats),flush=True)
    start=perf_counter();unclaimed=assess_numerical_units(catalog,index,tuple(pairs))
    require(all(r.preview is None and not r.write_authorized for r in unclaimed),'No implicit conversions.')
    claims=tuple(UnitClaim(m.sha256,r.destination.destination_id,r.source,r.original.unit,r.original.unit,('reference hypothesis; no approval',)) for r in unclaimed if r.original.unit in (Unit.PERCENT,Unit.SCALE_POINT))
    results=assess_numerical_units(catalog,index,tuple(pairs),claims)
    units=Counter(r.original.unit.value for r in results);states=Counter(r.compatibility.value for r in results)
    previews=sum(r.preview is not None for r in results)
    flags=Counter(c for r in results for c in r.diagnostics)
    print('SOURCE UNITS:',dict(units),'UNIT COMPATIBILITY:',dict(states),'EXACT PREVIEWS:',previews,flush=True)
    print('DIAGNOSTICS:',dict(flags),flush=True)
    require(len(claims)==12576 and previews==12576 and units=={'PERCENT':9888,'SCALE_POINT':2688,'UNKNOWN':1920},'Reference unit counts.')
    require(all(r.status is ValidationState.REVIEW_REQUIRED and not r.write_authorized for r in results),'Review preserved.')
    require(all(r.preview==r.original.normalized for r in results if r.preview is not None),'Exact unchanged storage hypothesis.')
    require(all(r.preview is None for r in results if r.original.unit is Unit.UNKNOWN),'Unknown source unit.')
    print(f'NUMERICAL ASSESSMENT: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    checks=Counter();errors=Counter();exact=0
    by_wid={wid:[] for wid in bindings}
    for r in results: by_wid[r.source.workbook_sha256].append(r)
    for wid,(p,pr) in bindings.items():
        c,e=audit_source(p,pr);checks.update(c);errors.update(e)
        if pr.manifest is None: raise SystemExit('FAIL: Missing manifest.')
        cells=read_cells(read_verified_snapshot(p,pr.manifest))
        for r in by_wid[wid]:
            loc=r.source.locations[0];kind,raw=cells[loc.worksheet].get(loc.coordinate,('',None))
            if r.original.state is not ValueState.PRESENT or kind!='n' or raw is None or raw!=r.original.raw or Decimal(raw)!=r.original.normalized:errors['CANDIDATE_TOKEN_MISMATCH']+=1
            exact+=1
        verify_fingerprint(p,pr.manifest)
    tc,te=audit_template(item,t)
    print('INDEPENDENT SOURCE XML CHECKS:',dict(checks),'CANDIDATE TOKEN CHECKS:',exact,'ERRORS:',dict(errors),flush=True)
    print('INDEPENDENT TEMPLATE XML CHECKS:',dict(tc),'ERRORS:',dict(te),flush=True)
    require(checks=={'numeric':85845,'marker':29632} and exact==14496 and not errors and not te,'Independent evidence audit.')
    verify_fingerprint(item,m)
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.8 reference numerical unit assessment.')

if __name__=='__main__':main()
