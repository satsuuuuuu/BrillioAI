"""Resolve explicit workbook/table/column identities; no banner inference or statistics."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from io import BytesIO
import re

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from .contracts import SourceLocation, ValidationState
from .input_validation import (
    DEFAULT_LIMITS, InputLimits, InputRole, InputValidationError,
    WorkbookInput, WorkbookManifest, read_verified_snapshot,
)
from .table_discovery import SHEETS, TableBoundary, TableCatalog


@dataclass(frozen=True, slots=True)
class IdentityEvidence:
    location: SourceLocation
    raw: str


@dataclass(frozen=True, slots=True)
class PanelIdentity:
    project_id: str  # normalized complete project title, not a filename-derived ID
    panel_id: str
    evidence: tuple[IdentityEvidence, ...]


@dataclass(frozen=True, slots=True)
class ColumnIdentity:
    column: int
    location: SourceLocation
    raw_label: str | int | float
    product_code: str | None  # None is not a resolved product or shared-group identity
    product_name: str | None


@dataclass(frozen=True, slots=True)
class TableIdentity:
    boundary: TableBoundary
    question_id: str | None
    question_location: SourceLocation
    compound_question: bool
    columns: tuple[ColumnIdentity, ...]


@dataclass(frozen=True, slots=True)
class IdentityIssue:
    code: str
    worksheet: str | None
    row: int | None
    message: str


@dataclass(frozen=True, slots=True)
class IdentityCatalog:
    workbook_id: str
    status: ValidationState
    panel: PanelIdentity | None
    tables: tuple[TableIdentity, ...]
    issues: tuple[IdentityIssue, ...]


_CODE = r"[QPSF][0-9]+(?:\.[0-9]+)*"
_QUESTION = re.compile(rf"^({_CODE}(?:\s*-\s*{_CODE})*)(?:\.(?=\s|$))?(?=\s|$)", re.I | re.ASCII)
_PROJECT = re.compile(r"^(?:\(Tables\)\s*)?Project:\s*(.+?)\s*-\s*Panel\s+([1-9][0-9]*)\s*$", re.I | re.ASCII)
_PRODUCT = re.compile(r"^(.+?)\s*\(\s*Code\s+([A-Za-z0-9][A-Za-z0-9_-]*)\s*\)\s*$", re.I | re.ASCII)
_PRODUCT_MARKER = re.compile(r"\(\s*Code\b", re.I | re.ASCII)


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _norm(value: str) -> str:
    return " ".join(value.split()).casefold()


def _project_key(value: str) -> str:
    # Only normalize case, whitespace, and whitespace around ASCII hyphens.
    return re.sub(r"\s*-\s*", "-", _norm(value))


def question_identifier(title: str) -> str | None:
    """Preserve decimal subcodes and explicit compound identifiers in VT titles."""
    raw = _text(title)
    match = _QUESTION.match(raw)
    if not match or re.match(r"\s*(?:\.\s*[0-9]|[-/]\s*[QPSF][0-9])", raw[match.end():], re.I):
        return None  # An unsupported spaced subcode/compound must not be truncated.
    # A consumed separator dot followed by a digit may be a malformed
    # decimal subcode (Q33. 1). Never reduce that title to its parent code.
    if raw[match.end()-1:match.end()] == "." and re.match(r"\s*[0-9]", raw[match.end():]):
        return None
    if re.match(r"\s*[&+,;]\s*[QPSF][0-9]", raw[match.end():], re.I | re.ASCII):
        return None
    return re.sub(r"\s+", "", match[1]).upper()


def product_identifier(label: str) -> tuple[str, str] | None:
    """Return exact code and descriptive name from an explicit (Code ...) suffix."""
    raw = _text(label)
    match = _PRODUCT.fullmatch(raw)
    if raw.startswith("=") or not match or len(_PRODUCT_MARKER.findall(raw)) != 1 or not match[1].strip():
        return None
    return match[2], match[1].strip()


def extract_panel_identities(item: WorkbookInput, manifest: WorkbookManifest,
                             catalog: TableCatalog,
                             limits: InputLimits = DEFAULT_LIMITS) -> IdentityCatalog:
    """Consume a trusted discovery catalog and the same fingerprint-verified bytes.

    PASS establishes supported identity extraction only. Banner paths, conditions,
    product-group membership and statistical eligibility still require validation.
    """
    if item.role is not InputRole.PANEL or manifest.role is not InputRole.PANEL:
        raise InputValidationError("INVALID_INPUT_ROLES", "Identity extraction requires a panel.")
    if catalog.workbook_id != manifest.file_id:
        raise InputValidationError("CATALOG_MISMATCH", "Discovery catalog belongs to another workbook.")
    data = read_verified_snapshot(item, manifest, limits)
    if catalog.status is not ValidationState.PASS or catalog.issues or not catalog.tables:
        return IdentityCatalog(manifest.file_id, ValidationState.REVIEW_REQUIRED, None, (), (
            IdentityIssue("DISCOVERY_NOT_ACCEPTED", None, None, "Resolve discovery issues before extracting identities."),
        ))
    issues = []
    evidence = []
    tables = []
    def issue(code, sheet, row, message):
        issues.append(IdentityIssue(code, sheet, row, message))
    def loc(sheet, row, col):
        return SourceLocation(manifest.file_id, sheet, f"{get_column_letter(col)}{row}")
    def header(sheet, row, raw):
        match = _PROJECT.fullmatch(_text(raw))
        if match and _project_key(match[1]):
            evidence.append((_project_key(match[1]), match[2], IdentityEvidence(loc(sheet, row, 2), raw)))
        else:
            issue("INVALID_PROJECT_HEADER", sheet, row, "Expected explicit project title and panel number.")
    wb = None
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        for sheet in ("Contents", *SHEETS):
            ws = wb[sheet]
            ws.reset_dimensions()
            boundaries = sorted((t for t in catalog.tables if t.worksheet == sheet), key=lambda t: t.start_row)
            cursor = 0
            cl_rows = []
            header_count = 0
            for row, cells in enumerate(ws.iter_rows(values_only=True), 1):
                if row > limits.max_rows or len(cells) > limits.max_columns:
                    raise InputValidationError("SHEET_LIMIT", "Identity extraction exceeds configured worksheet limits.")
                a = cells[0] if cells else None
                b = cells[1] if len(cells) > 1 else None
                if sheet == "Contents":
                    if _text(b).casefold().startswith(("(tables) project:", "project:")):
                        header(sheet, row, b)
                    continue
                if a == "JH" and b is not None and (not isinstance(b, str) or b.strip()):
                    header(sheet, row, b)
                    header_count += 1
                if cursor >= len(boundaries):
                    continue
                t = boundaries[cursor]
                if row < t.start_row:
                    continue
                if row == t.title_row and (a != "VT" or _text(b) != t.variable_title):
                    issue("CATALOG_TITLE_MISMATCH", sheet, row, "VT differs from discovery catalog.")
                if a == "CL" and row <= t.end_row:
                    cl_rows.append((row, cells))
                if row == t.end_row:
                    if a != "FT":
                        issue("CATALOG_BOUNDARY_MISMATCH", sheet, row, "Expected FT at catalog boundary.")
                    q = question_identifier(t.variable_title)
                    if q is None:
                        issue("UNRESOLVED_QUESTION", sheet, t.title_row, "Unsupported or missing explicit variable identifier.")
                    columns = []
                    if len(cl_rows) != 1:
                        issue("COLUMN_HEADER_COUNT", sheet, t.start_row, "Expected exactly one CL row within table.")
                    else:
                        cl_row, values = cl_rows[0]
                        for col, raw in enumerate(values[2:], 3):
                            if raw is None or (isinstance(raw, str) and not raw.strip()):
                                continue
                            if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
                                issue("UNSUPPORTED_COLUMN_LABEL", sheet, cl_row, "Unsupported column label type.")
                                continue
                            parsed = product_identifier(raw) if isinstance(raw, str) else None
                            if isinstance(raw, str) and (_text(raw).startswith("=") or (_PRODUCT_MARKER.search(raw) and parsed is None)):
                                issue("UNRESOLVED_PRODUCT_CODE", sheet, cl_row, f"Unsupported explicit product label at {get_column_letter(col)}.")
                            columns.append(ColumnIdentity(col, loc(sheet, cl_row, col), raw,
                                                          parsed[0] if parsed else None, parsed[1] if parsed else None))
                        if not columns:
                            issue("NO_COLUMN_LABELS", sheet, cl_row, "No explicit column labels found.")
                    tables.append(TableIdentity(t, q, loc(sheet, t.title_row, 2), bool(q and "-" in q), tuple(columns)))
                    cursor += 1
                    cl_rows = []
            if sheet != "Contents":
                if not header_count:
                    issue("MISSING_PROJECT_HEADER", sheet, None, "No explicit JH project and panel header.")
                if cursor != len(boundaries):
                    issue("CATALOG_BOUNDARY_MISMATCH", sheet, None, "Not all catalog boundaries were encountered.")
    except InputValidationError:
        raise
    except Exception as exc:
        raise InputValidationError("IDENTITY_READ_ERROR", "Could not read supported identity metadata.") from exc
    finally:
        if wb is not None:
            wb.close()
    panel = None
    keys = {(project, number) for project, number, _ in evidence}
    if len(keys) != 1:
        issue("PROJECT_PANEL_CONFLICT" if keys else "MISSING_PANEL_IDENTITY", None, None,
              "Project or panel identity is missing or inconsistent across headers.")
    elif not any(i.code in {"INVALID_PROJECT_HEADER", "MISSING_PROJECT_HEADER"} for i in issues):
        project, number = next(iter(keys))
        panel = PanelIdentity(project, number, tuple(e for _, _, e in evidence))
    # Reordered columns are allowed; do not pair repeated product occurrences here.
    # Banner-aware cross-sheet association is deferred to TG-03.5.
    groups = {}
    names = {}
    for t in tables:
        groups.setdefault(t.boundary.table_number, []).append(t)
        for col in t.columns:
            if col.product_code is not None:
                names.setdefault(col.product_code, set()).add(_norm(col.product_name))
    for number, group in groups.items():
        def labels(t):
            return Counter((col.product_code, _norm(str(col.raw_label))) for col in t.columns)
        if (len(group) != len(SHEETS) or {t.boundary.worksheet for t in group} != set(SHEETS)
                or len({t.question_id for t in group}) != 1
                or any(labels(t) != labels(group[0]) for t in group[1:])):
            issue("CROSS_SHEET_COLUMN_IDENTITY", None, None, f"Table {number} question or column labels differ across sheets.")
    if any(len(labels) != 1 for labels in names.values()):
        issue("PRODUCT_LABEL_CONFLICT", None, None, "An explicit product code has conflicting descriptive labels.")
    if not names:
        issue("NO_EXPLICIT_PRODUCT_CODES", None, None, "No explicit product codes found; approved product mapping required.")
    return IdentityCatalog(manifest.file_id, ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,
                           panel, tuple(tables), tuple(issues))


def validate_panel_set(catalogs: tuple[IdentityCatalog, ...]) -> tuple[IdentityIssue, ...]:
    """Detect duplicate resolved panel identities and incompatible project titles."""
    issues = []
    if not catalogs or any(c.status is not ValidationState.PASS or c.panel is None for c in catalogs):
        issues.append(IdentityIssue("UNRESOLVED_PANEL_SET", None, None, "Each panel must have accepted identity extraction."))
    panels = [c.panel for c in catalogs if c.panel is not None]
    if len({p.project_id for p in panels}) > 1:
        issues.append(IdentityIssue("PROJECT_SET_CONFLICT", None, None, "Panel project titles are inconsistent."))
    keys = [(p.project_id, p.panel_id) for p in panels]
    if len(set(keys)) != len(keys):
        issues.append(IdentityIssue("DUPLICATE_PANEL_IDENTITY", None, None, "More than one workbook represents the same panel."))
    return tuple(issues)
