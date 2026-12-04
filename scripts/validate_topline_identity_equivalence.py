"""Reference identity acceptance only; emit aggregate evidence counts, never values."""
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
import argparse
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openpyxl import load_workbook
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import (InputRole, WorkbookInput,
    read_verified_snapshot, verify_fingerprint)
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from app.skills.topline_generation.identity_equivalence import assess_identity_equivalence
from app.skills.topline_generation.destination_contracts import ValueKind


def require(condition, message):
    if not condition:
        raise SystemExit('FAIL: '+message)


def audit_identity(result, bindings):
    """Independent coordinate-to-original-text audit; not semantic approval."""
    expected = defaultdict(dict)
    def add(loc, raw):
        key = (loc.worksheet, loc.coordinate)
        old = expected[loc.workbook_id].get(key)
        require(old is None or old == raw, 'Contradictory original text claim.')
        expected[loc.workbook_id][key] = raw
    for panel in result.source_index.panels:
        identities = panel.identities
        if identities is None or identities.panel is None:
            raise SystemExit('FAIL: Missing source panel evidence.')
        for e in identities.panel.evidence:
            add(e.location,e.raw)
    for p in result.products:
        for e in p.observations:
            add(e.location,e.raw)
    for p in result.projects:
        for e in p.titles:
            add(e.location,e.raw)
    for c in result.columns:
        for e in c.header.evidence:
            if e.role in ('PANEL','PRODUCT'):
                add(e.location,e.raw)
    require(set(expected)==set(bindings),'Evidence workbook coverage.')
    checks=Counter(); errors=Counter()
    for wid, locations in expected.items():
        item,manifest=bindings[wid]
        wb=load_workbook(BytesIO(read_verified_snapshot(item,manifest)),read_only=True,data_only=False,keep_links=False)
        try:
            for name in sorted({s for s,_ in locations}):
                pending={coord:raw for (s,coord),raw in locations.items() if s==name}
                ws=wb[name]; ws.reset_dimensions()
                for row in ws.iter_rows():
                    for cell in row:
                        coord=getattr(cell,'coordinate',None)
                        if coord in pending:
                            raw=pending.pop(coord)
                            checks[item.role.value]+=1
                            if cell.value != raw: errors['RAW_LABEL_MISMATCH']+=1
                if pending: errors['MISSING_EVIDENCE_LOCATION']+=len(pending)
        finally:
            wb.close()
    return checks,errors


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('template',type=Path);parser.add_argument('panel_folder',type=Path)
    args=parser.parse_args(); start=perf_counter()
    item=WorkbookInput(args.template,InputRole.TEMPLATE)
    panels=tuple(WorkbookInput(args.panel_folder/f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx',InputRole.PANEL) for i in range(1,4))
    template=parse_template(item);batch=parse_panels(panels)
    require(template.extraction_status is ValidationState.PASS and batch.extraction_status is ValidationState.PASS,'Structural extraction.')
    print(f'PANEL AND TEMPLATE EXTRACTION: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    start=perf_counter(); r=assess_identity_equivalence(item,template,panels,batch)
    print(f'IDENTITY ASSESSMENT: PASS; seconds={perf_counter()-start:.3f}',flush=True)
    p=Counter(x.status.value for x in r.projects)
    fields={name:Counter(getattr(c,name).value for c in r.columns) for name in ('panel_id_status','product_code_status','product_name_status')}
    d=Counter(x.status.value for x in r.destinations)
    issues=Counter(code for x in r.destinations for code in x.diagnostics)
    print('PROJECT SHEETS:',dict(p));print('PRODUCT IDENTITIES:',len(r.products));print('PRODUCT HEADER OBSERVATIONS:',sum(len(x.observations) for x in r.products))
    print('COLUMN STATES:',{k:dict(v) for k,v in fields.items()});print('DESTINATION IDENTITY STATES:',dict(d));print('DESTINATION DIAGNOSTIC OCCURRENCES:',dict(issues))
    print('SECTION STATES:',dict(Counter((x.column.header.section_kind.value,x.status.value) for x in r.destinations)))
    require(dict(p)=={'PASS':4,'REVIEW_REQUIRED':1},'Project title assessment.')
    require(len(r.products)==6 and sum(len(x.observations) for x in r.products)==14436,'Product evidence inventory.')
    require(len(r.columns)==54 and fields['panel_id_status']=={'PASS':54} and fields['product_code_status']=={'PASS':54} and fields['product_name_status']=={'PASS':48,'REVIEW_REQUIRED':6},'Column identity inventory.')
    require(dict(d)=={'PASS':1504,'REVIEW_REQUIRED':234},'Destination identity inventory.')
    require(dict(issues)=={'HIDDEN_OR_UNCERTAIN_PROJECT_TITLE_CONFLICT':160,'PRODUCT_NAME_EQUIVALENCE_REQUIRED':100,'SHARED_SUBJECT_DEFINITION_REQUIRED':42},'Expected retained review occurrences.')
    catalog, template_manifest = template.catalog, template.manifest
    if catalog is None or template_manifest is None:
        raise SystemExit('FAIL: Accepted template catalog missing.')
    require(len(r.source_index.entries)==132213 and len(catalog.records)==1738 and len(r.destinations)==1738,'Complete inventory.')
    byid={x.destination_id:x for x in r.destinations}
    require(len(byid)==1738 and set(byid)=={x.destination_id for x in catalog.records},'Exact destination coverage.')
    for rec in catalog.records:
        if rec.value_kind is ValueKind.SIGNIFICANCE:
            parent = rec.associated_destination_id
            if parent is None or parent not in byid:
                raise SystemExit('FAIL: Marker parent missing.')
            require(byid[rec.destination_id].column==byid[parent].column,'Marker parent identity.')
    require(r.status is ValidationState.REVIEW_REQUIRED and not r.write_authorized and all(not x.write_authorized for x in r.destinations),'No promotion or authorization.')
    bindings={template_manifest.sha256:(item,template_manifest)}
    for source,panel in zip(panels,batch.panels):
        manifest = panel.manifest
        if manifest is None:
            raise SystemExit('FAIL: Source manifest missing.')
        bindings[manifest.sha256]=(source,manifest)
    checks,errors=audit_identity(r,bindings)
    print('ORIGINAL IDENTITY TEXT CHECKS:',dict(checks),'ERRORS:',dict(errors),flush=True)
    require(not errors and checks['PANEL']>=14436 and checks['TEMPLATE']>6,'Original identity text audit.')
    for source,manifest in bindings.values(): verify_fingerprint(source,manifest)
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.3 reference identity equivalence assessment.')

if __name__=='__main__': main()
