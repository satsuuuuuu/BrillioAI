"""Local NERO R5 acceptance using unapproved question-specific JAR group claims."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
from io import BytesIO
from openpyxl import load_workbook
import argparse
import re
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import Metric, ResponseKind, SourceStatisticalRecord, ValidationState, ValueState
from app.skills.topline_generation.destination_contracts import SectionKind
from app.skills.topline_generation.jar_mapping import JarGroupClaim, assess_jar
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, read_verified_snapshot, verify_fingerprint
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from validate_topline_panel_parser import read_cells, audit_source


# Fixed reference-only category hypotheses transcribed from the original panel labels.
# The production mapper does not infer membership or use these constants.
REFERENCE_CATEGORIES = {'Q10': ('The color is much too dark compared to what I would like',
         'The color is somewhat too dark compared to what I would like',
         'The color is just right, no need to change',
         'The color is somewhat too pale compared to what I would like',
         'The color is much too pale compared to what I would like'),
 'Q12': ('Much more froth or foam compared to what I would like',
         'Somewhat much froth or foam compared to what I would like',
         'The amount of froth or foam is just right, no need to change',
         'Somewhat less froth or foam compared to what I would like',
         'Much less froth or foam compared to what I would like'),
 'Q14.1': ('The coffee aroma is much too strong compared to what I would like',
           'The coffee aroma is somewhat too strong compared to what I would',
           'The coffee aroma is just right, no need to change',
           'The coffee aroma is somewhat too weak compared to what I would like',
           'The coffee aroma is much too weak compared to what I would like'),
 'Q14.3': ('The creamy / milky aroma is much too strong compared to what I would like',
           'The creamy / milky aroma is somewhat too strong compared to what I would like',
           'The creamy / milky aroma is just right, no need to change',
           'The creamy / milky aroma is somewhat too weak compared to what I would like',
           'The creamy / milky aroma is much too weak compared to what I would like'),
 'Q20': ('The coffee taste is much too strong compared to what I would like',
         'The coffee taste is somewhat too strong compared to what I would like',
         'The coffee taste is just right, no need to change',
         'The coffee taste is somewhat too weak compared to what I would like',
         'The coffee taste is much too weak compared to what I would like'),
 'Q22': ('The bitter taste is much too strong compared to what I would like',
         'The bitter taste is somewhat too strong compared to what I would like',
         'The bitter taste is just right, no need to change',
         'The bitter taste is somewhat too weak compared to what I would like',
         'The bitter taste is much too weak compared to what I would like'),
 'Q24': ('Much too sweet compared to what I would like',
         'Somewhat too sweet compared to what I would like',
         'Just right, no need to change',
         'Somewhat too lacking in sweetness compared to what I would like',
         'Much too lacking in sweetness compared to what I would like'),
 'Q26': ('The milky/cream taste is much too strong compared to what I would like',
         'The milky/cream taste is somewhat too strong compared to what I would like',
         'The milky/cream taste is just right, no need to change',
         'The milky/cream taste is somewhat too weak compared to what I would like',
         'The milky/cream taste is much too weak compared to what I would like'),
 'Q28': ('The milky/cream taste is much too strong compared to the coffee taste',
         'The milky/cream taste is somewhat too strong compared to the coffee taste',
         'The balance of coffee and milky/cream taste is just right, no need to change',
         'The coffee taste is somewhat too strong compared to the milky/cream taste',
         'The coffee taste is much too strong compared to the milky/cream taste'),
 'Q3': ('The color is much too dark compared to what I would like',
        'The color is somewhat too dark compared to what I would like',
        'The color is just right, no need to change',
        'The color is somewhat too pale compared to what I would like',
        'The color is much too pale compared to what I would like'),
 'Q31': ('The thick feeling in the mouth is much too strong compared to what I would like',
         'The thick feeling in the mouth is somewhat too strong compared to what I would like',
         'The thick feeling in the mouth is just right, no need to change',
         'The thick feeling in the mouth is somewhat too weak compared to what I would like',
         'The thick feeling in the mouth is much too weak compared to what I would like'),
 'Q34': ('The aftertaste is much too strong compared to what I would like',
         'The aftertaste is somewhat too strong compared to what I would like',
         'The aftertaste is just right, no need to change',
         'The aftertaste is somewhat too weak compared to what I would like',
         'The aftertaste is much too weak compared to what I would like'),
 'Q46': ('The lingering coffee aroma in the mouth is much too strong compared to what I would like',
         'The lingering coffee aroma in the mouth is somewhat too strong compared to what I would like',
         'The lingering coffee aroma in the mouth is just right, no need to change',
         'The lingering coffee aroma in the mouth is somewhat too weak compared to what I would like',
         'The lingering coffee aroma in the mouth is much too weak compared to what I would like'),
 'Q7': ('Extremely easy to dissolve',
        'Very easy to dissolve',
        'Slightly easy to dissolve',
        'Not quite easy to dissolve',
        'Not easy to dissolve at all')}
HEADERS = ('Much/Somewhat too strong (4-5)','Just Right (3)','Much/Somewhat too weak (1-2)')

def require(ok,message):
    if not ok: raise SystemExit('FAIL: '+message)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('template',type=Path);ap.add_argument('panel_folder',type=Path)
    args=ap.parse_args(); start=perf_counter()
    item=WorkbookInput(args.template,InputRole.TEMPLATE)
    panels=tuple(WorkbookInput(args.panel_folder/f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx',InputRole.PANEL) for i in range(1,4))
    t=parse_template(item); batch=parse_panels(panels)
    require(t.extraction_status is ValidationState.PASS and batch.extraction_status is ValidationState.PASS,'Extraction.')
    print(f'PANEL AND TEMPLATE EXTRACTION: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    inv,m=t.inventory,t.manifest
    if inv is None or m is None: raise SystemExit('FAIL: Missing template evidence.')
    requests={d.record.destination_id:d for d in inv.source.source.destinations if d.record.section is SectionKind.JUST_RIGHT and d.request.metric is not Metric.BASE}
    questions=sorted({d.request.question_id for d in requests.values() if d.request.question_id is not None})
    require(len(requests)==252 and len(questions)==14,'Reference request inventory.')
    require(set(questions)==set(REFERENCE_CATEGORIES),'Question inventory.')
    bindings={}; claims=[]
    for p,r in zip(panels,batch.panels):
        if r.manifest is None or r.catalog is None: raise SystemExit('FAIL: Missing panel evidence.')
        bindings[r.manifest.sha256]=(p,r)
        for q in questions:
            labels=REFERENCE_CATEGORIES[q]
            claims.append(JarGroupClaim(m.sha256,r.manifest.sha256,q,(labels[0],labels[1]),labels[2],(labels[3],labels[4]),
                'Top 2 Box (NET)','Bottom 2 Box (NET)',HEADERS,
                (' / '.join(labels[:2]),labels[2],' / '.join(labels[3:])),('reference hypothesis only; no project approval',)))
    start=perf_counter(); result=assess_jar(item,t,panels,batch,tuple(claims))
    print(f'JUST_RIGHT CANDIDATE ASSESSMENT: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    role_counts=Counter(a.role for a in result.assessments); states=Counter(a.status.value for a in result.assessments)
    by_scope=Counter(len(a.groups) for a in result.assessments)
    group_count=sum(len(a.groups) for a in result.assessments)
    consistent=sum(g.category_inventory_consistent and g.template_header_consistent for a in result.assessments for g in a.groups)
    candidate_sizes=Counter(len(g.candidates) for a in result.assessments for g in a.groups)
    total_candidates=Counter(a.role for a in result.assessments for g in a.groups if g.base.total_product_tried for e in g.candidates)
    print('ROLES:',dict(role_counts),'STATES:',dict(states),'GROUP CLAIMS:',len(claims),flush=True)
    print('BASE GROUP SIZES:',dict(by_scope),'GROUP OCCURRENCES:',group_count,'CATEGORY AND HEADER INVENTORY CONSISTENT:',consistent,flush=True)
    print('CANDIDATE GROUP SIZES:',dict(candidate_sizes),'TOTAL PRODUCT TRIED CANDIDATES:',dict(total_candidates),flush=True)
    print('DIAGNOSTICS:',dict(Counter(c for a in result.assessments for c in a.diagnostics)),flush=True)
    require(role_counts=={'JAR_UPPER':84,'JAR_MIDPOINT':84,'JAR_LOWER':84} and states=={'REVIEW_REQUIRED':252},'Reference score coverage.')
    require(by_scope=={16:252} and group_count==4032 and consistent==4032 and candidate_sizes=={1:4032},'Reference group/candidate inventory.')
    require(total_candidates=={'JAR_UPPER':84,'JAR_MIDPOINT':84,'JAR_LOWER':84},'Total Product Tried inventory.')
    print('NONSTANDARD MIDPOINT:',REFERENCE_CATEGORIES['Q7'][2],flush=True)
    print('CONDITIONAL QUESTION IDS: Q34, Q46',flush=True)
    idx=result.population.identity.source_index; seen={}; template_labels={}
    pop={a.destination_id:a for a in result.population.assessments}
    for a in result.assessments:
        d=requests[a.destination_id]; req=d.request
        require(a.population==pop[a.destination_id],'Population evidence.')
        require(not a.write_authorized and a.population.status is ValidationState.REVIEW_REQUIRED,'Review and authorization preserved.')
        for loc,raw in ((req.label_location,req.raw_label),(req.metric_location,req.raw_metric_label)):
            if loc is not None: template_labels[(loc.worksheet,loc.coordinate)]=raw
        for g in a.groups:
            require(g.claim is not None and g.category_inventory_consistent and g.template_header_consistent and len(g.candidates)==1,'Unapproved claim consistency.')
            e=g.candidates[0]; ref=e.reference; r=e.record
            if ref is None or not isinstance(r,SourceStatisticalRecord): raise SystemExit('FAIL: Missing candidate evidence.')
            require(idx.resolve(ref)==e and r.base==g.base.base and e.scope==g.base.base.scope,'Exact reference and base linkage.')
            require(e.scope.question_id==req.question_id and e.scope.subject_id==req.product_code and e.scope.panel_id==req.panel_id,'Exact question/panel/product.')
            require(r.value.state is ValueState.PRESENT,'Candidate state.')
            expected='top 2 box (net)' if a.role=='JAR_UPPER' else 'bottom 2 box (net)' if a.role=='JAR_LOWER' else ' '.join(REFERENCE_CATEGORIES[e.scope.question_id][2].split()).casefold()
            expected_kind=ResponseKind.CATEGORY if a.role=='JAR_MIDPOINT' else ResponseKind.NET
            require(r.identity.response_kind is expected_kind and r.identity.response_id==expected,'Exact exported response identity.')
            seen[e.key]=e
    checks=Counter(); errors=Counter(); exact=0; template_checks=0
    for wid,(p,r) in bindings.items():
        c,err=audit_source(p,r);checks.update(c);errors.update(err)
        if r.manifest is None: raise SystemExit('FAIL: Missing manifest.')
        cells=read_cells(read_verified_snapshot(p,r.manifest))
        for key,e in seen.items():
            if key[0]!=wid: continue
            rec=e.record
            if not isinstance(rec,SourceStatisticalRecord): raise SystemExit('FAIL: Wrong source kind.')
            loc=rec.provenance[0]; row=re.search(r'\d+$',loc.coordinate)
            if row is None: raise SystemExit('FAIL: Bad coordinate.')
            sh=cells[loc.worksheet]; kind,raw=sh.get(loc.coordinate,('',None))
            expect=rec.response_label
            label=sh.get('B'+row[0],('',None))[1]
            if kind!='n' or raw is None or raw!=rec.value.raw or Decimal(raw)!=rec.value.normalized or not isinstance(label,str) or not isinstance(expect,str) or ' '.join(label.split()).casefold()!=' '.join(expect.split()).casefold(): errors['CANDIDATE_TOKEN_OR_LABEL_MISMATCH']+=1
            exact+=1
        verify_fingerprint(p,r.manifest)
    workbook=load_workbook(BytesIO(read_verified_snapshot(item,m)),read_only=True,data_only=False,keep_links=False)
    try:
        for (sheet,coord),raw in template_labels.items():
            template_checks+=1
            if workbook[sheet][coord].value!=raw: errors['TEMPLATE_LABEL_MISMATCH']+=1
    finally:
        workbook.close()
    print('INDEPENDENT SOURCE XML CHECKS:',dict(checks),'EXACT CANDIDATE TOKEN/LABEL CHECKS:',exact,'TEMPLATE LABEL CHECKS:',template_checks,'ERRORS:',dict(errors))
    require(checks=={'numeric':85845,'marker':29632} and exact==len(seen)==4032 and template_checks>0 and not errors,'Independent XML audit.')
    verify_fingerprint(item,m)
    require(result.status is ValidationState.REVIEW_REQUIRED and not result.write_authorized,'No write authorization.')
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.6 reference JAR candidate assessment.')

if __name__=='__main__':main()
