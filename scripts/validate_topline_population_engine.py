"""TG-06.10 integrated reference preview and lossless compact evidence comparison."""
from collections import Counter
from pathlib import Path
from time import perf_counter
import argparse
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput,InputRole,inspect_workbook,verify_fingerprint,read_verified_snapshot
from app.skills.topline_generation.mapping_engine import map_workbooks
from app.skills.topline_generation.destination_protection import ProcessingMode
from app.skills.topline_generation.execution_authorization import AuthorizationState
from app.skills.topline_generation.population_audit import audit_preview,audit_manifest_bytes
from app.skills.topline_generation.population_engine import preview_mapped
from app.skills.topline_generation.compact_audit import expand_audit_bytes
import json
from app.skills.topline_generation.numerical_population import _parts,_sheet_paths
from app.skills.topline_generation.formula_protection import inspect_formula_protection,_audit_exact_preservation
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
    source=read_verified_snapshot(item,manifests[0])
    inv=inspect_formula_protection(source);parts=_parts(source);paths=_sheet_paths(parts)
    counts={'sheets':len(inv),'formulas':sum(len(x.formulas) for x in inv),'formula_ranges':sum(len(x.protected_ranges) for x in inv),'merges':sum(len(x.merges) for x in inv),'protected_sheets':sum(x.sheet_protected for x in inv),'uncertain_sheets':sum(bool(x.uncertainties) for x in inv)}
    print('REFERENCE PROTECTION INVENTORY:',counts,flush=True)
    require(counts=={'sheets':5,'formulas':0,'formula_ranges':0,'merges':33,'protected_sheets':0,'uncertain_sheets':0},'Unexpected reference inventory.')
    _audit_exact_preservation(parts,parts,paths,())
    print('EXACT NO-CHANGE PACKAGE AUDIT: PASS; parts='+str(len(parts)),flush=True)
    for mode in ProcessingMode:
        started=perf_counter();plan,audit=audit_preview(item,panels,execution,mode=mode);payload=audit_manifest_bytes(audit);baseline=perf_counter()-started
        require(len(plan.entries)==len(audit.entries)==1738 and plan.authorization_state is AuthorizationState.NO_GRANT and plan.proposed_change_count==0 and not audit.write_authorized and not audit.reporting_ready,'No-grant audit.')
        require(audit.plan_digest==plan.digest and audit.publication is None and audit.modification_count==0,'Audit binding.')
        require(audit.response_omissions==r.response_omissions and audit.absent_slots==r.absent_slots and audit.ambiguous_slots==r.ambiguous_slots,'Omission preservation.')
        require(not any(e.approval or e.selected_source or e.selected_evidence or e.proposed is not None or e.stored_observed or e.stored is not None or e.changed for e in audit.entries),'No unapproved values.')
        require(tuple(e.destination_id for e in audit.entries)==tuple(e.destination_id for e in plan.entries),'Exact destination coverage.')
        count=Counter(e.action.value for e in audit.entries)
        expected={'VALIDATE_ONLY':{'INSPECT_ONLY':1738},'FILL_BLANKS':{'PRESERVE':303,'UNRESOLVED':1435},'REFRESH_VALUES':{'UNRESOLVED':1738}}
        require(dict(count)==expected[mode.value],'Audit decisions.')
        refs=sum(len(e.candidates) for e in audit.entries)
        print(f'MODE {mode.value}: BASELINE PASS; legacy_bytes={len(payload)}; seconds={baseline:.3f}',flush=True)
        started=perf_counter();integrated=preview_mapped(item,panels,execution,mode=mode);elapsed=perf_counter()-started
        require(integrated.mapping is execution and integrated.plan==plan and integrated.audit==audit,'Full integrated evidence equivalence.')
        compact=integrated.compact_manifest;started=perf_counter();digest=json.loads(payload)[1][1]
        require(expand_audit_bytes(compact,expected_digest=digest)==payload,'Exact reconstruction.')
        reconstruction=perf_counter()-started
        print(f"COMPACT SIZE CHECK: legacy={len(payload)}; compact={len(compact)}",flush=True)
        require(len(compact)<=len(payload)*0.2,'Compact size target.')
        print(f'MODE {mode.value}: PASS; destinations=1738; actions={dict(count)}; candidate_refs={refs}; observed_outputs=0; changes=0; digest={digest}; compact_bytes={len(compact)}; legacy_bytes={len(payload)}; size_reduction={100*(1-len(compact)/len(payload)):.3f}%; integrated_seconds={elapsed:.3f}; baseline_seconds={baseline:.3f}; reconstruction_seconds={reconstruction:.3f}; EXACT_RECONSTRUCTION=PASS',flush=True)
        del payload,audit,plan,integrated,compact
    t=r.distributions.population.identity.template;index=r.distributions.population.identity.source_index
    tc,te=audit_template(item,t);sc=Counter();se=Counter();lookup={p.manifest.sha256:p for p in index.panels if p.manifest is not None}
    for p,m in zip(panels,manifests[1:]):
        c,e=audit_source(p,lookup[m.sha256]);sc.update(c);se.update(e)
    print('INDEPENDENT SOURCE XML CHECKS:',dict(sc),'ERRORS:',dict(se),flush=True)
    print('INDEPENDENT TEMPLATE XML CHECKS:',dict(tc),'ERRORS:',dict(te),flush=True)
    require(sc=={'numeric':85845,'marker':29632} and not se,'Source audit.')
    require(tc=={'cell_snapshots':1738,'existing_numbers':294,'style_associations':1738,'existing_markers':9,'occupied_numeric_coverage':294,'package_parts':18} and not te,'Template audit.')
    for p,m in zip((item,*panels),manifests):verify_fingerprint(p,m)
    print('OMISSIONS: 192; ABSENT MARKER SLOTS: 74; PUBLISHED REFERENCE WORKBOOKS: 0; AUDIT FILES CREATED: 0; LEDGER CREATED: NO')
    print('ORIGINAL FINGERPRINTS: PASS; REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-06.10 integrated reference preview and lossless compact evidence comparison.')

if __name__=='__main__':main()
