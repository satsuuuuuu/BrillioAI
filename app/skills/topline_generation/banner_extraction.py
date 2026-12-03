"""Resolve explicit CI/CH spans without forward-filling blank headers.

PASS means structural banner identity only, not respondent eligibility or statistics.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from io import BytesIO
import posixpath
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter, range_boundaries

from .contracts import SourceLocation, ValidationState
from .identity_extraction import ColumnIdentity, IdentityCatalog, PanelIdentity, TableIdentity
from .input_validation import (DEFAULT_LIMITS, InputLimits, InputRole, InputValidationError,
                               WorkbookInput, WorkbookManifest, read_verified_snapshot)
from .table_discovery import M, R, P, SHEETS


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


@dataclass(frozen=True, slots=True)
class HeaderSpan:
    level: str
    label: str
    location: SourceLocation
    first_column: int
    last_column: int


@dataclass(frozen=True, slots=True)
class BannerColumn:
    identity: ColumnIdentity
    banner_title: str
    banner_title_location: SourceLocation
    headers: tuple[HeaderSpan, ...]

    @property
    def banner_path(self) -> tuple[str, ...]:
        # Level tags distinguish a CI label from the same text used as CH.
        return ("CT:" + _norm(self.banner_title), *(
            h.level + ":" + _norm(h.label) for h in self.headers))

    @property
    def is_total_product_tried(self) -> bool:
        return (self.identity.product_code is not None and len(self.headers) == 1
                and self.headers[0].level == "CH"
                and _norm(self.headers[0].label) == "total product tried")

    @property
    def semantic_key(self) -> tuple:
        col = self.identity
        return (self.banner_path, col.product_code, _norm(str(col.raw_label)))


@dataclass(frozen=True, slots=True)
class BannerTable:
    identity: TableIdentity
    columns: tuple[BannerColumn, ...]


@dataclass(frozen=True, slots=True)
class BannerIssue:
    code: str
    worksheet: str | None
    row: int | None
    message: str


@dataclass(frozen=True, slots=True)
class BannerCatalog:
    workbook_id: str
    status: ValidationState
    panel: PanelIdentity | None
    tables: tuple[BannerTable, ...]
    issues: tuple[BannerIssue, ...]


def _merge_ranges(data: bytes, limits: InputLimits) -> dict[str, dict[int, list[tuple[int,int,int,int]]]]:
    """Read bounded merge metadata unavailable in read-only openpyxl sheets.

    Never follow external relationships. No expansion of arbitrary merge areas.
    """
    result = {}
    with ZipFile(BytesIO(data)) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        for sheet in SHEETS:
            sheets = [s for s in wb.findall(f"{M}sheets/{M}sheet") if s.get("name") == sheet]
            if len(sheets) != 1:
                raise ValueError("Ambiguous worksheet relationship.")
            rid = sheets[0].get(R + "id")
            matches = [r for r in rels.findall(P + "Relationship") if r.get("Id") == rid]
            if len(matches) != 1:
                raise ValueError("Missing worksheet relationship.")
            rel = matches[0]
            target = rel.get("Target", "")
            if rel.get("TargetMode", "").casefold() == "external" or not rel.get("Type", "").endswith("/worksheet"):
                raise ValueError("Unsupported worksheet relationship.")
            path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target))
            if not path.startswith("xl/") or not path.endswith(".xml") or "\\" in path:
                raise ValueError("Unsupported worksheet path.")
            root = ET.fromstring(z.read(path))
            ranges = {}
            for node in root.findall(f"{M}mergeCells/{M}mergeCell"):
                c1, r1, c2, r2 = range_boundaries(node.get("ref", ""))
                if (not all(type(x) is int for x in (c1,r1,c2,r2)) or not 1 <= c1 <= c2 <= limits.max_columns
                        or not 1 <= r1 <= r2 <= limits.max_rows):
                    raise ValueError("Unsupported merge bounds.")
                # Vertical spans are checked against header rows later, without expanding them.
                ranges.setdefault(r1, []).append((c1,r1,c2,r2))
            result[sheet] = ranges
    return result


def extract_banners(item: WorkbookInput, manifest: WorkbookManifest, identities: IdentityCatalog,
                    limits: InputLimits = DEFAULT_LIMITS) -> BannerCatalog:
    """Consume a validated identity catalog and fingerprint-verified panel snapshot."""
    if item.role is not InputRole.PANEL or manifest.role is not InputRole.PANEL:
        raise InputValidationError("INVALID_INPUT_ROLES", "Banner extraction requires a panel.")
    if identities.workbook_id != manifest.file_id:
        raise InputValidationError("CATALOG_MISMATCH", "Identity catalog belongs to another workbook.")
    data = read_verified_snapshot(item, manifest, limits)
    if identities.status is not ValidationState.PASS or identities.issues or not identities.tables or identities.panel is None:
        return BannerCatalog(manifest.file_id, ValidationState.REVIEW_REQUIRED, identities.panel, (), (
            BannerIssue("IDENTITIES_NOT_ACCEPTED", None, None, "Resolve identity issues before banner extraction."),))
    issues = []
    tables = []

    def issue(code, sheet, row, message):
        issues.append(BannerIssue(code, sheet, row, message))

    wb = None
    try:
        merges = _merge_ranges(data, limits)
        wb = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        for sheet in SHEETS:
            ws = wb[sheet]
            ws.reset_dimensions()
            selected = sorted((t for t in identities.tables if t.boundary.worksheet == sheet),
                              key=lambda t: t.boundary.start_row)
            cursor = 0
            headers = []
            cl_seen = False
            ct_location = None
            vertical = [m for spans in merges[sheet].values() for m in spans if m[1] != m[3]]
            for row, cells in enumerate(ws.iter_rows(values_only=True), 1):
                if row > limits.max_rows or len(cells) > limits.max_columns:
                    raise InputValidationError("SHEET_LIMIT", "Banner extraction exceeds worksheet limits.")
                if cursor >= len(selected):
                    break
                t = selected[cursor]
                b = t.boundary
                if row < b.start_row:
                    continue
                tag = cells[0] if cells else None
                if row == b.table_header_row:
                    found = [(n,v) for n,v in enumerate(cells[2:4],3) if v is not None]
                    if tag != "CT" or len(found) != 1 or not isinstance(found[0][1],str) or found[0][1].strip() != b.banner_title:
                        issue("CATALOG_BANNER_MISMATCH", sheet, row, "CT differs from the accepted discovery catalog.")
                    else:
                        ct_location = SourceLocation(manifest.file_id, sheet, f"{get_column_letter(found[0][0])}{row}")
                if tag in ("CI", "CH"):
                    if cl_seen:
                        issue("HEADER_AFTER_CL", sheet, row, "Banner header occurs after column labels.")
                    headers.append((tag, row, cells))
                if tag == "CL":
                    if cl_seen:
                        issue("REPEATED_CL", sheet, row, "Repeated column-label row.")
                    cl_seen = True
                    if any(m[2] >= 3 for m in (*merges[sheet].get(row, ()), *(m for m in vertical if m[1] < row <= m[3]))):
                        issue("UNSUPPORTED_CL_MERGE", sheet, row, "Merged data-column labels cannot establish individual identities.")
                    expected = {c.column: c.raw_label for c in t.columns}
                    actual = {col: v for col,v in enumerate(cells[2:], 3) if v is not None and (not isinstance(v,str) or v.strip())}
                    if actual != expected or any(c.location.coordinate != f"{get_column_letter(c.column)}{row}" for c in t.columns):
                        issue("CATALOG_COLUMN_MISMATCH", sheet, row, "CL differs from the accepted identity catalog.")
                if row != b.end_row:
                    continue
                if tag != "FT" or not cl_seen:
                    issue("CATALOG_BOUNDARY_MISMATCH", sheet, row, "Missing expected CL or FT.")
                levels = tuple(h[0] for h in headers)
                if levels not in ((), ("CH",), ("CI", "CH")):
                    issue("UNSUPPORTED_HEADER_LEVELS", sheet, b.start_row, "Expected optional CI followed by CH, or no group headers.")
                column_set = {c.column for c in t.columns}
                resolved = {}
                for level, hr, values in headers:
                    spans = {}
                    for c1,r1,c2,r2 in (*merges[sheet].get(hr, ()), *(m for m in vertical if m[1] < hr <= m[3])):
                        if c2 < 3:
                            continue
                        if r1 != r2 or c1 < 3:
                            issue("UNSUPPORTED_HEADER_MERGE", sheet, hr, "Header merges must stay within one row and data columns.")
                            continue
                        if any(col not in column_set for col in range(c1,c2+1)):
                            issue("HEADER_SPAN_OUTSIDE_LABELS", sheet, hr, "Merged header covers a column without an explicit CL label.")
                        raw = values[c1-1] if c1 <= len(values) else None
                        if not isinstance(raw, str) or not raw.strip() or raw.lstrip().startswith("="):
                            issue("INVALID_HEADER_LABEL", sheet, hr, "Merged group lacks an explicit text anchor.")
                            continue
                        if any(col <= len(values) and values[col-1] not in (None, "") for col in range(c1+1,c2+1)):
                            issue("HEADER_MERGE_CONFLICT", sheet, hr, "A covered cell contains conflicting header evidence.")
                        h = HeaderSpan(level, raw, SourceLocation(manifest.file_id, sheet, f"{get_column_letter(c1)}{hr}"), c1,c2)
                        for col in range(c1,c2+1):
                            if col in spans:
                                issue("OVERLAPPING_HEADER_SPANS", sheet, hr, "Header merges overlap.")
                            spans[col] = h
                    for col,raw in enumerate(values[2:],3):
                        if raw is None or isinstance(raw,str) and not raw.strip() or col in spans:
                            continue
                        if col not in column_set:
                            issue("HEADER_SPAN_OUTSIDE_LABELS", sheet, hr, "Group header lacks a column label.")
                        if not isinstance(raw,str) or raw.lstrip().startswith("="):
                            issue("INVALID_HEADER_LABEL", sheet, hr, "Group label must be explicit text.")
                            continue
                        spans[col] = HeaderSpan(level, raw, SourceLocation(manifest.file_id,sheet,f"{get_column_letter(col)}{hr}"),col,col)
                    resolved[level] = spans
                ci = resolved.get("CI", {})
                ch = resolved.get("CH", {})
                columns = []
                for col in t.columns:
                    n = col.column
                    parent, child = ci.get(n), ch.get(n)
                    if child is not None and len({ci.get(k) for k in range(child.first_column,child.last_column+1)}) > 1:
                        issue("CROSSING_HEADER_SPANS", sheet, b.start_row, "CH crosses a CI boundary.")
                    if parent is not None and child is None:
                        issue("MISSING_CHILD_HEADER", sheet, b.start_row, "CI column lacks an explicit CH group.")
                    if col.product_code is not None and child is None:
                        issue("MISSING_PRODUCT_HEADER", sheet, b.start_row, "Product column lacks explicit CH; no blank propagation.")
                    overall = child is not None and _norm(child.label) == "total product tried"
                    if overall and parent is not None:
                        issue("CONFLICTING_OVERALL_HEADER", sheet, b.start_row, "Overall product label is nested under a CI group.")
                    if "CI" in levels and child is not None and parent is None and not overall:
                        issue("MISSING_PARENT_HEADER", sheet, b.start_row, "Non-overall group lacks a CI span in a split header.")
                    if child is None and "CH" in levels and col.product_code is None and _norm(str(col.raw_label)) != "total":
                        issue("MISSING_GROUP_HEADER", sheet, b.start_row, "Ungrouped nonproduct label in a grouped table requires review.")
                    if ct_location is not None:
                        columns.append(BannerColumn(col, b.banner_title, ct_location, tuple(h for h in (parent,child) if h is not None)))
                keys = [c.semantic_key for c in columns]
                if len(set(keys)) != len(keys):
                    issue("AMBIGUOUS_BANNER_COLUMN", sheet, b.start_row, "Repeated complete banner/column identity.")
                tables.append(BannerTable(t,tuple(columns)))
                cursor += 1
                headers = []
                cl_seen = False
                ct_location = None
            if cursor != len(selected):
                issue("CATALOG_BOUNDARY_MISMATCH", sheet, None, "Not all identity tables encountered.")
    except InputValidationError:
        raise
    except Exception as exc:
        raise InputValidationError("BANNER_READ_ERROR", "Could not read supported banner metadata.") from exc
    finally:
        if wb is not None:
            wb.close()
    groups = {}
    for t in tables:
        groups.setdefault(t.identity.boundary.table_number, []).append(t)
    for number, group in groups.items():
        if (len(group) != len(SHEETS) or {t.identity.boundary.worksheet for t in group} != set(SHEETS)
                or any(Counter(c.semantic_key for c in t.columns) != Counter(c.semantic_key for c in group[0].columns) for t in group[1:])):
            issue("CROSS_SHEET_BANNER_IDENTITY", None, None, f"Table {number} semantic banner/column identities differ.")
    return BannerCatalog(manifest.file_id, ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,
                         identities.panel, tuple(tables), tuple(issues))
