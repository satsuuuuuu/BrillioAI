"""Reference-only population policy validation; no approved mapping or output."""
from collections import Counter
from pathlib import Path
from time import perf_counter
import argparse
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.destination_protection import ProcessingMode
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, inspect_workbook, verify_fingerprint
from app.skills.topline_generation.mapping_engine import map_workbooks
from app.skills.topline_generation.population_contracts import assess_population_policy
from validate_topline_template_parser import audit_template
from validate_topline_panel_parser import audit_source


def require(condition, message):
    if not condition: raise SystemExit('FAIL: '+message)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('template',type=Path); ap.add_argument('panel_folder',type=Path)
    args=ap.parse_args()
    item=WorkbookInput(args.template,InputRole.TEMPLATE)
    panels=tuple(WorkbookInput(args.panel_folder/f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx',InputRole.PANEL) for i in range(1,4))
    manifests=tuple(inspect_workbook(p) for p in (item,*panels))
    started=perf_counter()
    # No reference statistical claims are needed for a protection policy inventory.
    execution=map_workbooks(item,panels)
    r=execution.result
    if r is None or execution.execution_status is not ValidationState.PASS: raise SystemExit('FAIL: Mapping execution.')
    print(f'MAPPING EXECUTION (no claims): PASS; seconds={perf_counter()-started:.3f}',flush=True)
    require(len(r.catalog.records)==1738,'Reference destination coverage.')
    require(Counter(m.destination.cell.state.value for m in r.catalog.records)=={'BLANK':1435,'NUMBER':294,'TEXT':9},'Reference cell states.')
    for mode in ProcessingMode:
        started=perf_counter(); c=assess_population_policy(item,panels,execution,mode)
        counts=Counter(p.disposition.value for p in c.records); protection=Counter(p.protection.value for p in c.records)
        print(f'MODE {mode.value}: protection={dict(protection)}; dispositions={dict(counts)}; authorized=0; seconds={perf_counter()-started:.3f}',flush=True)
        require(len(c.records)==1738 and tuple(p.mapping for p in c.records)==r.catalog.records,'Policy coverage and evidence.')
        require(c.status is ValidationState.REVIEW_REQUIRED and not c.write_authorized and all(not p.write_authorized for p in c.records),'No writes.')
        require(len(c.absent_marker_parent_ids)==74 and not c.ambiguous_marker_parent_ids and c.response_omission_count==192,'Omission coverage.')
        if mode is ProcessingMode.VALIDATE_ONLY:
            require(counts=={'INSPECT_ONLY':1738},'Validate-only policy.')
        elif mode is ProcessingMode.FILL_BLANKS:
            require(protection=={'CONDITIONAL_FILL':1435,'PRESERVE':303},'Fill policy.')
            require(counts=={'REVIEW_REQUIRED':1435,'PRESERVE':303},'Fill dispositions.')
        else:
            require(protection=={'CONDITIONAL_FILL':1435,'REPLACEMENT_APPROVAL_REQUIRED':303},'Refresh policy.')
            require(counts=={'REVIEW_REQUIRED':1738},'Refresh dispositions.')
            require(sum('EXPLICIT_REPLACEMENT_APPROVAL_REQUIRED' in p.diagnostics for p in c.records)==303,'Replacement gate.')
    t=r.distributions.population.identity.template
    index=r.distributions.population.identity.source_index
    tc,te=audit_template(item,t)
    source_checks=Counter(); source_errors=Counter()
    lookup={p.manifest.sha256:p for p in index.panels if p.manifest is not None}
    for p,m in zip(panels,manifests[1:]):
        sc,se=audit_source(p,lookup[m.sha256]);source_checks.update(sc);source_errors.update(se)
    print('INDEPENDENT SOURCE XML CHECKS:',dict(source_checks),'ERRORS:',dict(source_errors),flush=True)
    print('INDEPENDENT TEMPLATE XML CHECKS:',tc,'ERRORS:',te,flush=True)
    require(source_checks=={'numeric':85845,'marker':29632} and not source_errors,'Source XML audit.')
    require(tc=={'cell_snapshots':1738,'existing_numbers':294,'style_associations':1738,'existing_markers':9,'occupied_numeric_coverage':294,'package_parts':18} and not te,'Template XML audit.')
    for p,m in zip((item,*panels),manifests): verify_fingerprint(p,m)
    print('ORIGINAL FINGERPRINTS: PASS; REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-06.1 reference population policy assessment.')

if __name__=='__main__':main()
