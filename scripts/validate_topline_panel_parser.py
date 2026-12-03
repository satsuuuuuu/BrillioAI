"""Local-only reference validator. Aggregate output only; no workbook writes or network."""
from __future__ import annotations
import argparse
from collections import Counter
from decimal import Decimal
import gc
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import posixpath
import re
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.skills.topline_generation.contracts import MarkerState, Metric, ValidationState, ValueState
from app.skills.topline_generation.input_validation import InputRole, WorkbookInput, read_verified_snapshot, verify_fingerprint
from app.skills.topline_generation.panel_parser import parse_panels

NS = {'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}


def read_cells(data):
    """Independent OOXML source audit; does not call extractor helpers."""
    with ZipFile(BytesIO(data)) as z:
        shared=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            shared=[''.join(t.text or '' for t in si.findall('.//s:t',NS))
                    for si in ET.fromstring(z.read('xl/sharedStrings.xml'))]
        rels={r.attrib['Id']:r.attrib['Target'] for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
        result={}
        for sheet in ET.fromstring(z.read('xl/workbook.xml')).findall('s:sheets/s:sheet',NS):
            name=sheet.attrib['name']
            if name not in ('Tables','Percents','Markers'):continue
            target=rels[sheet.attrib['{'+NS['r']+'}id']]
            target=posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/'+target)
            cells={}
            for c in ET.fromstring(z.read(target)).findall('s:sheetData/s:row/s:c',NS):
                key=c.attrib['r'];kind=c.get('t','n');raw=c.findtext('s:v',namespaces=NS)
                if key in cells:raise ValueError('duplicate cell')
                if c.find('s:f',NS) is not None:kind='formula'
                elif kind=='s':raw=shared[int(raw)]
                elif kind=='inlineStr':raw=''.join(t.text or '' for t in c.findall('.//s:t',NS))
                cells[key]=(kind,raw)
            result[name]=cells
        return result


def audit_source(item, result):
    """Check all present primary numbers and observed marker positions directly.

    This is evidence verification, not a test of questionnaire semantics or
    mathematical validity. It never derives one statistic from another.
    """
    cells=read_cells(read_verified_snapshot(item,result.manifest))
    cat=result.catalog
    errors=Counter();checks=Counter()
    def cell(loc):return cells[loc.worksheet].get(loc.coordinate,('n',None))
    def at(loc,column):return cells[loc.worksheet].get(column+re.search(r'\d+$',loc.coordinate)[0],('n',None))[1]
    def number(value, loc, tag, label=None):
        if value.state is not ValueState.PRESENT:return
        checks['numeric']+=1
        kind,raw=cell(loc)
        if kind!='n' or raw is None or Decimal(raw)!=value.normalized:errors['NUMERIC_SOURCE_MISMATCH']+=1
        if at(loc,'A')!=tag:errors['ROW_TAG_MISMATCH']+=1
        if label is not None and ' '.join(str(at(loc,'B')).split()).casefold()!=' '.join(label.split()).casefold():
            errors['ROW_LABEL_MISMATCH']+=1
    for x in cat.bases:
        b=x.canonical;number(b.value,b.provenance[0],'RT')
    for x in cat.statistics:
        s=x.canonical;m=s.identity.metric
        tag='RW' if m is Metric.FREQUENCY else 'PV' if m is Metric.PERCENTAGE else 'RS'
        sheet='Tables' if m is Metric.FREQUENCY else 'Percents'
        loc=s.provenance[0]
        if loc.worksheet!=sheet:errors['PRIMARY_SHEET_MISMATCH']+=1
        number(s.value,loc,tag,s.response_label)
    for x in cat.significance:
        m=x.canonical
        if m.state is MarkerState.ABSENT:continue
        for loc in m.provenance:
            checks['marker']+=1
            kind,raw=cell(loc)
            if at(loc,'A')!='MK':errors['MARKER_TAG_MISMATCH']+=1
            if kind=='formula' or (raw or None)!=(m.raw_marker or None):errors['MARKER_SOURCE_MISMATCH']+=1
    verify_fingerprint(item,result.manifest)
    return checks,errors


def digest_batch(batch):
    h=sha256()
    for p in batch.panels:
        c=p.catalog
        for group in (c.bases,c.statistics,c.significance,c.source_bases.observations,
                      c.source_statistics.observations,c.source_significance.observations,
                      c.source_significance.flags,c.source_significance.legends,c.source_statistics.excluded_tables):
            for record in group:h.update(repr(record).encode('utf-8'));h.update(b'\n')
    return h.hexdigest()


def memory_mib():
    """Current RSS when available; peak is process-lifetime RSS/working set."""
    if sys.platform=='win32':
        import ctypes as ct
        from ctypes import wintypes as w
        class Counters(ct.Structure):
            _fields_=[('cb',w.DWORD),('PageFaultCount',w.DWORD)]+[(x,ct.c_size_t) for x in
                ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage',
                 'QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
        k=ct.WinDLL('kernel32',use_last_error=True);p=ct.WinDLL('psapi',use_last_error=True)
        k.GetCurrentProcess.restype=w.HANDLE
        p.GetProcessMemoryInfo.argtypes=(w.HANDLE,ct.POINTER(Counters),w.DWORD)
        p.GetProcessMemoryInfo.restype=w.BOOL
        c=Counters();c.cb=ct.sizeof(c)
        if p.GetProcessMemoryInfo(k.GetCurrentProcess(),ct.byref(c),c.cb):
            return c.WorkingSetSize/1024**2,c.PeakWorkingSetSize/1024**2
        return None,None
    import resource
    peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform=='darwin' else 1024)
    current=None
    if sys.platform.startswith('linux'):
        for line in Path('/proc/self/status').read_text().splitlines():
            if line.startswith('VmRSS:'):current=int(line.split()[1])/1024;break
    return current,peak


def print_memory(label):
    current,peak=memory_mib()
    fmt=lambda x:'unavailable' if x is None else f'{x:.1f} MiB'
    print(f'{label}: current={fmt(current)}; process_lifetime_peak={fmt(peak)}',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--panel',action='append',type=Path,required=True)
    parser.add_argument('--repeat',type=int,choices=(1,2,3),default=2)
    parser.add_argument('--expect-counts',nargs=3,type=int,metavar=('BASES','STATS','MARKERS'))
    parser.add_argument('--expect-present-total',type=int)
    args=parser.parse_args()
    items=tuple(WorkbookInput(p,InputRole.PANEL) for p in args.panel)
    previous=None
    print_memory('MEMORY BEFORE')
    for run in range(1,args.repeat+1):
        print(f'RUN {run}',flush=True)
        batch=parse_panels(items)
        print(f'BATCH extraction={batch.extraction_status.value}; reporting={batch.status.value}; parse_seconds={batch.seconds:.3f}',flush=True)
        for i,r in enumerate(batch.panels,1):
            print(f'Panel input {i}: extraction={r.extraction_status.value}; reporting={r.status.value}; fingerprint_verified={r.fingerprint_verified}',flush=True)
            for s in r.stages:print(f'  {s.stage}: {s.extraction_status.value}; {s.seconds:.3f}s; diagnostics={s.issue_count}')
            print('  diagnostic codes:',dict(Counter(x.code for x in r.issues)))
        if batch.extraction_status is not ValidationState.PASS:
            print('BLOCKED: batch diagnostic codes:',dict(Counter(x.code for x in batch.issues)))
            return 1
        present_total=0;totals=Counter();checks_total=Counter()
        for i,(item,r) in enumerate(zip(items,batch.panels),1):
            c=r.catalog;counts=(len(c.bases),len(c.statistics),len(c.significance))
            present=sum(x.canonical.state is MarkerState.PRESENT for x in c.significance)
            present_total+=present;totals.update(dict(zip(('bases','statistics','significance'),counts)))
            if args.expect_counts and counts!=tuple(args.expect_counts):
                print(f'FAIL: unexpected record counts in panel input {i}');return 1
            checks,errors=audit_source(item,r);checks_total.update(checks)
            print(f'  Panel input {i}: bases={counts[0]}; stats={counts[1]}; significance={counts[2]}; present={present}; source_checks={dict(checks)}; mismatches={dict(errors)}',flush=True)
            if errors:return 1
        if args.expect_present_total is not None and present_total!=args.expect_present_total:
            print('FAIL: unexpected present marker total');return 1
        digest=digest_batch(batch)
        if previous is not None and digest!=previous:
            print('FAIL: canonical digest changed between runs');return 1
        previous=digest
        print(f'TOTALS {dict(totals)}; present_markers={present_total}; source_checks={dict(checks_total)}',flush=True)
        print(f'PARSE THROUGHPUT: {sum(totals.values())/batch.seconds:.1f} records/s',flush=True)
        print_memory('MEMORY WITH CATALOGS')
        del c,r,batch
        gc.collect()
        print_memory('MEMORY AFTER RELEASE')
    print('PASS: reference extraction and source evidence checks; repeatability='+('PASS' if args.repeat>1 else 'NOT_TESTED'))
    print('NOTICE: This does not establish reporting authorization or mathematical validity.')
    return 0


if __name__=='__main__':
    try:sys.exit(main())
    except Exception as exc:
        print(f'FAIL: validator error ({type(exc).__name__}). No raw input values displayed.',file=sys.stderr)
        sys.exit(1)
