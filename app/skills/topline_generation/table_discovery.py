"""Discover QPSMR table boundaries from verified panel snapshots.

PASS means structural discovery only, never statistical acceptance.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from io import BytesIO
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook

from .contracts import ValidationState
from .input_validation import (
    DEFAULT_LIMITS, InputLimits, InputRole, InputValidationError,
    WorkbookInput, WorkbookManifest, read_verified_snapshot,
)

SHEETS = ("Tables", "Percents", "Markers")
M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
P = "{http://schemas.openxmlformats.org/package/2006/relationships}"
BODY_TAGS = frozenset({"CI", "CH", "CL", "CF", "RT", "CP", "RW", "PV", "RS", "MK", "JH", "BL"})


@dataclass(frozen=True, slots=True)
class DiscoveryIssue:
    code: str
    worksheet: str
    row: int | None
    message: str


@dataclass(frozen=True, slots=True)
class TableBoundary:
    workbook_id: str
    worksheet: str
    table_number: int
    start_row: int
    end_row: int  # inclusive FT row
    title_row: int
    table_header_row: int
    variable_title: str
    banner_title: str
    index_row: int | None = None
    link_verified: bool = False
    link_present: bool = False


@dataclass(frozen=True, slots=True)
class TableCatalog:
    workbook_id: str
    status: ValidationState
    tables: tuple[TableBoundary, ...]
    issues: tuple[DiscoveryIssue, ...]

    @property
    def verified_links(self) -> int:
        return sum(t.link_verified for t in self.tables)

    @property
    def structural_fallbacks(self) -> int:
        return sum(not t.link_present for t in self.tables)


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _norm(value):
    return " ".join(_text(value).split()).casefold()


def _number(value):
    match = re.fullmatch(r"Table\s+([1-9][0-9]{0,8})", _text(value), re.I)
    return int(match[1]) if match else None


def _rows(ws, limits):
    # Do not trust the optional worksheet dimension or allocate a full grid.
    ws.reset_dimensions()
    rows = []
    for r, values in enumerate(ws.iter_rows(min_row=1, max_col=4, values_only=True), 1):
        if r > limits.max_rows:
            raise InputValidationError("SHEET_LIMIT", "Discovery row limit exceeded.")
        rows.append(values)
    return rows


def _contents_links(data: bytes):
    """Read hyperlink metadata not exposed by openpyxl read-only worksheets."""
    with ZipFile(BytesIO(data)) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        sheets = [s for s in wb.findall(f"{M}sheets/{M}sheet") if s.get("name") == "Contents"]
        if len(sheets) != 1:
            raise ValueError("Contents relationship is ambiguous.")
        rid = sheets[0].get(R + "id")
        matches = [r for r in rels.findall(P + "Relationship") if r.get("Id") == rid]
        if len(matches) != 1:
            raise ValueError("Contents relationship is missing or ambiguous.")
        rel = matches[0]
        target = rel.get("Target", "")
        if rel.get("TargetMode", "").casefold() == "external" or not rel.get("Type", "").endswith("/worksheet"):
            raise ValueError("Unsupported Contents relationship.")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target))
        if not path.startswith("xl/") or not path.endswith(".xml") or "\\" in path:
            raise ValueError("Unsupported Contents path.")
        root = ET.fromstring(z.read(path))
        links = {}
        for link in root.findall(f"{M}hyperlinks/{M}hyperlink"):
            ref = link.get("ref", "")
            if ref in links or not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,6}", ref):
                raise ValueError("Duplicate or unsupported Contents hyperlink reference.")
            # Do not follow relationship targets or formulas.
            links[ref] = None if link.get(R + "id") else link.get("location")
        return links


def _target(location):
    if not isinstance(location, str):
        return None
    match = re.fullmatch(r"#?(?:'([^']+)'|([A-Za-z]+))!\$?B\$?([1-9][0-9]{0,6})", location)
    return (match[1] or match[2], int(match[3])) if match else None


def _scan_sheet(rows, name, workbook_id, issue):
    found = []
    start = None
    for r, values in enumerate(rows, 1):
        tag = _text(values[0])
        if tag == "TB":
            if start is not None:
                issue("MISSING_FOOTER", name, start, "New TB before prior FT.")
            start = r
            continue
        if start is None:
            if tag not in {"", "BL", "JH"} or (tag == "" and any(v is not None for v in values)):
                issue("ORPHAN_ROW", name, r, "Unexpected row outside a table.")
            continue
        if tag != "FT":
            continue
        block = rows[start - 1:r]
        tags = [_text(v[0]) for v in block]
        if len(block) < 4 or tags[:3] != ["TB", "VT", "CT"]:
            issue("INVALID_HEADER", name, start, "Expected TB, VT and CT in order.")
        elif any(t not in BODY_TAGS for t in tags[3:-1]):
            issue("INVALID_BODY_TAG", name, start, "Unsupported or repeated structural identifier within table.")
        else:
            title = _text(block[1][1])
            num = _number(block[2][1])
            banners = [_text(v) for v in block[2][2:4] if v is not None]
            banner = banners[0] if len(banners) == 1 else ""
            if not title or num is None or not banner:
                issue("INVALID_HEADER", name, start, "Missing title, table number or banner.")
            else:
                found.append(TableBoundary(workbook_id, name, num, start, r, start+1, start+2, title, banner))
        start = None
    if start is not None:
        issue("MISSING_FOOTER", name, start, "Final table has no FT.")
    if not found:
        issue("NO_TABLES", name, None, "No supported complete tables discovered.")
    seen = set()
    for t in found:
        if t.table_number in seen:
            issue("DUPLICATE_TABLE", name, t.start_row, "Repeated table number within worksheet.")
        seen.add(t.table_number)
    return found


def _reconcile(rows, links, tables, issue):
    by_sheet = {s: {} for s in SHEETS}
    for t in tables:
        by_sheet[t.worksheet].setdefault(t.table_number, []).append(t)
    numbers = set().union(*(set(v) for v in by_sheet.values()))
    for num in sorted(numbers):
        group = [t for s in SHEETS for t in by_sheet[s].get(num, [])]
        if any(len(by_sheet[s].get(num, [])) != 1 for s in SHEETS):
            issue("CROSS_SHEET_TABLE_SET", "Contents", None, f"Table {num} not unique across required sheets.")
        elif len({(_norm(t.variable_title), _norm(t.banner_title)) for t in group}) != 1:
            issue("CROSS_SHEET_IDENTITY", "Contents", None, f"Table {num} title or banner differs across sheets.")

    headers = [r for r, v in enumerate(rows, 1) if tuple(map(_norm, v)) == ("table name", "percents", "markers", "rows")]
    if not headers and not links and all(all(v is None for v in row) for row in rows):
        return tables  # Entire index unavailable; structural cross-check still required.
    if len(headers) != 1:
        issue("INVALID_INDEX_HEADER", "Contents", None, "Expected one supported Contents header.")
        return tables
    header = headers[0]
    entries = {}
    used_links = set()
    annotated = {}
    for r, v in enumerate(rows, 1):
        if r <= header:
            continue
        num = _number(v[0])
        if num is None:
            if all(x is None for x in v) or (not entries and v[0] is None and v[2] is None and v[3] is None and _text(v[1]).startswith("(Tables) Project:")):
                continue
            issue("INVALID_INDEX_ROW", "Contents", r, "Unrecognized index row.")
            continue
        if num in entries:
            issue("DUPLICATE_INDEX_TABLE", "Contents", r, "Duplicate index table number.")
            continue
        entries[num] = r
        if not _text(v[3]):
            issue("INVALID_INDEX_TITLE", "Contents", r, "Index variable title missing.")
        for col, name in zip("ABC", SHEETS):
            ref = f"{col}{r}"
            if ref in links:
                used_links.add(ref)
            candidates = by_sheet[name].get(num, [])
            if len(candidates) != 1:
                issue("INDEX_TABLE_NOT_UNIQUE", "Contents", r, f"Table {num} missing or ambiguous in {name}.")
                continue
            t = candidates[0]
            title_ok = bool(_text(v[3])) and _norm(v[3]) == _norm(t.variable_title)
            if not title_ok:
                issue("INDEX_TITLE_MISMATCH", "Contents", r, f"Table {num} title differs in {name}.")
            verified = False
            if ref in links:
                verified = _target(links[ref]) == (name, t.start_row) and title_ok
                if not verified:
                    issue("INDEX_LINK_MISMATCH", "Contents", r, f"Table {num} hyperlink does not validate against {name} boundary and title.")
            annotated[(name, t.start_row)] = replace(t, index_row=r, link_verified=verified, link_present=ref in links)
    for num in sorted(numbers - entries.keys()):
        issue("UNINDEXED_TABLE", "Contents", None, f"Table {num} not listed in Contents.")
    if set(links) - used_links:
        issue("ORPHAN_INDEX_LINK", "Contents", None, "Hyperlinks exist outside recognized index entries.")
    return [annotated.get((t.worksheet, t.start_row), t) for t in tables]


def discover_panel_tables(item: WorkbookInput, manifest: WorkbookManifest,
                          limits: InputLimits = DEFAULT_LIMITS) -> TableCatalog:
    """Accept a previously validated panel manifest; never parse a second path read.

    Integrity/role errors propagate as InputValidationError. Structural problems
    produce a catalog with diagnostics and REVIEW_REQUIRED; callers must not
    use such a catalog for generation. A manifest is trusted engine state.
    """
    if item.role is not InputRole.PANEL or manifest.role is not InputRole.PANEL:
        raise InputValidationError("INVALID_INPUT_ROLES", "Table discovery requires a panel.")
    data = read_verified_snapshot(item, manifest, limits)
    issues = []
    tables = []
    def issue(code, sheet, row, message):
        issues.append(DiscoveryIssue(code, sheet, row, message))
    wb = None
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        links = _contents_links(data)
        for name in SHEETS:
            tables.extend(_scan_sheet(_rows(wb[name], limits), name, manifest.file_id, issue))
        tables = _reconcile(_rows(wb["Contents"], limits), links, tables, issue)
    except InputValidationError:
        raise
    except Exception as exc:
        raise InputValidationError("DISCOVERY_READ_ERROR", "Could not read supported table discovery metadata.") from exc
    finally:
        if wb is not None:
            wb.close()
    status = ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS
    return TableCatalog(manifest.file_id, status, tuple(tables), tuple(issues))
