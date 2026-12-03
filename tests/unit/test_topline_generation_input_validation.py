from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZIP_DEFLATED

from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink
from app.skills.topline_generation.input_validation import (
    DEFAULT_LIMITS, InputLimits, InputRole, InputValidationError,
    WorkbookInput, inspect_workbook, validate_inputs, verify_fingerprint, read_verified_snapshot,
)


class InputValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.panel = self.make_book("panel.xlsx", True)
        self.template = self.make_book("template.xlsx", False)

    def make_book(self, name, panel, extra=None):
        path = self.root / name
        wb = Workbook()
        wb.active.title = "Contents" if panel else "Hedonics"
        wb.active["A1"] = "Synthetic"
        if panel:
            for name in ("Tables", "Percents", "Markers"):
                wb.create_sheet(name)["A1"] = "Synthetic"
        if extra:
            extra(wb)
        wb.save(path)
        wb.close()
        return path

    def item(self, path=None, role=InputRole.PANEL):
        return WorkbookInput(path if path is not None else self.panel, role)

    def fails(self, code, function, *args):
        with self.assertRaises(InputValidationError) as ctx:
            function(*args)
        self.assertEqual(ctx.exception.code, code)

    def rewrite(self, name, change):
        out = self.root / name
        with ZipFile(self.panel) as src, ZipFile(out, "w", ZIP_DEFLATED) as dst:
            for info in src.infolist():
                dst.writestr(info.filename, change(info.filename, src.read(info)))
        return out

    def test_valid_panel_and_hash_unchanged(self):
        before = self.panel.read_bytes()
        m = inspect_workbook(self.item())
        self.assertEqual(m.sha256, sha256(before).hexdigest())
        self.assertEqual(m.size_bytes, len(before))
        self.assertEqual(m.sheet_names, ("Contents", "Tables", "Percents", "Markers"))
        self.assertEqual(before, self.panel.read_bytes())
        self.assertIsNone(m.panel_identity)
        self.assertIsNone(m.project_identity)

    def test_template_role_does_not_require_panel_sheets(self):
        m = inspect_workbook(self.item(self.template, InputRole.TEMPLATE))
        self.assertEqual(m.sheet_names, ("Hedonics",))

    def test_missing_file(self):
        self.fails("MISSING_FILE", inspect_workbook, self.item(self.root / "none.xlsx"))

    def test_nonregular_path(self):
        path = self.root / "dir.xlsx"
        path.mkdir()
        self.fails("NOT_REGULAR_FILE", inspect_workbook, self.item(path))

    def test_extension(self):
        self.fails("UNSUPPORTED_EXTENSION", inspect_workbook, self.item(self.root / "x.xls"))

    def test_renamed_text(self):
        path = self.root / "fake.xlsx"
        path.write_text("not a workbook")
        self.fails("NOT_XLSX", inspect_workbook, self.item(path))

    def test_truncated_zip(self):
        path = self.root / "broken.xlsx"
        path.write_bytes(self.panel.read_bytes()[:80])
        self.fails("INVALID_ARCHIVE", inspect_workbook, self.item(path))

    def test_not_excel_zip(self):
        path = self.root / "other.xlsx"
        with ZipFile(path, "w") as z:
            z.writestr("hello.txt", "hello")
        self.fails("NOT_XLSX", inspect_workbook, self.item(path))

    def test_missing_panel_sheet(self):
        self.fails("MISSING_PANEL_SHEETS", inspect_workbook, self.item(self.template))

    def test_file_size(self):
        self.fails("FILE_LIMIT", inspect_workbook, self.item(), replace(DEFAULT_LIMITS, max_file_bytes=10))

    def test_member_size(self):
        self.fails("ARCHIVE_LIMIT", inspect_workbook, self.item(), replace(DEFAULT_LIMITS, max_member_bytes=10))

    def test_expanded_size(self):
        self.fails("ARCHIVE_LIMIT", inspect_workbook, self.item(), replace(DEFAULT_LIMITS, max_expanded_bytes=10))

    def test_archive_entry_count(self):
        self.fails("ARCHIVE_LIMIT", inspect_workbook, self.item(), replace(DEFAULT_LIMITS, max_archive_entries=1))

    def test_compression_ratio(self):
        self.fails("ARCHIVE_LIMIT", inspect_workbook, self.item(), replace(DEFAULT_LIMITS, max_compression_ratio=1))

    def test_duplicate_content(self):
        copied = self.root / "other-panel.xlsx"
        copied.write_bytes(self.panel.read_bytes())
        self.fails("DUPLICATE_CONTENT", validate_inputs, "run", (
            self.item(self.template, InputRole.TEMPLATE), self.item(), self.item(copied)))

    def test_valid_batch(self):
        m = validate_inputs("run", (self.item(self.template, InputRole.TEMPLATE), self.item()))
        self.assertEqual(m.run_id, "run")
        self.assertEqual(len(m.workbooks), 2)

    def test_invalid_roles(self):
        self.fails("INVALID_INPUT_ROLES", validate_inputs, "run", (self.item(),))

    def test_invalid_run_identifier(self):
        self.fails("INVALID_RUN_ID", validate_inputs, " ", (self.item(),))

    def test_input_count_limit(self):
        self.fails("INPUT_LIMIT", validate_inputs, "run", (self.item(), self.item(self.template, InputRole.TEMPLATE)), replace(DEFAULT_LIMITS, max_inputs=1))

    def test_fingerprint_mismatch(self):
        m = inspect_workbook(self.item())
        verify_fingerprint(self.item(), m)
        self.panel.write_bytes(self.template.read_bytes())
        self.fails("INPUT_CHANGED", verify_fingerprint, self.item(), m)

    def test_verified_snapshot_and_role(self):
        m = inspect_workbook(self.item())
        self.assertEqual(read_verified_snapshot(self.item(), m), self.panel.read_bytes())
        self.fails("INPUT_CHANGED", verify_fingerprint, self.item(self.panel, InputRole.TEMPLATE), m)

    def test_external_relationship(self):
        def extra(wb):
            wb.active["A1"].hyperlink = "https://example.invalid/"
        path = self.make_book("external.xlsx", True, extra)
        self.fails("EXTERNAL_REFERENCE", inspect_workbook, self.item(path))

    def test_internal_hyperlink_is_not_external(self):
        def extra(wb):
            wb.active["A1"].hyperlink = Hyperlink(ref="A1", location="Tables!A1", display="Internal")
        path = self.make_book("internal.xlsx", True, extra)
        self.assertEqual(inspect_workbook(self.item(path)).role, InputRole.PANEL)

    def test_unsafe_member_name(self):
        with ZipFile(self.panel, "a") as z:
            z.writestr("../escape.txt", "test")
        self.fails("UNSAFE_ARCHIVE", inspect_workbook, self.item())

    def test_duplicate_member_case(self):
        with ZipFile(self.panel, "a") as z:
            z.writestr("XL/WORKBOOK.XML", "test")
        self.fails("UNSAFE_ARCHIVE", inspect_workbook, self.item())

    def test_macro_member(self):
        with ZipFile(self.panel, "a") as z:
            z.writestr("xl/vbaProject.bin", b"synthetic")
        self.fails("UNSUPPORTED_CONTENT", inspect_workbook, self.item())

    def test_dtd(self):
        def change(name, data):
            if name == "xl/worksheets/sheet1.xml":
                return b'<!DOCTYPE worksheet [<!ENTITY x "test">]>' + data
            return data
        path = self.rewrite("dtd.xlsx", change)
        self.fails("UNSAFE_XML", inspect_workbook, self.item(path))

    def test_invalid_xml(self):
        path = self.rewrite("malformed.xlsx", lambda n, d: b"<broken" if n == "xl/worksheets/sheet1.xml" else d)
        self.fails("INVALID_XML", inspect_workbook, self.item(path))

    def test_sheet_coordinate_limit(self):
        path = self.make_book("wide.xlsx", True, lambda w: setattr(w.active["Z20"], "value", 1))
        self.fails("SHEET_LIMIT", inspect_workbook, self.item(path), replace(DEFAULT_LIMITS, max_columns=20))

    def test_sheet_count_limit(self):
        self.fails("SHEET_LIMIT", inspect_workbook, self.item(), replace(DEFAULT_LIMITS, max_sheets=2))

    def test_cell_count_limit(self):
        self.fails("SHEET_LIMIT", inspect_workbook, self.item(), replace(DEFAULT_LIMITS, max_cells=1))

    def test_preservation_warning(self):
        with ZipFile(self.panel, "a") as z:
            z.writestr("xl/printerSettings/printerSettings1.bin", b"synthetic")
        self.assertIn("PRESERVATION_REVIEW_REQUIRED", inspect_workbook(self.item()).preservation_warnings)

    def test_invalid_limit(self):
        with self.assertRaises(ValueError):
            InputLimits(max_file_bytes=0)


if __name__ == "__main__":
    unittest.main()
