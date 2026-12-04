"""Local NERO reference acceptance. Aggregate output only; no writes or network.
Raw OOXML audit verifies evidence, not questionnaire semantics or future saves.
"""
from __future__ import annotations
import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import posixpath
import re
import sys
import tracemalloc
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.destination_contracts import CellState, ValueKind
from app.skills.topline_generation.input_validation import InputRole, WorkbookInput, read_verified_snapshot, verify_fingerprint
from app.skills.topline_generation.template_parser import parse_template

S = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def _text(node):
    if node is None:
        return ''
    return ''.join(t.text or '' for child in node for t in
        ([child] if child.tag == S+'t' else child.findall(S+'t') if child.tag == S+'r' else []))


def _column(coord):
    n = 0
    for ch in re.match(r'[A-Z]+', coord)[0]:
        n = n*26 + ord(ch)-64
    return n


def audit_template(item, result):
    """Independently read original XML; check every explicit destination and style.

    Checks the exact number token, Decimal, text case, blank state, serialized
    style (including unambiguous row/column inheritance), style definition,
    full package part hashes, and coverage of all ordinary numeric cells.
    No parser structural helpers are called. This audits reference evidence only.
    """
    if result.catalog is None or not result.fingerprint_verified:
        raise ValueError('Accepted extraction required')
    data = read_verified_snapshot(item, result.manifest)
    inventory = result.inventory
    checks, errors = Counter(), Counter()
    with ZipFile(BytesIO(data)) as z:
        rels = {n.attrib['Id']:n for n in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
        def target(rel):
            path = rel.attrib['Target']
            return posixpath.normpath(path.lstrip('/') if path.startswith('/') else 'xl/'+path)
        def part(kind):
            matches = [r for r in rels.values() if r.attrib['Type'].endswith('/'+kind)]
            if len(matches)>1: raise ValueError('Ambiguous XML relationship')
            return ET.fromstring(z.read(target(matches[0]))) if matches else None
        ss = part('sharedStrings')
        shared = [_text(si) for si in ss.findall(S+'si')] if ss is not None else []
        style_root = part('styles')
        styles = style_root.findall(f'{S}cellXfs/{S}xf') if style_root is not None else []
        sheets = {}
        all_numbers = set()
        for sh in ET.fromstring(z.read('xl/workbook.xml')).findall(f'{S}sheets/{S}sheet'):
            name = sh.attrib['name']
            root = ET.fromstring(z.read(target(rels[sh.attrib[R+'id']])))
            rows = {int(r.attrib['r']):r for r in root.findall(f'{S}sheetData/{S}row')}
            cols = root.findall(f'{S}cols/{S}col')
            cells = {}
            for row in rows.values():
                for c in row.findall(S+'c'):
                    coord = c.attrib['r']
                    if coord in cells: raise ValueError('Duplicate XML cell')
                    cells[coord] = c
                    if c.get('t','n') == 'n' and c.find(S+'f') is None and c.findtext(S+'v') not in (None,''):
                        all_numbers.add((name,coord))
            sheets[name] = (rows,cols,cells)
        fmt = {f.destination_id:f for f in inventory.formatting}
        assigned_numbers = set()
        for r in result.catalog.records:
            snap = r.cell
            loc = snap.location
            rows,cols,cells = sheets[loc.worksheet]
            c = cells.get(loc.coordinate)
            checks['cell_snapshots'] += 1
            if c is None:
                errors['MISSING_EXPLICIT_CELL'] += 1
                continue
            raw = c.findtext(S+'v')
            kind = c.get('t','n')
            formula = c.find(S+'f')
            if formula is not None:
                state,value = CellState.FORMULA,'='+(formula.text or '')
            elif kind == 's': state,value = CellState.TEXT,shared[int(raw)]
            elif kind == 'inlineStr': state,value = CellState.TEXT,_text(c.find(S+'is'))
            elif kind == 'str': state,value = CellState.TEXT,raw or ''
            elif kind == 'n' and raw not in (None,''): state,value = CellState.NUMBER,raw
            elif kind == 'n': state,value = CellState.BLANK,None
            else: state,value = CellState.OTHER,raw
            if state != snap.state or value != snap.raw:
                errors['CELL_STATE_OR_RAW_MISMATCH'] += 1
            if state is CellState.NUMBER:
                checks['existing_numbers'] += 1
                assigned_numbers.add((loc.worksheet,loc.coordinate))
                if Decimal(value) != snap.number: errors['DECIMAL_MISMATCH'] += 1
            if state is CellState.TEXT and r.value_kind is ValueKind.SIGNIFICANCE:
                checks['existing_markers'] += 1
            checks['style_associations'] += 1
            if 's' in c.attrib:
                sid = int(c.attrib['s'])
            else:
                row = rows[int(re.search(r'\d+$',loc.coordinate)[0])]
                col = _column(loc.coordinate)
                inherited = {int(n.attrib['style']) for n in cols if int(n.attrib['min']) <= col <= int(n.attrib['max']) and 'style' in n.attrib}
                if 's' in row.attrib: inherited.add(int(row.attrib['s']))
                sid = next(iter(inherited)) if len(inherited)==1 else 0 if not inherited else None
            f = fmt.get(r.destination_id)
            if (f is None or f.style is None or sid is None or sid != snap.style_id
                    or sid != f.style.style_id or f.physical.snapshot != snap):
                errors['STYLE_ASSOCIATION_MISMATCH'] += 1
            elif styles:
                if ET.tostring(styles[sid],encoding='unicode') != f.style.xml:
                    errors['STYLE_DEFINITION_MISMATCH'] += 1
        checks['occupied_numeric_coverage'] = len(all_numbers)
        if assigned_numbers != all_numbers:
            errors['NUMERIC_COVERAGE_MISMATCH'] += len(assigned_numbers ^ all_numbers)
        parts = {p.filename:sha256(z.read(p)).hexdigest() for p in z.infolist() if not p.is_dir()}
        checks['package_parts'] = len(parts)
        if parts != dict(inventory.inspection.package_parts): errors['PACKAGE_HASH_MISMATCH'] += 1
    verify_fingerprint(item,result.manifest)
    return checks, errors


def reference_counts(result):
    inv = result.inventory
    dest = inv.source.source
    metrics = dest.source
    headers = metrics.source
    questions = headers.source
    sections = questions.source
    return dict(sections=len(sections.sections), questions=len(questions.questions),
        unique_questions=len({q.question_id for q in questions.questions}), columns=len(headers.columns),
        numerical=len(dest.records), markers=len(inv.marker_records), combined=len(result.catalog.records),
        numeric_blank=sum(r.cell.state is CellState.BLANK for r in dest.records),
        numeric_existing=sum(r.cell.state is CellState.NUMBER for r in dest.records),
        marker_blank=sum(s.state.value=='EXPLICIT_BLANK' for s in inv.slots),
        marker_existing=sum(s.state.value=='PRESENT' for s in inv.slots),
        marker_absent=sum(s.state.value=='ABSENT' for s in inv.slots), formatting=len(inv.formatting),
        styles=len(inv.inspection.styles), destination_styles=len({f.style.style_id for f in inv.formatting if f.style}),
        resolved_unassigned=len(inv.resolved_unassigned), remaining_unassigned=len(inv.remaining_unassigned),
        canonical_diagnostics=len(result.catalog.issues), authorized=int(result.write_authorized)+sum(a.write_authorized for a in inv.source.assessments)+sum(s.write_authorized for s in inv.slots))


EXPECTED = dict(sections=5,questions=39,unique_questions=38,columns=54,numerical=1050,markers=688,
    combined=1738,numeric_blank=756,numeric_existing=294,marker_blank=679,marker_existing=9,
    marker_absent=74,formatting=1738,styles=165,destination_styles=61,resolved_unassigned=9,
    remaining_unassigned=0,canonical_diagnostics=30,authorized=0)
EXPECTED_AUDIT = dict(cell_snapshots=1738,style_associations=1738,existing_numbers=294,
    existing_markers=9,occupied_numeric_coverage=294,package_parts=18)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('template',type=Path)
    ap.add_argument('--trace-memory',action='store_true',help='Report Python allocation peak, not process RSS; adds overhead.')
    args = ap.parse_args()
    item = WorkbookInput(args.template,InputRole.TEMPLATE)
    first = None
    for run in (1,2):
        if args.trace_memory: tracemalloc.start()
        try:
            result = parse_template(item)
            if args.trace_memory:
                _,peak = tracemalloc.get_traced_memory()
                print(f'RUN {run} PYTHON ALLOCATION PEAK MiB: {peak/1048576:.2f}')
        finally:
            if args.trace_memory: tracemalloc.stop()
        print(f'RUN {run} PARSE SECONDS: {result.seconds:.3f}')
        print('EXTRACTION:',result.extraction_status.value,'READINESS:',result.status.value,'FINGERPRINT:',result.fingerprint_verified)
        for s in result.stages:
            print('STAGE:',s.stage,s.extraction_status.value,s.status.value,f'{s.seconds:.3f}s','diagnostics=',s.issue_count)
        if result.extraction_status is not ValidationState.PASS or result.catalog is None:
            print('BLOCKING STAGE DIAGNOSTICS:',dict(Counter((i.stage,i.code) for i in result.issues)))
            return 1
        counts = reference_counts(result)
        print('REFERENCE COUNTS:',counts)
        print('CANONICAL DIAGNOSTICS:',dict(Counter(i.code for i in result.catalog.issues)))
        checks,errors = audit_template(item,result)
        print('XML AUDIT:',dict(checks)); print('XML AUDIT ERRORS:',dict(errors))
        if (counts != EXPECTED or dict(checks)!=EXPECTED_AUDIT or errors or not result.fingerprint_verified
                or len(result.stages)!=11 or any(s.extraction_status is not ValidationState.PASS for s in result.stages)
                or any(s is not ValidationState.REVIEW_REQUIRED for s in (result.status,result.semantic_status,
                    result.coverage_status,result.preservation_status,result.catalog.status))):
            print('FAIL: Reference acceptance mismatch.'); return 1
        if first is None: first=result.inventory
        elif first != result.inventory:
            print('FAIL: Nonrepeatable evidence catalog.'); return 1
    verify_fingerprint(item,result.manifest)
    print('REPEATABILITY: PASS'); print('FINAL FINGERPRINT: PASS'); print('PASS: Integrated template parser reference validation; reporting remains REVIEW_REQUIRED.')
    return 0


if __name__ == '__main__':
    try: sys.exit(main())
    except Exception as exc:
        # Do not print arbitrary exception data or workbook contents.
        print('FAIL:',type(exc).__name__); sys.exit(1)
