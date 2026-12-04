"""NERO R5 read-only distribution reference acceptance; aggregate output only."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
from io import BytesIO
import argparse
import re
import sys
from time import perf_counter
from openpyxl import load_workbook
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import Metric, RespondentBase, SourceStatisticalRecord, ValidationState, ValueState
from app.skills.topline_generation.distribution_mapping import SECTIONS, assess_distributions, response_key, source_key
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, read_verified_snapshot, verify_fingerprint
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from validate_topline_panel_parser import read_cells, audit_source


def require(ok,message):
    if not ok: raise SystemExit('FAIL: '+message)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('template',type=Path);ap.add_argument('panel_folder',type=Path);args=ap.parse_args()
    start=perf_counter();item=WorkbookInput(args.template,InputRole.TEMPLATE)
    panels=tuple(WorkbookInput(args.panel_folder/f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx',InputRole.PANEL) for i in range(1,4))
    t=parse_template(item);batch=parse_panels(panels)
    require(t.extraction_status is ValidationState.PASS and batch.extraction_status is ValidationState.PASS,'Extraction.')
    print(f'PANEL AND TEMPLATE EXTRACTION: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    inv,m=t.inventory,t.manifest
    if inv is None or m is None: raise SystemExit('FAIL: Missing template evidence.')
    requests={d.record.destination_id:d for d in inv.source.source.destinations if d.record.section in SECTIONS}
    start=perf_counter(); result=assess_distributions(item,t,panels,batch)
    print(f'DISTRIBUTION CANDIDATE ASSESSMENT: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    sections=Counter(a.section.value for a in result.assessments);metrics=Counter(a.request.metric.value for a in result.assessments);states=Counter(a.status.value for a in result.assessments)
    by_scope=Counter(len(a.groups) for a in result.assessments);sizes=Counter(len(g.candidates) for a in result.assessments for g in a.groups)
    print('SECTIONS:',dict(sections),'METRICS:',dict(metrics),'STATES:',dict(states),flush=True)
    print('BASE GROUP SIZES:',dict(by_scope),'CANDIDATE GROUP SIZES:',dict(sizes),flush=True)
    require(sections=={'PREFERENCE':30,'OVERALL_LIKING':132,'PURCHASE_INTENTION':96} and states=={'REVIEW_REQUIRED':258},'Reference section coverage.')
    require(metrics=={'BASE':18,'FREQUENCY':102,'PERCENTAGE':102,'MEAN':12,'STANDARD_DEVIATION':12,'STANDARD_ERROR':12},'Reference metric coverage.')
    require(by_scope=={16:258} and sizes=={1:4128},'Candidate group inventory.')
    idx=result.population.identity.source_index; seen={}; template_labels={}; overall=Counter(); pop={a.destination_id:a for a in result.population.assessments}
    require(set(requests)=={a.destination_id for a in result.assessments},'Physical destination coverage.')
    for a in result.assessments:
        d=requests[a.destination_id]; req=d.request
        require(a.request==req and a.population==pop[a.destination_id] and not a.write_authorized,'Destination/population evidence.')
        template_labels[(req.label_location.worksheet,req.label_location.coordinate)]=req.raw_label
        for g in a.groups:
            e=g.candidates[0]; ref=e.reference; r=e.record
            require(ref is not None and idx.resolve(ref)==e and e.scope==g.base.base.scope,'Exact reference and scope.')
            require(e.scope.question_id==req.question_id and e.scope.subject_id==req.product_code and e.scope.panel_id==req.panel_id,'Exact question/panel/product.')
            require(e.metric is req.metric,'Metric identity.')
            if isinstance(r,RespondentBase): require(req.metric is Metric.BASE and r==g.base.base,'Base evidence.')
            elif isinstance(r,SourceStatisticalRecord): require(r.base==g.base.base and source_key(e)==response_key(req),'Exact exported response identity.')
            else: raise SystemExit('FAIL: Wrong source kind.')
            require(r.value.state is ValueState.PRESENT,'Source value state.')
            seen[e.key]=e
            # Preference export uses a different literal banner, never silently rename it.
            is_pref_total=a.section.value=='PREFERENCE' and e.scope.banner_path[-2:]==('CI:total','CH:product tried')
            if g.base.total_product_tried or is_pref_total: overall[a.section.value]+=1
    require(overall==sections and len(seen)==4128,'Reference overall banner candidate coverage.')
    print('REFERENCE OVERALL BANNER CANDIDATES:',dict(overall),flush=True)
    omitted=Counter(); omitted_overall=Counter(); nonzero_overall=Counter(); omitted_seen={}
    for o in result.omissions:
        e=o.source; r=e.record; ref=e.reference
        if not isinstance(r,SourceStatisticalRecord) or ref is None: raise SystemExit('FAIL: Omission evidence missing.')
        require(idx.resolve(ref)==e and r.base==o.base.base and e.scope.question_id=='Q39','Omission reference.')
        require(r.response_label=='I definitely would not buy it' and e.metric in (Metric.FREQUENCY,Metric.PERCENTAGE),'Unexpected omitted response.')
        require(e.key not in seen and e.key not in omitted_seen,'Repeated or mapped omission.')
        omitted_seen[e.key]=e; omitted[e.metric.value]+=1
        if o.base.total_product_tried:
            omitted_overall[e.metric.value]+=1
            if r.value.normalized is not None and r.value.normalized!=0: nonzero_overall[e.metric.value]+=1
    require(omitted=={'FREQUENCY':96,'PERCENTAGE':96} and omitted_overall=={'FREQUENCY':6,'PERCENTAGE':6},'Omission inventory.')
    require(nonzero_overall.get('FREQUENCY',0)>0 and nonzero_overall.get('PERCENTAGE',0)>0,'Nonzero omission evidence.')
    print('OMITTED CATEGORY:', 'I definitely would not buy it','ALL BANNER RECORDS:',dict(omitted),'OVERALL RECORDS:',dict(omitted_overall),'NONZERO OVERALL:',dict(nonzero_overall),flush=True)
    checks=Counter();errors=Counter();exact=Counter();template_checks=0
    labels={Metric.MEAN:'Mean score',Metric.STANDARD_DEVIATION:'Standard deviation',Metric.STANDARD_ERROR:'Standard error'}
    for p,presult in zip(panels,batch.panels):
        if presult.manifest is None: raise SystemExit('FAIL: Missing panel manifest.')
        c,err=audit_source(p,presult);checks.update(c);errors.update(err)
        cells=read_cells(read_verified_snapshot(p,presult.manifest))
        for entries,check_name in ((seen,'candidates'),(omitted_seen,'omissions')):
            for key,e in entries.items():
                if key[0]!=presult.manifest.sha256: continue
                r=e.record
                if not isinstance(r,(RespondentBase,SourceStatisticalRecord)): raise SystemExit('FAIL: Wrong record kind.')
                loc=r.provenance[0];row=re.search(r'\d+$',loc.coordinate)
                if row is None: raise SystemExit('FAIL: Invalid coordinate.')
                sh=cells[loc.worksheet];kind,raw=sh.get(loc.coordinate,('',None))
                expected_tag='RT' if e.metric is Metric.BASE else 'RW' if e.metric is Metric.FREQUENCY else 'PV' if e.metric is Metric.PERCENTAGE else 'RS'
                label=sh.get('B'+row[0],('',None))[1]
                expected_label=None if isinstance(r,RespondentBase) else labels.get(e.metric,r.response_label)
                if kind!='n' or raw is None or raw!=r.value.raw or Decimal(raw)!=r.value.normalized or sh.get('A'+row[0],('',None))[1]!=expected_tag: errors['EXACT_TOKEN_OR_TAG_MISMATCH']+=1
                if expected_label is not None and (not isinstance(label,str) or ' '.join(label.split()).casefold()!=' '.join(expected_label.split()).casefold()): errors['EXACT_LABEL_MISMATCH']+=1
                exact[check_name]+=1
        verify_fingerprint(p,presult.manifest)
    workbook=load_workbook(BytesIO(read_verified_snapshot(item,m)),read_only=True,data_only=False,keep_links=False)
    try:
        for (sheet,coord),raw in template_labels.items():
            template_checks+=1
            if workbook[sheet][coord].value!=raw: errors['TEMPLATE_LABEL_MISMATCH']+=1
    finally: workbook.close()
    print('INDEPENDENT SOURCE XML CHECKS:',dict(checks),'EXACT TOKEN/LABEL CHECKS:',dict(exact),'TEMPLATE LABEL CHECKS:',template_checks,'ERRORS:',dict(errors),flush=True)
    require(checks=={'numeric':85845,'marker':29632} and exact=={'candidates':4128,'omissions':192} and template_checks==26 and not errors,'Independent audit.')
    verify_fingerprint(item,m)
    require(result.status is ValidationState.REVIEW_REQUIRED and not result.write_authorized,'No write authorization.')
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.7 reference distribution candidate assessment.')

if __name__=='__main__': main()
