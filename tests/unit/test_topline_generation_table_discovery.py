"""Synthetic fixtures only. No client workbook data in source control."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink

from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import (
    InputRole, InputValidationError, WorkbookInput, inspect_workbook,
    verify_fingerprint,
)
from app.skills.topline_generation.table_discovery import discover_panel_tables, SHEETS


class TableDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "synthetic.xlsx"
        self.wb = Workbook()
        self.addCleanup(self.wb.close)
        c = self.wb.active
        c.title = "Contents"
        c.append(["Table name", "Percents", "Markers", "Rows"])
        c.append([None, "(Tables) Project: Synthetic"])
        for i, title in enumerate(("Q1.1 Synthetic", "P1 Preference"), 1):
            c.append([f"Table {i}", "Percents", "Markers", title])
        for j, name in enumerate(SHEETS, 1):
            ws = self.wb.create_sheet(name)
            ws.append(["JH", "Synthetic project"])
            for i, title in enumerate(("Q1.1 Synthetic", "P1 Preference"), 1):
                ws.append(["BL"])
                ws.append(["TB", "Return to contents sheet"])
                start = ws.max_row
                ws.append(["VT", title])
                ws.append(["CT", f"Table {i}", "Synthetic banner" if i == 2 else None, "Synthetic banner" if i == 1 else None])
                ws.append(["CL", "Base", "Product A"])
                ws.append(["RT", "Total Interviews", 10])
                ws.append(["PV", "Response", 0])
                if name != "Percents":
                    ws.append(["MK", None, "a"])
                ws.append(["FT", "Synthetic footer"])
                cell = c.cell(i+2, j)
                cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"{name}!B{start}")

    def run_discovery(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.PANEL)
        manifest = inspect_workbook(item)
        result = discover_panel_tables(item, manifest)
        verify_fingerprint(item, manifest)
        return result

    def assert_review(self, code):
        result = self.run_discovery()
        self.assertEqual(result.status, ValidationState.REVIEW_REQUIRED)
        self.assertIn(code, {i.code for i in result.issues})
        return result

    def test_valid_all_sheets(self):
        result = self.run_discovery()
        self.assertEqual(result.status, ValidationState.PASS)
        self.assertEqual(len(result.tables), 6)
        self.assertEqual(result.verified_links, 6)
        self.assertEqual(result.structural_fallbacks, 0)
        self.assertEqual(result.issues, ())
        self.assertEqual({t.worksheet for t in result.tables}, set(SHEETS))

    def test_boundaries_inclusive_and_provenance(self):
        result = self.run_discovery()
        t = result.tables[0]
        self.assertEqual((t.start_row, t.title_row, t.table_header_row, t.end_row), (3,4,5,10))
        self.assertEqual(t.index_row, 3)
        self.assertEqual(t.workbook_id, result.workbook_id)
        self.assertEqual(t.variable_title, "Q1.1 Synthetic")
        self.assertEqual(result.tables[1].variable_title, "P1 Preference")

    def test_ct_banner_columns_c_and_d(self):
        self.assertEqual({t.banner_title for t in self.run_discovery().tables}, {"Synthetic banner"})

    def test_conflicting_banner_cells(self):
        self.wb["Tables"]["C5"] = "Different"
        self.assert_review("INVALID_HEADER")

    def test_link_missing_fallback(self):
        self.wb["Contents"]["B3"].hyperlink = None
        r = self.run_discovery()
        self.assertEqual(r.status, ValidationState.PASS)
        self.assertEqual((r.verified_links, r.structural_fallbacks), (5,1))

    def test_all_links_missing_fallback(self):
        for row in self.wb["Contents"].iter_rows(min_row=3, max_col=3):
            for cell in row:
                cell.hyperlink = None
        r = self.run_discovery()
        self.assertEqual(r.status, ValidationState.PASS)
        self.assertEqual(r.structural_fallbacks, 6)

    def test_empty_index_fallback(self):
        del self.wb["Contents"]
        self.wb.create_sheet("Contents", 0)
        r = self.run_discovery()
        self.assertEqual(r.status, ValidationState.PASS)
        self.assertEqual(r.structural_fallbacks, 6)
        self.assertTrue(all(t.index_row is None for t in r.tables))

    def test_quoted_absolute_link(self):
        self.wb["Contents"]["B3"].hyperlink.location = "'Percents'!$B$3"
        self.assertEqual(self.run_discovery().verified_links, 6)

    def test_wrong_row_link(self):
        self.wb["Contents"]["B3"].hyperlink.location = "Percents!B4"
        r = self.assert_review("INDEX_LINK_MISMATCH")
        self.assertEqual(r.verified_links, 5)
        self.assertEqual(r.structural_fallbacks, 0)

    def test_wrong_sheet_link(self):
        self.wb["Contents"]["B3"].hyperlink.location = "Tables!B3"
        self.assert_review("INDEX_LINK_MISMATCH")

    def test_index_title_mismatch(self):
        self.wb["Contents"]["D3"] = "Q1.2 Synthetic"
        self.assert_review("INDEX_TITLE_MISMATCH")

    def test_duplicate_index(self):
        self.wb["Contents"]["A4"] = "Table 1"
        self.assert_review("DUPLICATE_INDEX_TABLE")

    def test_missing_index_entry(self):
        self.wb["Contents"].delete_rows(4)
        self.assert_review("UNINDEXED_TABLE")

    def test_index_header_unrecognized(self):
        self.wb["Contents"]["D1"] = "Unknown"
        self.assert_review("INVALID_INDEX_HEADER")

    def test_orphan_index_link(self):
        self.wb["Contents"]["E3"].hyperlink = Hyperlink(ref="E3", location="Tables!B3")
        self.assert_review("ORPHAN_INDEX_LINK")

    def test_duplicate_table_number(self):
        self.wb["Tables"]["B14"] = "Table 1"
        self.assert_review("DUPLICATE_TABLE")

    def test_missing_footer_before_next_table(self):
        self.wb["Tables"]["A10"] = "BL"
        self.assert_review("MISSING_FOOTER")

    def test_missing_final_footer(self):
        ws = self.wb["Tables"]
        ws.cell(ws.max_row, 1).value = "BL"
        self.assert_review("MISSING_FOOTER")

    def test_invalid_header_order(self):
        self.wb["Tables"]["A4"] = "RT"
        self.assert_review("INVALID_HEADER")

    def test_unknown_body_tag(self):
        self.wb["Tables"]["A7"] = "XX"
        self.assert_review("INVALID_BODY_TAG")

    def test_orphan_statistic(self):
        self.wb["Tables"].append(["PV", "Orphan", 1])
        self.assert_review("ORPHAN_ROW")

    def test_cross_sheet_title_conflict(self):
        self.wb["Markers"]["B4"] = "Q1.2 Synthetic"
        self.assert_review("CROSS_SHEET_IDENTITY")

    def test_cross_sheet_table_missing(self):
        ws = self.wb["Markers"]
        ws.delete_rows(11, ws.max_row)
        self.assert_review("CROSS_SHEET_TABLE_SET")

    def test_nonconsecutive_table_numbers(self):
        self.wb["Contents"]["A4"] = "Table 17"
        for name in SHEETS:
            for row in self.wb[name].iter_rows(min_col=1, max_col=2):
                if row[0].value == "CT" and row[1].value == "Table 2":
                    row[1].value = "Table 17"
        r = self.run_discovery()
        self.assertEqual(r.status, ValidationState.PASS)
        self.assertEqual({t.table_number for t in r.tables}, {1, 17})

    def test_reordered_index(self):
        ws = self.wb["Contents"]
        vals = [[ws.cell(r, c).value for c in range(1, 5)] for r in (3, 4)]
        locations = [[ws.cell(r, c).hyperlink.location for c in range(1, 4)] for r in (3, 4)]
        for r, values, locs in zip((3, 4), reversed(vals), reversed(locations)):
            for c, value in enumerate(values, 1):
                ws.cell(r, c).value = value
            for c, location in enumerate(locs, 1):
                ws.cell(r, c).hyperlink.location = location
        r = self.run_discovery()
        self.assertEqual(r.status, ValidationState.PASS)
        self.assertEqual(r.verified_links, 6)

    def test_cross_sheet_banner_conflict(self):
        self.wb["Markers"]["D5"] = "Different banner"
        self.assert_review("CROSS_SHEET_IDENTITY")

    def test_snapshot_changed(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.PANEL)
        manifest = inspect_workbook(item)
        self.wb["Contents"]["D3"] = "Changed"
        self.wb.save(self.path)
        with self.assertRaises(InputValidationError) as err:
            discover_panel_tables(item, manifest)
        self.assertEqual(err.exception.code, "INPUT_CHANGED")

    def test_template_role_rejected(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.TEMPLATE)
        with self.assertRaises(InputValidationError) as err:
            discover_panel_tables(item, inspect_workbook(item))
        self.assertEqual(err.exception.code, "INVALID_INPUT_ROLES")


if __name__ == "__main__":
    unittest.main()
