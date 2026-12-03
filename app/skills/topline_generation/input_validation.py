"""Read-only XLSX preflight for BR-DP-003; no identity inference or execution."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import stat
from xml.parsers import expat
from zipfile import ZipFile, ZIP_STORED, ZIP_DEFLATED

from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string


class InputRole(StrEnum):
    PANEL = "PANEL"
    TEMPLATE = "TEMPLATE"


class InputValidationError(ValueError):
    """Structured, path-independent diagnostic; not a statistical outcome."""
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class InputLimits:
    max_file_bytes: int = 32 * 1024**2
    max_archive_entries: int = 1024
    max_member_bytes: int = 32 * 1024**2
    max_expanded_bytes: int = 128 * 1024**2
    max_compression_ratio: int = 200
    max_sheets: int = 64
    max_rows: int = 100_000
    max_columns: int = 512
    max_cells: int = 5_000_000
    max_xml_depth: int = 128
    max_inputs: int = 32

    def __post_init__(self):
        for name in self.__dataclass_fields__:
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer")


DEFAULT_LIMITS = InputLimits()
PANEL_SHEETS = frozenset({"Contents", "Tables", "Percents", "Markers"})


@dataclass(frozen=True, slots=True)
class WorkbookInput:
    path: Path
    role: InputRole

    def __post_init__(self):
        if not isinstance(self.path, Path) or not isinstance(self.role, InputRole):
            raise TypeError("Explicit local Path and InputRole required")


@dataclass(frozen=True, slots=True)
class WorkbookManifest:
    file_id: str
    role: InputRole
    sha256: str
    size_bytes: int
    expanded_bytes: int
    sheet_names: tuple[str, ...]
    preservation_warnings: tuple[str, ...]
    # Identities remain unresolved until the relevant parsing stage.
    project_identity: str | None = None
    panel_identity: str | None = None


@dataclass(frozen=True, slots=True)
class InputManifest:
    run_id: str
    workbooks: tuple[WorkbookManifest, ...]


def _fail(code: str, message: str):
    raise InputValidationError(code, message)


def _snapshot(path: Path, limits: InputLimits) -> bytes:
    if path.suffix.lower() != ".xlsx":
        _fail("UNSUPPORTED_EXTENSION", "Only XLSX is supported.")
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            _fail("NOT_REGULAR_FILE", "Input must be a regular file.")
        if info.st_size > limits.max_file_bytes:
            _fail("FILE_LIMIT", "Input exceeds file size limit.")
        with path.open("rb") as stream:
            data = stream.read(limits.max_file_bytes + 1)
        after = path.stat()
    except FileNotFoundError:
        _fail("MISSING_FILE", "Input file does not exist.")
    except OSError:
        _fail("READ_ERROR", "Input could not be read.")
    if len(data) > limits.max_file_bytes:
        _fail("FILE_LIMIT", "Input exceeds file size limit.")
    if (info.st_size, info.st_mtime_ns, info.st_ino, info.st_dev) != (
        after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev
    ) or len(data) != after.st_size:
        _fail("INPUT_CHANGED", "Input changed during snapshot read.")
    if not data.startswith(b"PK\x03\x04"):
        _fail("NOT_XLSX", "Input is not a supported ZIP-based XLSX.")
    return data


def _check_coordinate(ref: str, limits: InputLimits):
    match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", ref)
    if not match:
        _fail("INVALID_CELL_REFERENCE", "Invalid worksheet coordinate.")
    if (int(match[2]) > min(limits.max_rows, 1_048_576)
            or column_index_from_string(match[1]) > min(limits.max_columns, 16384)):
        _fail("SHEET_LIMIT", "Worksheet coordinate exceeds configured limits.")


def _inspect_xml(data: bytes, limits: InputLimits, budget: list[int]):
    """Parse XML without building a tree or permitting DTDs/entities."""
    parser = expat.ParserCreate(namespace_separator="}")
    depth = 0
    worksheet = False

    def reject_dtd(*args):
        _fail("UNSAFE_XML", "DTD and external entities are not allowed.")

    def start(name, attrs):
        nonlocal depth, worksheet
        depth += 1
        if depth > limits.max_xml_depth:
            _fail("XML_DEPTH_LIMIT", "XML nesting exceeds configured limit.")
        local = name.rsplit("}", 1)[-1]
        if depth == 1:
            worksheet = local == "worksheet"
        if local == "Relationship":
            if attrs.get("TargetMode", "").lower() == "external":
                _fail("EXTERNAL_REFERENCE", "External package relationships are not supported.")
            kind = attrs.get("Type", "").lower().rsplit("/", 1)[-1]
            if kind in {"externallink", "vbaproject", "oleobject", "activexcontrol", "connection", "connections", "querytable"}:
                _fail("UNSUPPORTED_CONTENT", "Active or externally linked content is not supported.")
        if local in {"Override", "Default"}:
            content = attrs.get("ContentType", "").lower()
            if any(s in content for s in ("macroenabled", "vbaproject", "activex", "oleobject", "externallink", "querytable", "connections")):
                _fail("UNSUPPORTED_CONTENT", "Active or externally linked content is not supported.")
        if worksheet and local == "dimension":
            for ref in attrs.get("ref", "").split(":"):
                _check_coordinate(ref, limits)
        if worksheet and local == "row" and "r" in attrs:
            if not re.fullmatch(r"[1-9][0-9]{0,6}", attrs["r"]) or int(attrs["r"]) > min(limits.max_rows, 1_048_576):
                _fail("SHEET_LIMIT", "Worksheet row exceeds configured limits.")
        if worksheet and local == "c":
            budget[0] += 1
            if budget[0] > limits.max_cells:
                _fail("SHEET_LIMIT", "Workbook cell count exceeds configured limit.")
            if "r" not in attrs:
                _fail("INVALID_CELL_REFERENCE", "Explicit cell coordinates required.")
            _check_coordinate(attrs["r"], limits)

    def end(name):
        nonlocal depth
        depth -= 1

    parser.StartDoctypeDeclHandler = reject_dtd
    parser.ExternalEntityRefHandler = reject_dtd
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(data, True)
    except expat.ExpatError:
        _fail("INVALID_XML", "Workbook contains malformed XML.")


def _archive_check(data: bytes, limits: InputLimits) -> tuple[int, tuple[str, ...]]:
    warnings = set()
    budget = [0]
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > limits.max_archive_entries:
                _fail("ARCHIVE_LIMIT", "Too many archive entries.")
            names = set()
            expanded = 0
            for item in entries:
                name = item.filename
                lower = name.casefold()
                parts = name.rstrip("/").split("/")
                if (not name or "\\" in name or any(p in {"", ".", ".."} or ":" in p for p in parts)
                        or "\x00" in item.orig_filename or lower in names
                        or stat.S_ISLNK(item.external_attr >> 16)):
                    _fail("UNSAFE_ARCHIVE", "Unsafe or duplicate archive member.")
                names.add(lower)
                if item.flag_bits & 1 or item.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
                    _fail("UNSUPPORTED_ARCHIVE", "Encrypted or unsupported ZIP entry.")
                expanded += item.file_size
                if (item.file_size > limits.max_member_bytes or expanded > limits.max_expanded_bytes
                        or item.file_size > limits.max_compression_ratio * max(item.compress_size, 1)):
                    _fail("ARCHIVE_LIMIT", "Archive expansion exceeds configured limits.")
                if any(s in lower for s in ("vbaproject", "xl/externallinks/", "xl/activex/", "xl/embeddings/", "xl/connections.xml", "xl/querytables/")):
                    _fail("UNSUPPORTED_CONTENT", "Active or externally linked content is not supported.")
                if lower.startswith(("xl/printersettings/", "xl/drawings/", "xl/charts/", "xl/pivottables/", "xl/pivotcache/", "customxml/")):
                    warnings.add("PRESERVATION_REVIEW_REQUIRED")
            if not {"[content_types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels"}.issubset(names):
                _fail("NOT_XLSX", "Required workbook package parts are missing.")
            actual_total = 0
            for item in entries:
                if item.is_dir():
                    continue
                with archive.open(item) as stream:
                    member = stream.read(limits.max_member_bytes + 1)
                actual_total += len(member)
                if (len(member) != item.file_size or len(member) > limits.max_member_bytes
                        or actual_total > limits.max_expanded_bytes):
                    _fail("ARCHIVE_LIMIT", "Archive size is inconsistent or excessive.")
                if item.filename.lower().endswith((".xml", ".rels")):
                    _inspect_xml(member, limits, budget)
            return expanded, tuple(sorted(warnings))
    except InputValidationError:
        raise
    except Exception as exc:
        # ZIP libraries expose different errors for malformed compressed data.
        raise InputValidationError("INVALID_ARCHIVE", "Workbook archive could not be validated.") from exc


def inspect_workbook(item: WorkbookInput, limits: InputLimits = DEFAULT_LIMITS) -> WorkbookManifest:
    """Return structural metadata for an explicit role, not project acceptance."""
    data = _snapshot(item.path, limits)
    expanded, warnings = _archive_check(data, limits)
    workbook = None
    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        names = tuple(workbook.sheetnames)
        if not names or len(names) > limits.max_sheets:
            _fail("SHEET_LIMIT", "Workbook sheet count is outside configured limits.")
        if len(workbook.worksheets) != len(names):
            _fail("UNSUPPORTED_SHEET", "Only ordinary worksheets are supported.")
        if item.role is InputRole.PANEL and not PANEL_SHEETS.issubset(names):
            _fail("MISSING_PANEL_SHEETS", "Panel requires Contents, Tables, Percents and Markers.")
        if not any(s.sheet_state == "visible" for s in workbook.worksheets):
            _fail("UNSUPPORTED_SHEET", "Workbook must have a visible worksheet.")
    except InputValidationError:
        raise
    except Exception as exc:
        raise InputValidationError("INVALID_WORKBOOK", "Workbook metadata could not be read.") from exc
    finally:
        if workbook is not None:
            workbook.close()
    digest = sha256(data).hexdigest()
    return WorkbookManifest(digest, item.role, digest, len(data), expanded, names, warnings)


def validate_inputs(run_id: str, inputs: tuple[WorkbookInput, ...], limits: InputLimits = DEFAULT_LIMITS) -> InputManifest:
    """Validate one template and one or more panels; reject exact duplicates."""
    if not isinstance(run_id, str) or not run_id.strip():
        _fail("INVALID_RUN_ID", "A nonempty run identifier is required.")
    if len(inputs) > limits.max_inputs:
        _fail("INPUT_LIMIT", "Too many input workbooks.")
    if (sum(i.role is InputRole.TEMPLATE for i in inputs) != 1
            or not any(i.role is InputRole.PANEL for i in inputs)):
        _fail("INVALID_INPUT_ROLES", "Exactly one template and at least one panel are required.")
    manifests = []
    seen = set()
    for item in inputs:
        record = inspect_workbook(item, limits)
        if record.sha256 in seen:
            _fail("DUPLICATE_CONTENT", "Duplicate workbook content detected.")
        seen.add(record.sha256)
        manifests.append(record)
    return InputManifest(run_id, tuple(manifests))


def read_verified_snapshot(item: WorkbookInput, expected: WorkbookManifest, limits: InputLimits = DEFAULT_LIMITS) -> bytes:
    """Return the exact verified bytes for later parsing, not a second path read."""
    if item.role is not expected.role:
        _fail("INPUT_CHANGED", "Workbook role differs from its validated manifest.")
    data = _snapshot(item.path, limits)
    if sha256(data).hexdigest() != expected.sha256:
        _fail("INPUT_CHANGED", "Workbook no longer matches its validated manifest.")
    return data


def verify_fingerprint(item: WorkbookInput, expected: WorkbookManifest, limits: InputLimits = DEFAULT_LIMITS) -> None:
    """Recheck bytes and role; future parsers must consume read_verified_snapshot."""
    read_verified_snapshot(item, expected, limits)
