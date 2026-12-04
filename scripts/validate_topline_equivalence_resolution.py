"""Reference validation without issuing any research approval or output."""
from collections import Counter
from pathlib import Path
from time import perf_counter
import argparse
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, inspect_workbook, verify_fingerprint
from app.skills.topline_generation.mapping_engine import map_workbooks
from app.skills.topline_generation.equivalence_resolution import resolve_equivalence
from validate_topline_panel_parser import audit_source
from validate_topline_template_parser import audit_template


def require(ok,message):
    if not ok: raise SystemExit('FAIL: '+message)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('template',type=Path);ap.add_argument('panel_folder',type=Path)
    args=ap.parse_args()
    item=WorkbookInput(args.template,InputRole.TEMPLATE)
    panels=tuple(WorkbookInput(args.panel_folder/f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx',InputRole.PANEL) for i in range(1,4))
    manifests=tuple(inspect_workbook(p) for p in (item,*panels))
    started=perf_counter();execution=map_workbooks(item,panels);r=execution.result
    require(r is not None and execution.execution_status is ValidationState.PASS,'Mapping execution.')
    assert r is not None
    print(f'MAPPING EXECUTION (no claims): PASS; seconds={perf_counter()-started:.3f}',flush=True)
    started=perf_counter();result=resolve_equivalence(item,panels,execution)
    counts=Counter(x.status.value for x in result.catalog.records)
    print('MAPPING OUTCOMES (no approvals):',dict(counts),flush=True)
    require(result.original==r.catalog and result.catalog==r.catalog and len(result.catalog.records)==1738,'Complete original mapping coverage.')
    require(not result.approvals and not result.batches and result.mapping_digest==execution.decision_digest,'No invented approval.')
    require(result.status is ValidationState.REVIEW_REQUIRED and not result.write_authorized,'No writes.')
    require((result.response_omission_count,result.absent_marker_count,result.ambiguous_marker_count)==(192,74,0),'Omission preservation.')
    print(f'RESOLUTION: PASS; destinations=1738; authenticated=0; omissions=192; absent_slots=74; seconds={perf_counter()-started:.3f}',flush=True)
    t=r.distributions.population.identity.template;index=r.distributions.population.identity.source_index
    tc,te=audit_template(item,t);sc=Counter();se=Counter();lookup={p.manifest.sha256:p for p in index.panels if p.manifest is not None}
    for p,m in zip(panels,manifests[1:]):
        c,e=audit_source(p,lookup[m.sha256]);sc.update(c);se.update(e)
    print('INDEPENDENT SOURCE XML CHECKS:',dict(sc),'ERRORS:',dict(se),flush=True)
    print('INDEPENDENT TEMPLATE XML CHECKS:',dict(tc),'ERRORS:',dict(te),flush=True)
    require(sc=={'numeric':85845,'marker':29632} and not se,'Source audit.')
    require(tc=={'cell_snapshots':1738,'existing_numbers':294,'style_associations':1738,'existing_markers':9,'occupied_numeric_coverage':294,'package_parts':18} and not te,'Template audit.')
    for p,m in zip((item,*panels),manifests):verify_fingerprint(p,m)
    print('ORIGINAL FINGERPRINTS: PASS; REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-06.2 reference equivalence resolution without approvals.')

if __name__=='__main__':main()
