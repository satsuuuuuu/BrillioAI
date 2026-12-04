"""NERO R5 reference acceptance only; aggregate diagnostics, no workbook writes."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
import argparse
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import MarkerState, SignificanceRecord, ValidationState
from app.skills.topline_generation.input_validation import InputRole, WorkbookInput, verify_fingerprint
from app.skills.topline_generation.mapping_contracts import SourceKind
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.source_index import build_source_index
from validate_topline_panel_parser import audit_source


def require(condition, message):
    if not condition:
        raise SystemExit('FAIL: '+message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('panel_folder', type=Path)
    args = parser.parse_args()
    items = tuple(WorkbookInput(args.panel_folder / f'26-085 - Instant Coffee CLT  PANEL {i} 2026NOV09.xlsx', InputRole.PANEL) for i in range(1,4))
    start = perf_counter()
    batch = parse_panels(items)
    require(batch.extraction_status is ValidationState.PASS and len(batch.catalogs)==3, 'Panel extraction.')
    print(f'PANEL EXTRACTION: PASS; seconds={perf_counter()-start:.3f}', flush=True)
    start = perf_counter()
    index = build_source_index(items,batch)
    print(f'INDEX BUILD: PASS; seconds={perf_counter()-start:.3f}', flush=True)
    counts=Counter(key[1].value for key in index.entries)
    print('SOURCE RECORDS:',dict(counts))
    require(dict(counts)=={'BASE':5493,'STATISTIC':80352,'SIGNIFICANCE':46368}, 'Reference inventory.')
    checks=Counter(); errors=Counter()
    for item,panel in zip(items,batch.panels):
        c,e=audit_source(item,panel);checks.update(c);errors.update(e)
    print('XML AUDIT:',dict(checks),'ERRORS:',dict(errors),flush=True)
    require(not errors and dict(checks)=={'numeric':85845,'marker':29632},'Independent XML evidence.')
    resolved=absent=0
    marker_states=Counter()
    start=perf_counter()
    for entry in index.entries.values():
        ref=entry.reference
        if ref is not None:
            require(index.resolve(ref) is entry,'Exact membership.')
            resolved+=1
        else:
            require(isinstance(entry.record,SignificanceRecord) and entry.record.state is MarkerState.ABSENT,'Unexpected missing evidence.')
            absent+=1
        if isinstance(entry.record,SignificanceRecord):
            marker_states[entry.record.state.value]+=1
    print(f'EXACT REFERENCES: {resolved}; ABSENT MARKERS: {absent}; seconds={perf_counter()-start:.3f}',flush=True)
    print('MARKER STATES:',dict(marker_states))
    require((resolved,absent)==(100661,31552),'Reference availability.')
    require(dict(marker_states)=={'PRESENT':1593,'VERIFIED_BLANK':13223,'ABSENT':31552},'Marker states.')
    for name,buckets,field in [('QUESTION',index.by_question,'candidate_key'),('SCOPE',index.by_scope,'scope_key')]:
        all_keys=[]
        for key, members in buckets.items():
            require(tuple(sorted(set(members)))==members,'Duplicate or unordered bucket.')
            require(all(getattr(index.entries[m],field)==key for m in members),'Bucket identity mismatch.')
            all_keys.extend(members)
        require(len(all_keys)==len(index.entries) and set(all_keys)==set(index.entries),'Bucket coverage.')
        print(name+' BUCKETS:',len(buckets))
    require(len(index.by_question)==1398 and len(index.by_scope)==43509,'Bucket counts.')
    other=build_source_index(items[::-1],replace(batch,panels=batch.panels[::-1]))
    require(tuple(index.entries)==tuple(other.entries) and index.entries==other.entries and index.by_question==other.by_question and index.by_scope==other.by_scope,'Input order independence.')
    for item,panel in zip(items,batch.panels):
        if panel.manifest is None: raise SystemExit('FAIL: Missing manifest.')
        verify_fingerprint(item,panel.manifest)
    require(not index.write_authorized and index.status is ValidationState.REVIEW_REQUIRED,'Authorization boundary.')
    print('INDEX ORDER INDEPENDENCE: PASS')
    print('ORIGINAL FINGERPRINTS: PASS')
    print('REPORTING STATUS: REVIEW_REQUIRED; AUTHORIZED WRITES: 0')
    print('PASS: TG-05.2 source index reference validation.')

if __name__=='__main__':
    main()
