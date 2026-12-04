"""TG-06.6: read-only formula inventory and exact preservation checks.

Private staging guards, not execution authorization. Cache preservation is not
formula recalculation. Unknown formula/spill metadata blocks edits on its sheet.
"""
from __future__ import annotations
from dataclasses import dataclass
import re
from xml.etree import ElementTree as ET
from xml.parsers import expat
from openpyxl.utils.cell import range_boundaries

NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
Q=lambda tag: '{'+NS+'}'+tag
COORD=r'[A-Z]{1,3}[1-9][0-9]{0,6}'


def _bounds(ref):
    if not isinstance(ref,str) or not re.fullmatch(COORD+'(?::'+COORD+')?',ref):
        raise ValueError('FORMULA_RANGE_UNSUPPORTED')
    a,b,c,d=range_boundaries(ref)
    if not (1<=a<=c<=16384 and 1<=b<=d<=1048576):
        raise ValueError('FORMULA_RANGE_UNSUPPORTED')
    return a,b,c,d


def _contains(bounds,coord):
    a,b,c,d=bounds;x,y,_,_=_bounds(coord)
    return a<=x<=c and b<=y<=d


@dataclass(frozen=True,slots=True)
class FormulaCell:
    coordinate: str
    kind: str
    attributes: tuple[tuple[str,str],...]
    expression: str | None
    cache_present: bool
    cache_token: str | None


@dataclass(frozen=True,slots=True)
class SheetProtectionInventory:
    worksheet: str
    formulas: tuple[FormulaCell,...]
    protected_ranges: tuple[str,...]
    merges: tuple[str,...]
    sheet_protected: bool
    uncertainties: tuple[str,...]


def _inventory(name,xml):
    root=ET.fromstring(xml);sd=root.find(Q('sheetData'))
    if root.tag!=Q('worksheet') or sd is None:raise ValueError('FORMULA_SHEET_XML_CONFLICT')
    formulas=[];ranges=[];merges=[];issues=set();shared={};followers=[];seen=set()
    if root.find(Q('extLst')) is not None:issues.add('SHEET_EXTENSIONS_UNREVIEWED')
    for row in sd.findall(Q('row')):
        for cell in row.findall(Q('c')):
            coord=cell.get('r')
            if not coord or coord in seen:raise ValueError('FORMULA_CELL_IDENTITY_CONFLICT')
            seen.add(coord);_bounds(coord)
            if 'cm' in cell.attrib or 'vm' in cell.attrib or cell.find(Q('extLst')) is not None:
                issues.add('CELL_METADATA_UNREVIEWED')
            fs=cell.findall(Q('f'));vs=cell.findall(Q('v'))
            if not fs:continue
            if len(fs)!=1 or len(vs)>1:raise ValueError('FORMULA_CELL_XML_CONFLICT')
            f=fs[0];kind=f.get('t','normal');ref=f.get('ref');si=f.get('si')
            formulas.append(FormulaCell(coord,kind,tuple(sorted(f.attrib.items())),f.text,bool(vs),vs[0].text if vs else None))
            ranges.append(coord)
            if (kind not in ('normal','shared','array','dataTable') or len(f)
                    or set(f.attrib)-{'t','ref','si','aca','ca','bx','dt2D','dtr','del1','del2','r1','r2'}):
                issues.add('FORMULA_TYPE_UNREVIEWED')
            if ref is not None:
                try:
                    bound=_bounds(ref)
                    if not _contains(bound,coord):raise ValueError('anchor outside range')
                    ranges.append(ref)
                except ValueError:issues.add('FORMULA_RANGE_UNRESOLVED')
            if kind in ('array','dataTable') and ref is None:issues.add('FORMULA_RANGE_UNRESOLVED')
            if kind=='shared':
                if si is None or not re.fullmatch(r'[0-9]+',si):issues.add('SHARED_FORMULA_UNRESOLVED')
                elif ref is not None:
                    if si in shared or not f.text:issues.add('SHARED_FORMULA_UNRESOLVED')
                    shared[si]=ref
                else:followers.append((si,coord))
            elif si is not None:issues.add('SHARED_FORMULA_UNRESOLVED')
    for si,coord in followers:
        try:
            if si not in shared or not _contains(_bounds(shared[si]),coord):raise ValueError('missing shared anchor')
        except ValueError:issues.add('SHARED_FORMULA_UNRESOLVED')
    for m in root.findall(Q('mergeCells')+'/'+Q('mergeCell')):
        ref=m.get('ref');_bounds(ref);merges.append(ref)
    return SheetProtectionInventory(name,tuple(formulas),tuple(sorted(set(ranges))),tuple(merges),root.find(Q('sheetProtection')) is not None,tuple(sorted(issues)))


def inspect_formula_protection(source: bytes) -> tuple[SheetProtectionInventory,...]:
    from .numerical_population import _parts,_sheet_paths
    parts=_parts(source);paths=_sheet_paths(parts)
    return tuple(_inventory(name,parts[path]) for name,path in paths.items())


def _guard_targets(parts,paths,targets):
    """Block all proposed operations (including no-ops) on protected ranges."""
    if targets and any(n.lower()=='xl/metadata.xml' for n in parts):
        raise ValueError('FORMULA_METADATA_REVIEW_REQUIRED')
    inventories={}
    for sheet,coord in targets:
        if sheet not in paths:raise ValueError('FORMULA_SHEET_CONFLICT')
        if sheet not in inventories:inventories[sheet]=_inventory(sheet,parts[paths[sheet]])
        inv=inventories[sheet]
        if inv.uncertainties:raise ValueError('FORMULA_METADATA_REVIEW_REQUIRED')
        if inv.sheet_protected:raise ValueError('FORMULA_SHEET_PROTECTED')
        if any(_contains(_bounds(ref),coord) for ref in inv.protected_ranges):raise ValueError('FORMULA_RANGE_PROTECTED')
        if any(_contains(_bounds(ref),coord) for ref in inv.merges):raise ValueError('FORMULA_MERGED_RANGE_PROTECTED')


def _spans(xml,coords):
    """Independent Expat lexical spans for physical cells, not writer regex.

    Only ASCII-compatible UTF-8 XML syntax is supported for staging.
    Preserve all bytes outside the selected cells, including comments/PIs.
    """
    xml.decode('utf-8')
    p=expat.ParserCreate(namespace_separator='}');stack=[];current=None;spans={}
    expected=[NS+'}worksheet',NS+'}sheetData',NS+'}row',NS+'}c']
    def reject(*args):raise ValueError('FORMULA_UNSAFE_XML')
    def start(name,attrs):
        nonlocal current
        stack.append(name)
        if stack==expected and attrs.get('r') in coords:
            coord=attrs['r'];i=p.CurrentByteIndex
            # Parse the end of the opening tag without treating quoted > as syntax.
            m=re.match(rb'<(?:[^<>"\']|"[^"]*"|\'[^\']*\')*>',xml[i:])
            if m is None or coord in spans:raise ValueError('FORMULA_CELL_SPAN_CONFLICT')
            current=(coord,i,i+m.end(),m.group().endswith(b'/>'))
    def end(name):
        nonlocal current
        if stack==expected and current is not None:
            coord,i,j,empty=current
            if not empty:
                k=p.CurrentByteIndex;m=re.match(rb'</[^<>]+>',xml[k:])
                if m is None:raise ValueError('FORMULA_CELL_SPAN_CONFLICT')
                j=k+m.end()
            spans[coord]=(i,j);current=None
        stack.pop()
    p.StartElementHandler=start;p.EndElementHandler=end;p.StartDoctypeDeclHandler=reject;p.ExternalEntityRefHandler=reject
    p.Parse(xml,True)
    if set(spans)!=set(coords):raise ValueError('FORMULA_CELL_SPAN_CONFLICT')
    return spans


def _outside(xml,spans):
    last=0;segments=[]
    for coord,(i,j) in sorted(spans.items(),key=lambda x:x[1]):
        if i<last or j<=i:raise ValueError('FORMULA_CELL_SPAN_CONFLICT')
        segments.append((coord,xml[last:i]));last=j
    return tuple(segments),xml[last:]


def _audit_exact_preservation(before,after,paths,records):
    """Independently ensure target cell payloads are the sole content changes."""
    from .numerical_population import _cell
    if set(before)!=set(after):raise ValueError('FORMULA_PACKAGE_CONFLICT')
    groups={}
    for r in records:
        if r.worksheet not in paths:raise ValueError('FORMULA_SHEET_CONFLICT')
        group=groups.setdefault(paths[r.worksheet],{})
        if r.coordinate in group:raise ValueError('FORMULA_DUPLICATE_TARGET')
        group[r.coordinate]=r
    _guard_targets(before,paths,tuple((r.worksheet,r.coordinate) for r in records))
    for name,original in before.items():
        if name not in groups:
            if original!=after[name]:raise ValueError('FORMULA_UNINTENDED_PART_CHANGE')
            continue
        group=groups[name];new=after[name]
        old_spans=_spans(original,group);new_spans=_spans(new,group)
        if _outside(original,old_spans)!=_outside(new,new_spans):
            raise ValueError('FORMULA_UNINTENDED_XML_CHANGE')
        for coord,r in group.items():
            i,j=old_spans[coord];k,l=new_spans[coord]
            raw=original[i:j]
            # Strict lexical subset. A comment, PI, CDATA or unknown child
            # inside a target is not discarded merely because ET ignores it.
            opening=re.match(rb'<c(?:[^<>"\']|"[^"<>]*"|\'[^\'<>]*\')*?>',raw)
            if opening is None:raise ValueError('FORMULA_TARGET_SYNTAX_UNSUPPORTED')
            tag=opening.group()
            if tag.endswith(b'/>'):
                if raw!=tag:raise ValueError('FORMULA_TARGET_SYNTAX_UNSUPPORTED')
                prefix=tag[:-2]+b'>'
            else:
                if not re.fullmatch(rb'\s*(?:<v(?:/>|>[^<>]*</v>))?\s*</c>',raw[opening.end():]):
                    raise ValueError('FORMULA_TARGET_SYNTAX_UNSUPPORTED')
                prefix=tag
            if new[k:l]!=prefix+b'<v>'+r.stored.encode('ascii')+b'</v></c>':
                raise ValueError('FORMULA_TARGET_LEXICAL_CONFLICT')
            a=_cell(original,coord);b=_cell(new,coord)
            if (a.attrib!=b.attrib or a.text!=b.text or set(a.attrib)-{'r','s','t'} or a.get('t','n')!='n'
                    or len(a)>1 or any(c.tag!=Q('v') or c.attrib or len(c) for c in a)
                    or (a[0].text if len(a) else None)!=r.before
                    or len(b)!=1 or b[0].tag!=Q('v') or b[0].attrib or len(b[0]) or b[0].text!=r.stored):
                raise ValueError('FORMULA_TARGET_CONTENT_CONFLICT')
    # Compare formula expressions, attributes, caches and protected ranges
    # across ALL sheets, independently of the set of modified destinations.
    for name,path in paths.items():
        if _inventory(name,before[path])!=_inventory(name,after[path]):
            raise ValueError('FORMULA_INVENTORY_CHANGED')
