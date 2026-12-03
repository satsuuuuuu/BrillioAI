"""Read-only OOXML structural evidence. No destination inference or write permission."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from types import MappingProxyType
from typing import Mapping
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl.styles.numbers import BUILTIN_FORMATS
from openpyxl.utils.cell import get_column_letter, column_index_from_string

from .contracts import SourceLocation, ValidationState
from .destination_contracts import CellSnapshot, CellState
from .input_validation import (InputRole, WorkbookInput, WorkbookManifest, InputLimits,
                               DEFAULT_LIMITS, InputValidationError, inspect_workbook,
                               read_verified_snapshot, verify_fingerprint)

M = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
P = '{http://schemas.openxmlformats.org/package/2006/relationships}'
Attrs = tuple[tuple[str, str], ...]


def _attrs(node) -> Attrs:
    return tuple(sorted(node.attrib.items())) if node is not None else ()


def _flag(value, default=False):
    if value is None:
        return default
    if value in ('1', 'true'):
        return True
    if value in ('0', 'false'):
        return False
    raise ValueError('Invalid XML boolean')


def _integer(value, minimum=0, maximum=2**31-1):
    if value is None or not re.fullmatch(r'[0-9]{1,10}', value):
        raise ValueError('Invalid XML integer')
    n = int(value)
    if not minimum <= n <= maximum:
        raise ValueError('XML integer outside supported range')
    return n


def _coordinate(ref):
    match = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})', ref or '')
    if not match:
        raise ValueError('Invalid coordinate')
    row, col = int(match[2]), column_index_from_string(match[1])
    if row > 1048576 or col > 16384:
        raise ValueError('Coordinate exceeds Excel bounds')
    return row, col


@dataclass(frozen=True, slots=True)
class CellRange:
    min_row: int
    min_col: int
    max_row: int
    max_col: int

    @property
    def reference(self):
        start = f'{get_column_letter(self.min_col)}{self.min_row}'
        end = f'{get_column_letter(self.max_col)}{self.max_row}'
        return start if start == end else f'{start}:{end}'

    def contains(self, row, col):
        return self.min_row <= row <= self.max_row and self.min_col <= col <= self.max_col


def _range(ref, limits):
    parts = (ref or '').split(':')
    if len(parts) not in (1, 2):
        raise ValueError('Invalid cell range')
    r, c = _coordinate(parts[0]); rr, cc = _coordinate(parts[-1])
    if r > rr or c > cc or rr > limits.max_rows or cc > limits.max_columns:
        raise ValueError('Invalid or excessive cell range')
    return CellRange(r, c, rr, cc)


@dataclass(frozen=True, slots=True)
class StyleEvidence:
    style_id: int
    number_format_id: int
    number_format: str | None
    locked: bool | None
    attributes: Attrs
    xml: str


@dataclass(frozen=True, slots=True)
class DimensionEvidence:
    start: int
    end: int
    hidden: bool | None
    style_id: int | None
    attributes: Attrs


@dataclass(frozen=True, slots=True)
class CellEvidence:
    snapshot: CellSnapshot
    explicit: bool
    xml_type: str | None
    serialized_value: str | None
    formula_attributes: Attrs = ()
    merge_role: str = 'NONE'
    # Retain rich text/shared string identity in addition to decoded text.
    string_index: int | None = None
    inline_string_xml: str | None = None


@dataclass(frozen=True, slots=True)
class InspectionIssue:
    code: str
    worksheet: str | None = None


@dataclass(frozen=True, slots=True)
class SheetInspection:
    workbook_id: str
    name: str
    visibility: str
    declared_range: CellRange | None
    explicit_range: CellRange | None
    occupied_range: CellRange | None
    merges: tuple[CellRange, ...]
    rows: tuple[DimensionEvidence, ...]
    columns: tuple[DimensionEvidence, ...]
    default_rows_hidden: bool
    protected: bool
    protection_attributes: Attrs
    features: tuple[str, ...]
    cells: Mapping[str, CellEvidence]
    styles: tuple[StyleEvidence, ...]
    limits: InputLimits

    def cell_at(self, coordinate: str) -> CellEvidence:
        """Absent serialized cells are blank, not pre-authorized destinations."""
        row, col = _coordinate(coordinate)
        if row > self.limits.max_rows or col > self.limits.max_columns:
            raise ValueError('Cell outside inspection limits')
        if coordinate in self.cells:
            return self.cells[coordinate]
        return _cell(self, coordinate, None, ())


@dataclass(frozen=True, slots=True)
class TemplateInspection:
    manifest: WorkbookManifest
    status: ValidationState
    preservation_status: ValidationState
    sheets: tuple[SheetInspection, ...]
    styles: tuple[StyleEvidence, ...]
    workbook_protection: Attrs
    package_parts: tuple[tuple[str, str], ...]
    shared_strings_xml: tuple[str, ...]
    issues: tuple[InspectionIssue, ...]
    fingerprint_verified: bool


def _target(rel):
    target = rel.get('Target', '')
    if not target or '\\' in target or '%' in target or '?' in target or '#' in target or rel.get('TargetMode', '').lower() == 'external':
        raise ValueError('Unsupported package relationship')
    path = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join('xl', target))
    if not path.startswith('xl/') or not path.endswith('.xml'):
        raise ValueError('Unsupported XML part')
    return path


def _strings(node):
    # Ignore phonetic annotation text, retain rich text runs in source order.
    return ''.join((x.text or '') for child in node for x in ([child] if child.tag == M+'t' else child.findall(M+'t') if child.tag == M+'r' else []))


def _styles(root):
    if root is None:
        return (StyleEvidence(0, 0, 'General', True, (), ''),)
    custom = {}
    for node in root.findall(f'{M}numFmts/{M}numFmt'):
        i = _integer(node.get('numFmtId'))
        if i in custom or not node.get('formatCode'):
            raise ValueError('Ambiguous number format')
        custom[i] = node.get('formatCode')
    parents = root.findall(f'{M}cellStyleXfs/{M}xf')
    styles = []
    for i, node in enumerate(root.findall(f'{M}cellXfs/{M}xf')):
        parent = None
        if node.get('xfId') is not None:
            parent = parents[_integer(node.get('xfId'), 0, len(parents)-1)]
        fmt = _integer(node.get('numFmtId', '0'))
        if node.get('applyNumberFormat') == '0' and parent is not None:
            fmt = _integer(parent.get('numFmtId', '0'))
        protection = node.find(M+'protection')
        if not _flag(node.get('applyProtection'), protection is not None):
            protection = parent.find(M+'protection') if parent is not None else None
        locked = _flag(protection.get('locked')) if protection is not None and protection.get('locked') is not None else True
        styles.append(StyleEvidence(i, fmt, custom.get(fmt, BUILTIN_FORMATS.get(fmt)), locked, _attrs(node), ET.tostring(node, encoding='unicode')))
    if not styles:
        raise ValueError('Missing cell styles')
    return tuple(styles)


def _dimension(node, start, end, style_attr, styles, default_hidden=False):
    sid = _integer(node.get(style_attr), 0, len(styles)-1) if node.get(style_attr) is not None else None
    return DimensionEvidence(start, end, _flag(node.get('hidden'), default_hidden), sid, _attrs(node))


def _bounds(points):
    if not points:
        return None
    return CellRange(min(x[0] for x in points), min(x[1] for x in points), max(x[0] for x in points), max(x[1] for x in points))


def _cell(sheet, coordinate, node, shared):
    row, col = _coordinate(coordinate)
    r = next((x for x in sheet.rows if x.start == row), None)
    c = next((x for x in sheet.columns if x.start <= col <= x.end), None)
    hidden = sheet.visibility != 'visible' or (r.hidden if r else sheet.default_rows_hidden) or bool(c and c.hidden)
    merge = next((x for x in sheet.merges if x.contains(row, col)), None)
    role = 'NONE' if merge is None else 'ANCHOR' if (row, col) == (merge.min_row, merge.min_col) else 'CHILD'
    styles = sheet.styles
    if node is not None and node.get('s') is not None:
        sid = _integer(node.get('s'), 0, len(styles)-1)
    else:
        inherited = {x.style_id for x in (r,c) if x is not None and x.style_id is not None}
        # Do not guess conflicting row/column inheritance.
        sid = next(iter(inherited)) if len(inherited) == 1 else 0 if not inherited else None
    style = styles[sid] if sid is not None else None
    typ = node.get('t', 'n') if node is not None else None
    token = node.findtext(M+'v') if node is not None else None
    formula = node.find(M+'f') if node is not None else None
    inline = node.find(M+'is') if node is not None else None
    state, raw, number, index = CellState.BLANK, None, None, None
    if formula is not None:
        state, raw = CellState.FORMULA, '=' + (formula.text or '')
    elif typ == 's':
        index = _integer(token, 0, len(shared)-1)
        state, raw = CellState.TEXT, _strings(shared[index])
    elif typ == 'inlineStr':
        state, raw = CellState.TEXT, _strings(inline) if inline is not None else ''
    elif typ == 'str':
        state, raw = CellState.TEXT, token if token is not None else ''
    elif token not in (None, ''):
        if typ == 'n':
            if len(token) > 128 or not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', token):
                raise ValueError('Invalid numeric token')
            number = Decimal(token)
            if not number.is_finite() or abs(number.adjusted()) > 308:
                raise ValueError('Unsupported numeric token')
            state, raw = CellState.NUMBER, token
        elif typ == 'b':
            state, raw = CellState.BOOLEAN, _flag(token)
        elif typ == 'e':
            state, raw = CellState.ERROR, token
        else:
            state, raw = CellState.OTHER, token
    elif typ not in (None, 'n'):
        state, raw = CellState.OTHER, ''
    snap = CellSnapshot(SourceLocation(sheet.workbook_id, sheet.name, coordinate), state, raw, number,
                        sid, style.number_format if style else None, merge is not None,
                        sheet.protected, style.locked if style else None, bool(hidden), False)
    return CellEvidence(snap, node is not None, typ, token, _attrs(formula), role, index,
                        ET.tostring(inline, encoding='unicode') if inline is not None else None)


def _sheet(root, name, visibility, workbook_id, styles, shared, limits, issues):
    if root.tag != M+'worksheet' or visibility not in ('visible','hidden','veryHidden'):
        raise ValueError('Unsupported worksheet')
    declared = root.find(M+'dimension')
    declared = _range(declared.get('ref'), limits) if declared is not None else None
    default = root.find(M+'sheetFormatPr')
    default_hidden = _flag(default.get('zeroHeight')) if default is not None else False
    protection = root.find(M+'sheetProtection')
    protected = _flag(protection.get('sheet')) if protection is not None else False
    rows, columns, nodes, points = [], [], {}, []
    for r in root.findall(f'{M}sheetData/{M}row'):
        row = _integer(r.get('r'), 1, min(limits.max_rows,1048576))
        if rows and row <= rows[-1].start:
            raise ValueError('Duplicate or unordered worksheet row')
        rows.append(_dimension(r,row,row,'s',styles,default_hidden))
        for n in r.findall(M+'c'):
            coord = n.get('r'); rr, cc = _coordinate(coord)
            if rr != row or cc > limits.max_columns or coord in nodes:
                raise ValueError('Invalid or duplicate worksheet cell')
            nodes[coord] = n; points.append((rr,cc))
    for c in root.findall(f'{M}cols/{M}col'):
        start = _integer(c.get('min'), 1, 16384); end = _integer(c.get('max'), start, 16384)
        columns.append(_dimension(c,start,end,'style',styles))
    columns.sort(key=lambda x:x.start)
    if any(a.end >= b.start for a,b in zip(columns,columns[1:])):
        raise ValueError('Overlapping column definitions')
    merges = tuple(sorted((_range(n.get('ref'), limits) for n in root.findall(f'{M}mergeCells/{M}mergeCell')), key=lambda x:(x.min_row,x.min_col,x.max_row,x.max_col)))
    if len(merges) > 4096:
        raise ValueError('Merge inventory limit exceeded')
    active = []
    for a in merges:
        active = [b for b in active if b.max_row >= a.min_row]
        if (a.min_row,a.min_col)==(a.max_row,a.max_col) or any(b.min_col <= a.max_col and a.min_col <= b.max_col for b in active):
            raise ValueError('Invalid or overlapping merge ranges')
        active.append(a)
    if len(nodes) > 250000 or len(nodes)*(len(rows)+len(columns)+len(merges)) > 30_000_000:
        raise ValueError('Template inspection complexity limit exceeded')
    features = tuple(sorted({n.tag.rsplit('}',1)[-1] for n in root if n.tag.rsplit('}',1)[-1] in {'conditionalFormatting','dataValidations','drawing','legacyDrawing','tableParts','extLst','oleObjects','controls','autoFilter','pageSetup'}}))
    for feature in features:
        issues.append(InspectionIssue('FEATURE_PRESERVATION_REVIEW',name))
    # Use explicit cells and merges, not just the producer's declared dimension.
    explicit = _bounds(points)
    extent = points + [(m.min_row,m.min_col) for m in merges] + [(m.max_row,m.max_col) for m in merges]
    if declared is not None and any(not declared.contains(r,c) for r,c in extent):
        issues.append(InspectionIssue('DECLARED_RANGE_MISMATCH',name))
    sheet = SheetInspection(workbook_id,name,visibility,declared,explicit,_bounds(extent),merges,tuple(rows),tuple(columns),default_hidden,protected,_attrs(protection),features,MappingProxyType({}),styles,limits)
    cells = {coord:_cell(sheet,coord,n,shared) for coord,n in nodes.items()}
    if any(c.snapshot.state is CellState.OTHER for c in cells.values()):
        issues.append(InspectionIssue('UNSUPPORTED_CELL_TYPE',name))
    if any(c.merge_role == 'CHILD' and c.snapshot.state is not CellState.BLANK for c in cells.values()):
        issues.append(InspectionIssue('NONBLANK_MERGED_CHILD',name))
    if any(c.snapshot.number_format is None for c in cells.values()):
        issues.append(InspectionIssue('UNRESOLVED_STYLE',name))
    from dataclasses import replace
    return replace(sheet,cells=MappingProxyType(cells))


def inspect_template(item: WorkbookInput, manifest: WorkbookManifest | None = None,
                     limits: InputLimits = DEFAULT_LIMITS) -> TemplateInspection:
    """Inspect exact validated bytes; fail closed on unsupported structure."""
    if item.role is not InputRole.TEMPLATE:
        raise InputValidationError('INVALID_INPUT_ROLE','Template inspection requires TEMPLATE role.')
    actual = inspect_workbook(item,limits)
    if manifest is not None and actual != manifest:
        raise InputValidationError('INPUT_CHANGED','Template manifest differs from validated input.')
    data = read_verified_snapshot(item,actual,limits)
    issues = [InspectionIssue(code) for code in actual.preservation_warnings]
    try:
        with ZipFile(BytesIO(data)) as z:
            wb = ET.fromstring(z.read('xl/workbook.xml'))
            rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
            relations = {}
            for rel in rels.findall(P+'Relationship'):
                rid = rel.get('Id')
                if not rid or rid in relations:
                    raise ValueError('Ambiguous package relationship')
                relations[rid] = rel
            def part(kind):
                matches = [r for r in relations.values() if r.get('Type','').endswith('/'+kind)]
                if len(matches)>1:
                    raise ValueError('Ambiguous workbook part')
                return ET.fromstring(z.read(_target(matches[0]))) if matches else None
            styles = _styles(part('styles'))
            ss = part('sharedStrings')
            shared = tuple(ss.findall(M+'si')) if ss is not None else ()
            sheets, seen = [], set()
            for node in wb.findall(f'{M}sheets/{M}sheet'):
                rel = relations[node.get(R+'id')]
                if not rel.get('Type','').endswith('/worksheet'):
                    raise ValueError('Not ordinary worksheet')
                path = _target(rel)
                if path in seen:
                    raise ValueError('Duplicate worksheet part')
                seen.add(path)
                sheets.append(_sheet(ET.fromstring(z.read(path)),node.get('name'),node.get('state','visible'),actual.file_id,styles,shared,limits,issues))
            if tuple(s.name for s in sheets) != actual.sheet_names:
                raise ValueError('Worksheet inventory mismatch')
            protection = _attrs(wb.find(M+'workbookProtection'))
            if wb.find(M+'extLst') is not None or wb.find(M+'definedNames') is not None:
                issues.append(InspectionIssue('WORKBOOK_FEATURE_PRESERVATION_REVIEW'))
            package = tuple(sorted((p.filename,sha256(z.read(p)).hexdigest()) for p in z.infolist() if not p.is_dir()))
            strings_xml = tuple(ET.tostring(s,encoding='unicode') for s in shared)
    except (ValueError, KeyError, IndexError, InvalidOperation, ET.ParseError, TypeError) as exc:
        raise InputValidationError('TEMPLATE_STRUCTURE_UNSUPPORTED','Template contains invalid or unsupported structural evidence.') from exc
    verify_fingerprint(item,actual,limits)
    blocking = {'DECLARED_RANGE_MISMATCH','UNSUPPORTED_CELL_TYPE','NONBLANK_MERGED_CHILD','UNRESOLVED_STYLE'}
    status = ValidationState.REVIEW_REQUIRED if any(i.code in blocking for i in issues) else ValidationState.PASS
    # Inspection never certifies fidelity of a future workbook round trip.
    return TemplateInspection(actual,status,ValidationState.REVIEW_REQUIRED,tuple(sheets),styles,protection,package,strings_xml,tuple(issues),True)
