"""Synthetic identity fixtures; no client values or identifiers."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink

from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import (
    InputRole, InputValidationError, WorkbookInput, inspect_workbook, verify_fingerprint,
)
from app.skills.topline_generation.table_discovery import SHEETS, discover_panel_tables
from app.skills.topline_generation.identity_extraction import (
    extract_panel_identities, product_identifier, question_identifier, validate_panel_set,
)


class IdentityExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "arbitrary-name.xlsx"
        self.wb = Workbook()
        self.addCleanup(self.wb.close)
        c = self.wb.active
        c.title = "Contents"
        c.append(["Table name", "Percents", "Markers", "Rows"])
        c.append([None, "(Tables) Project: Synthetic - Test - Panel 7"])
        titles = ("Q33.1 Synthetic", "Q33.2 Synthetic", "P1. Preference", "S8-S9. Summary")
        for i, title in enumerate(titles, 1):
            c.append([f"Table {i}", "Percents", "Markers", title])
        for j, sheet in enumerate(SHEETS, 1):
            ws = self.wb.create_sheet(sheet)
            ws.append(["JH", "Project: Synthetic - Test - Panel 7"])
            for i, title in enumerate(titles, 1):
                ws.append(["BL"])
                ws.append(["TB", "Return to contents sheet"])
                start = ws.max_row
                ws.append(["VT", title])
                ws.append(["CT", f"Table {i}", None, "Synthetic banner"])
                ws.append(["CH", None, "Overall", None, "Another group"])
                ws.append(["CL", "Total Interviews", "Prototype (Code A-007)", "Control (Code 0012)", "Prototype (Code A-007)", "Total", "25 – 29 years old"])
                ws.append(["RT", "Total Interviews", 10, 10, 10, 10, 10])
                ws.append(["PV", "Response", 0, 0, 0, 0, 0])
                ws.append(["FT", "Synthetic footer"])
                c.cell(i+2, j).hyperlink = Hyperlink(ref=c.cell(i+2,j).coordinate, location=f"{sheet}!B{start}")

    def run_identity(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.PANEL)
        manifest = inspect_workbook(item)
        catalog = discover_panel_tables(item, manifest)
        self.assertEqual(catalog.status, ValidationState.PASS, catalog.issues)
        result = extract_panel_identities(item, manifest, catalog)
        verify_fingerprint(item, manifest)
        return result

    def assert_review(self, code):
        result = self.run_identity()
        self.assertEqual(result.status, ValidationState.REVIEW_REQUIRED)
        self.assertIn(code, {i.code for i in result.issues})
        return result

    def test_explicit_panel_and_provenance(self):
        r = self.run_identity()
        self.assertEqual(r.status, ValidationState.PASS, r.issues)
        self.assertEqual(r.panel.panel_id, "7")
        self.assertEqual(r.panel.project_id, "synthetic-test")
        self.assertEqual(len(r.panel.evidence), 4)
        self.assertEqual({e.location.worksheet for e in r.panel.evidence}, {"Contents", *SHEETS})
        self.assertEqual(len(r.tables), 12)
        self.assertEqual(r.tables[0].question_location.coordinate, "B4")

    def test_question_identifiers(self):
        r = self.run_identity()
        self.assertEqual({t.question_id for t in r.tables}, {"Q33.1", "Q33.2", "P1", "S8-S9"})
        self.assertEqual({t.question_id for t in r.tables if t.compound_question}, {"S8-S9"})
        self.assertEqual(question_identifier("S8 . Summary"), "S8")
        self.assertEqual(question_identifier("F0. Household"), "F0")
        self.assertEqual(question_identifier("q14.2. Label"), "Q14.2")

    def test_malformed_questions_not_truncated(self):
        for title in ("Q33.1abc", "Q33.1/Q33.2", "Q1..2 Label", "Question Q1", "Q1-unknown", "Q33 .1 Label", "Q33 . 1 Label", "Q1 / Q2 Label"):
            with self.subTest(title=title):
                self.assertIsNone(question_identifier(title))

    def test_consumed_dot_cannot_truncate_decimal(self):
        for title in ("Q33. 1 LIKING", "q45.2. 3 Label", "Q33.\t1 Label", "S8-S9. 1 Label", "P1. 2 Preference", "Q1 & Q2 Label", "Q1 + Q2 Label"):
            with self.subTest(title=title):
                self.assertIsNone(question_identifier(title))
        self.assertEqual(question_identifier("Q33.1. LIKING"), "Q33.1")
        self.assertEqual(question_identifier("Q001.02 Label"), "Q001.02")

    def test_spaced_decimal_blocks_identity_extraction(self):
        self.wb["Contents"]["D3"] = "Q33. 1 Synthetic"
        for name in SHEETS:
            self.wb[name]["B4"] = "Q33. 1 Synthetic"
        self.assert_review("UNRESOLVED_QUESTION")

    def test_missing_question_review(self):
        self.wb["Contents"]["D3"] = "Unknown variable"
        for name in SHEETS:
            self.wb[name]["B4"] = "Unknown variable"
        self.assert_review("UNRESOLVED_QUESTION")

    def test_repeated_product_occurrences_preserved(self):
        t = self.run_identity().tables[0]
        self.assertEqual([(x.column, x.product_code) for x in t.columns], [(3,"A-007"),(4,"0012"),(5,"A-007"),(6,None),(7,None)])
        self.assertEqual(t.columns[0].location.coordinate, "C7")
        self.assertEqual(t.columns[0].raw_label, "Prototype (Code A-007)")
        self.assertEqual(t.columns[0].product_name, "Prototype")

    def test_product_patterns(self):
        self.assertEqual(product_identifier("New product (Code 00001)"), ("00001", "New product"))
        self.assertEqual(product_identifier("New product (CODE ab_7)"), ("ab_7", "New product"))
        for text in ("202", "Age 25", "Product A", "Product (Code)", "Product (Code 1) (Code 2)", "Product (Code A B)", "=Product (Code 123)"):
            self.assertIsNone(product_identifier(text))

    def test_reordered_columns_preserve_coordinates(self):
        ws = self.wb["Markers"]
        ws["C7"], ws["D7"] = ws["D7"].value, ws["C7"].value
        r = self.run_identity()
        self.assertEqual(r.status, ValidationState.PASS)
        t = next(t for t in r.tables if t.boundary.worksheet == "Markers" and t.boundary.table_number == 1)
        self.assertEqual(t.columns[0].product_code, "0012")
        self.assertEqual(t.columns[0].location.coordinate, "C7")

    def test_conflicting_panel_header(self):
        self.wb["Markers"]["B1"] = "Project: Synthetic - Test - Panel 8"
        self.assertIsNone(self.assert_review("PROJECT_PANEL_CONFLICT").panel)

    def test_conflicting_project_header(self):
        self.wb["Percents"]["B1"] = "Project: Different project - Panel 7"
        self.assertIsNone(self.assert_review("PROJECT_PANEL_CONFLICT").panel)

    def test_missing_panel_not_inferred_from_filename(self):
        self.path = self.path.with_name("PANEL 1.xlsx")
        for name in SHEETS:
            self.wb[name]["B1"] = "Project: Synthetic - Test"
        self.wb["Contents"]["B2"] = "(Tables) Project: Synthetic - Test"
        self.assertIsNone(self.assert_review("INVALID_PROJECT_HEADER").panel)

    def test_missing_header_one_sheet(self):
        self.wb["Tables"]["B1"] = None
        self.assertIsNone(self.assert_review("MISSING_PROJECT_HEADER").panel)

    def test_project_spacing_and_case(self):
        self.wb["Markers"]["B1"] = "Project: SYNTHETIC- Test - Panel 7"
        self.assertEqual(self.run_identity().status, ValidationState.PASS)

    def test_missing_contents_project_header_allowed(self):
        self.wb["Contents"]["B2"] = None
        r = self.run_identity()
        self.assertEqual(r.status, ValidationState.PASS)
        self.assertEqual(len(r.panel.evidence), 3)

    def test_contents_panel_conflict(self):
        self.wb["Contents"]["B2"] = "(Tables) Project: Synthetic - Test - Panel 9"
        self.assert_review("PROJECT_PANEL_CONFLICT")

    def test_malformed_product_code(self):
        for name in SHEETS:
            self.wb[name]["C7"] = "Prototype (Code)"
        self.assert_review("UNRESOLVED_PRODUCT_CODE")

    def test_cross_sheet_column_conflict(self):
        self.wb["Markers"]["C7"] = "Prototype (Code 007)"
        self.assert_review("CROSS_SHEET_COLUMN_IDENTITY")

    def test_code_label_conflict(self):
        for name in SHEETS:
            self.wb[name]["C7"] = "Other (Code A-007)"
        self.assert_review("PRODUCT_LABEL_CONFLICT")

    def test_missing_cl_row(self):
        for name in SHEETS:
            self.wb[name]["A7"] = "BL"
        self.assert_review("COLUMN_HEADER_COUNT")

    def test_no_explicit_products(self):
        for name in SHEETS:
            for row in self.wb[name].iter_rows():
                if row[0].value == "CL":
                    for cell in row[2:5]:
                        cell.value = "Uncoded product"
        self.assert_review("NO_EXPLICIT_PRODUCT_CODES")

    def test_unaccepted_discovery_rejected(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.PANEL)
        m = inspect_workbook(item)
        c = replace(discover_panel_tables(item,m), status=ValidationState.REVIEW_REQUIRED)
        r = extract_panel_identities(item,m,c)
        self.assertEqual(r.status, ValidationState.REVIEW_REQUIRED)
        self.assertEqual(r.tables, ())
        self.assertEqual(r.issues[0].code, "DISCOVERY_NOT_ACCEPTED")

    def test_catalog_mismatch(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.PANEL)
        m = inspect_workbook(item)
        c = replace(discover_panel_tables(item,m), workbook_id="different")
        with self.assertRaises(InputValidationError) as err:
            extract_panel_identities(item,m,c)
        self.assertEqual(err.exception.code, "CATALOG_MISMATCH")

    def test_fingerprint_mismatch(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.PANEL)
        m = inspect_workbook(item)
        c = discover_panel_tables(item,m)
        self.wb["Contents"]["F3"] = "changed"
        self.wb.save(self.path)
        with self.assertRaises(InputValidationError) as err:
            extract_panel_identities(item,m,c)
        self.assertEqual(err.exception.code,"INPUT_CHANGED")

    def test_duplicate_panel_set(self):
        r = self.run_identity()
        self.assertIn("DUPLICATE_PANEL_IDENTITY", {i.code for i in validate_panel_set((r,r))})
        self.assertEqual(validate_panel_set((r,)), ())
        other = replace(r, panel=replace(r.panel, panel_id="8"))
        self.assertEqual(validate_panel_set((r,other)), ())
        different = replace(other, panel=replace(other.panel, project_id="other"))
        self.assertIn("PROJECT_SET_CONFLICT", {i.code for i in validate_panel_set((r,different))})

    def test_empty_or_unresolved_panel_set(self):
        r = self.run_identity()
        self.assertIn("UNRESOLVED_PANEL_SET", {i.code for i in validate_panel_set(())})
        self.assertIn("UNRESOLVED_PANEL_SET", {i.code for i in validate_panel_set((replace(r,status=ValidationState.REVIEW_REQUIRED),))})


if __name__ == "__main__":
    unittest.main()
