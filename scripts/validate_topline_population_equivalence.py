"""Local NERO R5 reference acceptance; aggregate evidence only, no workbook writes."""
from collections import Counter
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import argparse
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openpyxl import load_workbook
from app.skills.topline_generation.contracts import BaseKind, Metric, ValidationState, ValueState
from app.skills.topline_generation.input_validation import InputRole, WorkbookInput, read_verified_snapshot, verify_fingerprint
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from app.skills.topline_generation.population_equivalence import assess_population_equivalence
from validate_topline_panel_parser import read_cells


def require(condition,message):
    if not condition:
        raise SystemExit('FAIL: '+message)


def audit_bases(result,bindings):
    """Independently verify all original RT observations and their header text."""
    checks,errors=Counter(),Counter()
    for wid,(item,manifest) in bindings.items():
        cells=read_cells(read_verified_snapshot(item,manifest))
        labels={}
        seen=set()
        def add(loc,raw):
            key=(loc.worksheet,loc.coordinate)
            if loc.workbook_id!=wid or (key in labels and labels[key]!=raw):
                errors['CONTRADICTORY_LABEL_EVIDENCE']+=1
            labels[key]=raw
        for c in result.bases:
            if c.reference.workbook_sha256!=wid: continue
            require(result.identity.source_index.resolve(c.reference).record==c.base,'Base membership.')
            for o in c.observations:
                loc=o.location; key=(loc.worksheet,loc.coordinate)
                if key in seen: errors['DUPLICATE_RT_OBSERVATION']+=1
                seen.add(key)
                sheet=cells[loc.worksheet]
                kind,raw=sheet.get(loc.coordinate,('n',None))
                checks['RT_values']+=1
                if (loc.workbook_id!=wid or o.value.state is not ValueState.PRESENT or kind!='n' or raw is None
                        or raw!=o.value.raw or Decimal(raw)!=o.value.normalized or o.value.normalized!=c.base.value.normalized):
                    errors['RT_VALUE_MISMATCH']+=1
                row=''.join(ch for ch in loc.coordinate if ch.isdigit())
                if sheet.get('A'+row,('',None))[1]!='RT': errors['RT_TAG_MISMATCH']+=1
                add(o.label_location,o.raw_label)
                add(o.column.banner_title_location,o.column.banner_title)
                add(o.column.identity.location,o.column.identity.raw_label)
                for h in o.column.headers: add(h.location,h.label)
        for (sheet,coord),raw in labels.items():
            checks['source_labels']+=1
            if cells[sheet].get(coord,('',None))[1]!=raw: errors['SOURCE_LABEL_MISMATCH']+=1
    return checks,errors


def audit_contexts(item,template):
    inventory,manifest=template.inventory,template.manifest
    if inventory is None or manifest is None: raise SystemExit('FAIL: Missing template evidence.')
    expected={}
    for d in inventory.source.source.destinations:
        if d.request.metric is Metric.BASE:
            loc=d.request.label_location
            key=(loc.worksheet,loc.coordinate)
            require(key not in expected or expected[key]==d.request.raw_label,'Context label conflict.')
            expected[key]=d.request.raw_label
        for e in d.header.evidence:
            if e.role=='BANNER': expected[(e.location.worksheet,e.location.coordinate)]=e.raw
    wb=load_workbook(BytesIO(read_verified_snapshot(item,manifest)),read_only=True,data_only=False,keep_links=False)
    try:
        errors=sum(wb[s][c].value!=raw for (s,c),raw in expected.items())
    finally:
        wb.close()
    return len(expected),errors


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('template',type=Path);parser.add_argument('panel_folder',type=Path)
    args=parser.parse_args(); start=perf_counter()
    item=WorkbookInput(args.template,InputRole.TEMPLATE)
    panels=tuple(WorkbookInput(args.panel_folder/f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx',InputRole.PANEL) for i in range(1,4))
    template=parse_template(item);batch=parse_panels(panels)
    require(template.extraction_status is ValidationState.PASS and batch.extraction_status is ValidationState.PASS,'Structural extraction.')
    print(f'PANEL AND TEMPLATE EXTRACTION: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    start=perf_counter(); r=assess_population_equivalence(item,template,panels,batch)
    print(f'POPULATION ASSESSMENT: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    catalog,manifest=template.catalog,template.manifest
    if catalog is None or manifest is None: raise SystemExit('FAIL: Template catalog missing.')
    counts=Counter(a.status.value for a in r.assessments)
    sizes=Counter(len(a.candidates) for a in r.assessments)
    context_sizes=Counter(len(a.context_destination_ids) for a in r.assessments)
    identities=Counter(a.identity.status.value for a in r.assessments)
    base_count=len(r.bases); obs_count=sum(len(b.observations) for b in r.bases)
    totals=sum(b.total_product_tried for b in r.bases)
    metadata=sum(b.metadata_resolved for b in r.bases)
    candidate_count=sum(len(a.candidates) for a in r.assessments)
    total_candidates=sum(sum(c.total_product_tried for c in a.candidates) for a in r.assessments)
    print('SOURCE BASES:',base_count,'RT OBSERVATIONS:',obs_count,'TOTAL PRODUCT TRIED BASES:',totals,'METADATA RESOLVED:',metadata)
    print('DESTINATION IDENTITY STATES:',dict(identities),'POPULATION STATES:',dict(counts))
    print('BASE CANDIDATE BUCKET SIZES:',dict(sizes),'CONTEXT OPTIONS:',dict(context_sizes))
    print('CANDIDATE OCCURRENCES:',candidate_count,'TOTAL PRODUCT TRIED CANDIDATE OCCURRENCES:',total_candidates)
    print('POPULATION DIAGNOSTICS:',dict(Counter(code for a in r.assessments for code in a.diagnostics)))
    require((base_count,obs_count,totals,metadata)==(5493,16479,270,0),'Reference base inventory.')
    require(counts=={'REVIEW_REQUIRED':1738} and identities=={'PASS':1504,'REVIEW_REQUIRED':234},'Review retained.')
    require(sizes=={0:144,16:1594} and context_sizes=={5:882,3:558,1:298},'Candidate and context coverage.')
    require((candidate_count,total_candidates)==(25504,1552),'Reference candidate occurrences.')
    byid={a.destination_id:a for a in r.assessments}
    records={d.destination_id:d for d in catalog.records}
    require(len(byid)==len(r.assessments)==1738 and set(byid)==set(records),'Destination coverage.')
    for a in r.assessments:
        parent=byid[a.numerical_destination_id]
        require(parent.candidates==a.candidates and parent.context_destination_ids==a.context_destination_ids,'Parent evidence.')
        require(all(records[c].metric is Metric.BASE for c in a.context_destination_ids),'Base context association.')
        for b in a.candidates:
            h=a.identity.column.header; s=b.base.scope
            require(s.question_id==a.question_id and s.panel_id==h.panel_id and h.product_code in b.product_codes,'Exact candidate scope.')
        require(a.definition is None and not a.definition_consistent and not a.write_authorized,'No automatic definition or authorization.')
    require(not r.write_authorized and r.status is ValidationState.REVIEW_REQUIRED,'Authorization boundary.')
    bindings={}
    for p,panel in zip(panels,batch.panels):
        if panel.manifest is None: raise SystemExit('FAIL: Missing source manifest.')
        bindings[panel.manifest.sha256]=(p,panel.manifest)
    checks,errors=audit_bases(r,bindings)
    context_checks,context_errors=audit_contexts(item,template)
    print('INDEPENDENT SOURCE XML CHECKS:',dict(checks),'ERRORS:',dict(errors))
    print('ORIGINAL TEMPLATE CONTEXT TEXT CHECKS:',context_checks,'ERRORS:',context_errors)
    require(checks['RT_values']==16479 and not errors and context_checks>0 and context_errors==0,'Original evidence audit.')
    for p,m in bindings.values():verify_fingerprint(p,m)
    verify_fingerprint(item,manifest)
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.4 reference population candidate assessment.')

if __name__=='__main__': main()
