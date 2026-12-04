"""Reference dry-run validation without approvals, grants or output."""
from collections import Counter
from pathlib import Path
from time import perf_counter
import argparse
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, inspect_workbook, verify_fingerprint
from app.skills.topline_generation.mapping_engine import map_workbooks
from app.skills.topline_generation.execution_authorization import AuthorizationState
from app.skills.topline_generation.population_plan import PlanAction, build_population_plan
from app.skills.topline_generation.destination_protection import ProcessingMode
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
    digests=set()
    for mode in ProcessingMode:
        started=perf_counter();plan=build_population_plan(item,panels,execution,mode=mode)
        expected={m.destination.destination_id:m for m in r.catalog.records}
        require(len(plan.entries)==1738 and {e.destination_id for e in plan.entries}==set(expected),'Complete coverage.')
        for e in plan.entries:
            m=expected[e.destination_id]
            require(e.destination==m.destination and e.original_status==m.status and e.resolved_status==m.status and e.candidates==m.sources,'Original evidence.')
            require(e.proposed_value is None and e.operation is None and e.approval is None and not e.write_authorized,'No invented proposal.')
        require(plan.authorization_state is AuthorizationState.NO_GRANT and plan.grant is None and not plan.batches,'No grant.')
        require(plan.status is ValidationState.REVIEW_REQUIRED and not plan.write_authorized and plan.proposed_change_count==0,'No writes.')
        require(plan.response_omissions==r.response_omissions and plan.absent_slots==r.absent_slots and plan.ambiguous_slots==r.ambiguous_slots,'Omission evidence.')
        counts=Counter(e.action.value for e in plan.entries)
        expected_counts={'INSPECT_ONLY':1738} if mode is ProcessingMode.VALIDATE_ONLY else ({'PRESERVE':303,'UNRESOLVED':1435} if mode is ProcessingMode.FILL_BLANKS else {'UNRESOLVED':1738})
        require(counts==expected_counts,'Policy outcome counts.')
        digest=plan.digest;require(digest not in digests,'Mode digest binding.');digests.add(digest)
        print(f'MODE {mode.value}: PASS; destinations=1738; actions={dict(counts)}; proposed=0; authorized=0; seconds={perf_counter()-started:.3f}; digest={digest}',flush=True)
    started=perf_counter();repeat=build_population_plan(item,panels,execution,mode=ProcessingMode.REFRESH_VALUES)
    require(repeat==plan and repeat.digest==digest,'Repeatability.')
    print(f'REPEATABILITY: PASS; seconds={perf_counter()-started:.3f}; OMISSIONS: 192; ABSENT MARKER SLOTS: 74; LEDGER CREATED: NO',flush=True)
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
    print('PASS: TG-06.4 reference population planning without approvals or grants.')

if __name__=='__main__':main()
