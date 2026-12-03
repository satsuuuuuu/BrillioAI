"""Extract RT evidence, reconcile equivalent columns, and preserve unknown methodology.

Extraction PASS is not reporting acceptance. Only externally approved, fingerprint-bound
metadata can resolve eligibility, weighting and shared respondent populations.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter

from .banner_extraction import BannerCatalog, BannerColumn
from .contracts import (BaseKind, NumericValue, RespondentBase, SourceLocation,
                        StatisticalScope, SubjectKind, Unit, ValidationState, ValueState)
from .input_validation import (DEFAULT_LIMITS, InputLimits, InputRole, InputValidationError,
                               WorkbookInput, WorkbookManifest, read_verified_snapshot)
from .table_discovery import M, R, P, SHEETS


def _norm(value: str) -> str:
    return " ".join(value.split()).casefold()


@dataclass(frozen=True, slots=True)
class BaseDefinition:
    """Caller-supplied approved evidence, not an authorization mechanism.

    Exact table, full column semantic key and normalized RT label are required.
    A shared_group_id must be explicit, never inferred from equal numbers.
    """
    table_number: int
    column_key: tuple
    base_label: str
    condition_id: str
    kind: BaseKind
    unit: Unit
    evidence_id: str
    weighting_id: str | None = None
    shared_group_id: str | None = None

    def __post_init__(self):
        if type(self.table_number) is not int or self.table_number < 1 or not isinstance(self.column_key, tuple):
            raise ValueError("Explicit table and column identity required")
        if any(not isinstance(s, str) or not s.strip() for s in (self.base_label, self.condition_id, self.evidence_id)):
            raise ValueError("Base label, eligibility and evidence reference required")
        allowed = {BaseKind.UNWEIGHTED_RESPONDENTS: (Unit.COUNT,),
                   BaseKind.WEIGHTED_RESPONDENTS: (Unit.WEIGHTED_COUNT,),
                   BaseKind.PRODUCT_EVALUATIONS: (Unit.COUNT, Unit.WEIGHTED_COUNT)}
        if not isinstance(self.kind, BaseKind) or not isinstance(self.unit, Unit) or self.unit not in allowed.get(self.kind, ()):
            raise ValueError("Explicit compatible base type and unit required")
        if self.unit is Unit.WEIGHTED_COUNT:
            if not isinstance(self.weighting_id, str) or not self.weighting_id.strip():
                raise ValueError("Weighted base requires methodology reference")
        elif self.weighting_id is not None:
            raise ValueError("Unweighted definition cannot carry weighting ID")
        if self.shared_group_id is not None and (not isinstance(self.shared_group_id, str) or not self.shared_group_id.strip()):
            raise ValueError("Invalid shared group ID")
        if self.shared_group_id is not None and self.kind is BaseKind.PRODUCT_EVALUATIONS:
            raise ValueError("Shared respondent group cannot be product-evaluation count")
        hash(self.column_key)

    @property
    def key(self):
        return (self.table_number, self.column_key, _norm(self.base_label))


@dataclass(frozen=True, slots=True)
class BaseMetadata:
    workbook_id: str
    definitions: tuple[BaseDefinition, ...]


@dataclass(frozen=True, slots=True)
class BaseObservation:
    table_number: int
    question_id: str
    column: BannerColumn
    raw_label: str
    label_location: SourceLocation
    location: SourceLocation
    value: NumericValue
    definition: BaseDefinition | None

    @property
    def key(self):
        return (self.table_number, self.column.semantic_key, _norm(self.raw_label))


@dataclass(frozen=True, slots=True)
class BaseIssue:
    code: str
    worksheet: str | None
    row: int | None
    message: str


@dataclass(frozen=True, slots=True)
class BaseRecord:
    base: RespondentBase
    observations: tuple[BaseObservation, ...]
    metadata_resolved: bool


@dataclass(frozen=True, slots=True)
class BaseCatalog:
    workbook_id: str
    status: ValidationState  # reporting readiness for this stage only
    extraction_status: ValidationState  # numeric/structural reconciliation only
    observations: tuple[BaseObservation, ...]
    records: tuple[BaseRecord, ...]  # only cross-sheet consistent records
    issues: tuple[BaseIssue, ...]
    unresolved_metadata_count: int


def _raw_numeric_tokens(data: bytes, sheet: str, rows: set[int]) -> dict[str, str]:
    """Preserve exact serialized numeric evidence, avoiding float conversion loss."""
    with ZipFile(BytesIO(data)) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        nodes = [n for n in wb.findall(f"{M}sheets/{M}sheet") if n.get("name") == sheet]
        if len(nodes) != 1:
            raise ValueError("Ambiguous worksheet")
        rid = nodes[0].get(R + "id")
        matches = [n for n in rels.findall(P + "Relationship") if n.get("Id") == rid]
        if len(matches) != 1:
            raise ValueError("Ambiguous worksheet relationship")
        rel = matches[0]
        target = rel.get("Target", "")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl",target))
        if (rel.get("TargetMode", "").casefold() == "external" or not rel.get("Type", "").endswith("/worksheet")
                or not path.startswith("xl/") or not path.endswith(".xml") or "\\" in path):
            raise ValueError("Unsupported worksheet relationship")
        root = ET.fromstring(z.read(path))
        result = {}
        for row in root.findall(f"{M}sheetData/{M}row"):
            if int(row.get("r", "0")) not in rows:
                continue
            for cell in row.findall(M + "c"):
                coord = cell.get("r", "")
                token = cell.findtext(M + "v")
                if cell.get("t", "n") == "n" and token is not None and cell.find(M + "f") is None:
                    if coord in result:
                        raise ValueError("Duplicate numeric source cell")
                    result[coord] = token
        return result


def _value(raw, token: str | None, unit: Unit) -> NumericValue:
    if raw is None or isinstance(raw, str) and not raw.strip():
        return NumericValue(raw, None, unit, ValueState.MISSING)
    if isinstance(raw, str):
        state = {"suppressed": ValueState.SUPPRESSED, "unavailable": ValueState.UNAVAILABLE,
                 "not available": ValueState.UNAVAILABLE}.get(_norm(raw), ValueState.INVALID)
        return NumericValue(raw, None, unit, state)
    if type(raw) in (int, float) and token is not None:
        try:
            if len(token) > 128 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", token, re.ASCII):
                raise ValueError("Unsupported numeric token")
            number = Decimal(token)
            if not number.is_finite() or number < 0 or abs(number.adjusted()) > 308:
                raise ValueError("Invalid base")
            return NumericValue(token, number, unit, ValueState.PRESENT)
        except (ValueError, InvalidOperation):
            return NumericValue(token, None, unit, ValueState.INVALID)
    # Dates, booleans, error cells and formulas are not count evidence.
    return NumericValue(str(raw), None, unit, ValueState.INVALID)


def _signature(value: NumericValue):
    return value.state, value.normalized, value.unit


def extract_bases(item: WorkbookInput, manifest: WorkbookManifest, banners: BannerCatalog,
                  limits: InputLimits = DEFAULT_LIMITS, *, metadata: BaseMetadata | None = None) -> BaseCatalog:
    """Extract all RT rows; never inherit another table's denominator."""
    if item.role is not InputRole.PANEL or manifest.role is not InputRole.PANEL:
        raise InputValidationError("INVALID_INPUT_ROLES", "Base extraction requires a panel.")
    if banners.workbook_id != manifest.file_id:
        raise InputValidationError("CATALOG_MISMATCH", "Banner catalog belongs to another workbook.")
    data = read_verified_snapshot(item, manifest, limits)
    if banners.status is not ValidationState.PASS or banners.issues or not banners.tables or banners.panel is None:
        return BaseCatalog(manifest.file_id, ValidationState.REVIEW_REQUIRED, ValidationState.REVIEW_REQUIRED,
                           (), (), (BaseIssue("BANNERS_NOT_ACCEPTED", None, None, "Resolve banner issues first."),), 0)
    definitions = {}
    if metadata is not None:
        if metadata.workbook_id != manifest.file_id:
            raise InputValidationError("BASE_METADATA_MISMATCH", "Base metadata belongs to another fingerprint.")
        for d in metadata.definitions:
            if not isinstance(d, BaseDefinition) or d.key in definitions:
                raise InputValidationError("INVALID_BASE_METADATA", "Duplicate or invalid base definition.")
            definitions[d.key] = d
    issues = []
    observations = []
    used = set()

    def issue(code, sheet, row, message):
        issues.append(BaseIssue(code, sheet, row, message))

    wb = None
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        for sheet in SHEETS:
            ws = wb[sheet]
            ws.reset_dimensions()
            tables = sorted((t for t in banners.tables if t.identity.boundary.worksheet == sheet),
                            key=lambda t: t.identity.boundary.start_row)
            cursor = 0
            cl_seen = False
            statistics_seen = False
            rt_labels = set()
            pending = []
            for row, cells in enumerate(ws.iter_rows(values_only=True), 1):
                if row > limits.max_rows or len(cells) > limits.max_columns:
                    raise InputValidationError("SHEET_LIMIT", "Base extraction exceeds worksheet limits.")
                tag = cells[0] if cells else None
                if cursor >= len(tables) or row < tables[cursor].identity.boundary.start_row:
                    if tag == "RT":
                        issue("ORPHAN_BASE", sheet, row, "RT outside a validated table.")
                    continue
                t = tables[cursor]
                b = t.identity.boundary
                if tag == "CL":
                    expected = {c.identity.column: c.identity.raw_label for c in t.columns}
                    actual = {n:v for n,v in enumerate(cells[2:],3) if v is not None and (not isinstance(v,str) or v.strip())}
                    if cl_seen or expected != actual or any(c.identity.location.coordinate != f"{get_column_letter(c.identity.column)}{row}" for c in t.columns):
                        issue("CATALOG_COLUMN_MISMATCH", sheet, row, "CL differs from accepted banner catalog.")
                    cl_seen = True
                if tag in ("RW", "PV", "RS", "MK"):
                    statistics_seen = True
                if tag == "RT":
                    label = cells[1] if len(cells) > 1 else None
                    if not cl_seen or statistics_seen or not isinstance(label, str) or not label.strip() or label.lstrip().startswith("="):
                        issue("INVALID_BASE_ROW", sheet, row, "RT requires a preceding CL, an explicit text label, and must precede statistical rows.")
                    elif _norm(label) in rt_labels:
                        issue("DUPLICATE_BASE_LABEL", sheet, row, "Repeated RT label cannot establish unique denominator.")
                    else:
                        rt_labels.add(_norm(label))
                        columns = {c.identity.column for c in t.columns}
                        if any(v is not None and (not isinstance(v,str) or v.strip()) and n not in columns for n,v in enumerate(cells[2:],3)):
                            issue("UNLABELED_BASE_COLUMN", sheet, row, "RT has data outside validated column labels.")
                        for c in t.columns:
                            n = c.identity.column
                            pending.append((t, c, row, label, cells[n-1] if n <= len(cells) else None))
                if row == b.end_row:
                    if tag != "FT" or not cl_seen or not rt_labels:
                        issue("MISSING_BASE_ROW", sheet, row, "Table lacks expected CL, RT or FT evidence.")
                    cursor += 1
                    cl_seen = False
                    statistics_seen = False
                    rt_labels = set()
            if cursor != len(tables):
                issue("CATALOG_BOUNDARY_MISMATCH", sheet, None, "Not all banner tables encountered.")
            tokens = _raw_numeric_tokens(data, sheet, {p[2] for p in pending})
            for t,c,row,label,raw in pending:
                number = t.identity.boundary.table_number
                key = number, c.semantic_key, _norm(label)
                d = definitions.get(key)
                if d is not None:
                    used.add(key)
                coord = f"{get_column_letter(c.identity.column)}{row}"
                value = _value(raw, tokens.get(coord), d.unit if d else Unit.UNKNOWN)
                if value.state is not ValueState.PRESENT:
                    issue("BASE_" + value.state.value, sheet, row, f"Base at {coord} is not a usable numerical denominator.")
                observations.append(BaseObservation(number, t.identity.question_id, c, label,
                    SourceLocation(manifest.file_id, sheet, f"B{row}"),
                    SourceLocation(manifest.file_id, sheet, coord), value, d))
    except InputValidationError:
        raise
    except Exception as exc:
        raise InputValidationError("BASE_READ_ERROR", "Could not read supported RT evidence.") from exc
    finally:
        if wb is not None:
            wb.close()
    if set(definitions) - used:
        issue("UNMATCHED_BASE_METADATA", None, None, "One or more definitions did not match exported RT evidence.")
    if not observations:
        issue("NO_BASE_EVIDENCE", None, None, "No RT observations were extracted.")

    equivalent = defaultdict(list)
    for o in observations:
        equivalent[o.key].append(o)
    consistent = []
    for key, group in equivalent.items():
        if len(group) != len(SHEETS) or {o.location.worksheet for o in group} != set(SHEETS):
            issue("CROSS_SHEET_BASE_MISSING", None, None, f"Table {key[0]} has incomplete equivalent RT evidence.")
            continue
        if len({_signature(o.value) for o in group}) != 1 or len({o.question_id for o in group}) != 1:
            issue("CROSS_SHEET_BASE_CONFLICT", None, None, f"Table {key[0]} equivalent RT values or questions differ.")
            continue
        consistent.append(tuple(group))

    # Merge only explicitly bound shared populations; never sum column counts.
    def shared_key(o):
        d = o.definition
        return ("shared", o.table_number, o.question_id, o.column.banner_path,
                _norm(o.raw_label), d.shared_group_id)

    # A conflicting member must not leave a partial shared group looking resolved.
    expected_shared = defaultdict(set)
    for o in observations:
        if o.definition and o.definition.shared_group_id:
            expected_shared[shared_key(o)].add(o.key)
    grouped = defaultdict(list)
    for group in consistent:
        o = group[0]
        d = o.definition
        key = shared_key(o) if d and d.shared_group_id else ("column", o.key)
        grouped[key].extend(group)
    records = []
    for key, group in grouped.items():
        o = group[0]
        d = o.definition
        if key[0] == "shared" and {a.key for a in group} != expected_shared[key]:
            issue("SHARED_BASE_INCOMPLETE", None, None, f"Table {o.table_number} declared shared base has unresolved members.")
            continue
        if key[0] == "shared" and (len({_signature(a.value) for a in group}) != 1 or len({(a.definition.condition_id, a.definition.kind, a.definition.unit, a.definition.weighting_id) for a in group}) != 1):
            issue("SHARED_BASE_CONFLICT", None, None, f"Table {o.table_number} declared shared bases disagree.")
            continue
        if d and d.shared_group_id:
            subject_kind, subject_id = SubjectKind.SHARED_GROUP, d.shared_group_id
        elif o.column.identity.product_code is not None:
            subject_kind, subject_id = SubjectKind.PRODUCT, o.column.identity.product_code
        else:
            # A labeled group, not evidence that other columns share this population.
            subject_kind, subject_id = SubjectKind.SHARED_GROUP, "column:" + _norm(str(o.column.identity.raw_label))
        scope = StatisticalScope(banners.panel.project_id, banners.panel.panel_id, o.question_id,
            str(o.table_number), subject_kind, subject_id, o.column.banner_path,
            d.condition_id if d else "exported-rt:" + _norm(o.raw_label))
        base_id = sha256(json.dumps([manifest.file_id, key], ensure_ascii=False).encode("utf-8")).hexdigest()
        provenance = tuple(dict.fromkeys(loc for a in group for loc in (a.location, a.label_location)))
        base = RespondentBase(base_id, scope, d.kind if d else BaseKind.UNKNOWN, o.value, provenance,
                              d.weighting_id if d else None)
        records.append(BaseRecord(base, tuple(group), d is not None))
    extraction = ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS
    unresolved = sum(not r.metadata_resolved for r in records)
    if unresolved:
        issue("BASE_METADATA_REQUIRED", None, None, f"{unresolved} base records lack approved eligibility/type/weighting evidence.")
    status = ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS
    return BaseCatalog(manifest.file_id, status, extraction, tuple(observations), tuple(records), tuple(issues), unresolved)
