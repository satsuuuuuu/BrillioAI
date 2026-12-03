"""Synthetic banner fixtures and negative cases; no confidential research data."""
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
from app.skills.topline_generation.identity_extraction import extract_panel_identities
from app.skills.topline_generation.banner_extraction import extract_banners


class BannerExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "synthetic.xlsx"
        self.wb = Workbook()
        self.addCleanup(self.wb.close)
        contents = self.wb.active
        contents.title = "Contents"
        contents.append(["Table name", "Percents", "Markers", "Rows"])
        contents.append([None, "(Tables) Project: Synthetic - Panel 7"])
        contents.append(["Table 1", "Percents", "Markers", "Q33.1 Synthetic"])
        for j,name in enumerate(SHEETS,1):
            ws = self.wb.create_sheet(name)
            ws.append(["JH", "Project: Synthetic - Panel 7"])
            ws.append(["BL"])
            ws.append(["TB", "Return to contents sheet"])
            ws.append(["VT", "Q33.1 Synthetic"])
            ws.append(["CT", "Table 1", None, "Synthetic banner"])
            ws.append(["CI", None, None, None, "Subgroup"])
            ws.append(["CH", None, "TOTAL PRODUCT TRIED", None, "Group A", None, "Group B"])
            ws.append(["CL", "Total Interviews", *["Prototype (Code A-007)","Control (Code 0012)"]*3])
            ws.append(["RT", "Total Interviews", 10, 10, 5, 5, 5, 5])
            ws.append(["PV", "Response", 0, 0, 0, 0, 0, 0])
            ws.append(["FT", "Synthetic footer"])
            for ref in ("E6:H6", "C7:D7", "E7:F7", "G7:H7"):
                ws.merge_cells(ref)
            contents.cell(3,j).hyperlink = Hyperlink(ref=contents.cell(3,j).coordinate, location=f"{name}!B3")

    def prepare(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path,InputRole.PANEL)
        manifest = inspect_workbook(item)
        tables = discover_panel_tables(item,manifest)
        self.assertEqual(tables.status,ValidationState.PASS,tables.issues)
        identities = extract_panel_identities(item,manifest,tables)
        self.assertEqual(identities.status,ValidationState.PASS,identities.issues)
        return item,manifest,identities

    def run_banner(self):
        item,manifest,identities = self.prepare()
        result = extract_banners(item,manifest,identities)
        verify_fingerprint(item,manifest)
        return result

    def assert_review(self,code):
        result = self.run_banner()
        self.assertEqual(result.status,ValidationState.REVIEW_REQUIRED,result.issues)
        self.assertIn(code,{i.code for i in result.issues})
        return result

    def test_valid_split_headers(self):
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(len(r.tables),3)
        self.assertEqual(sum(len(t.columns) for t in r.tables),18)
        self.assertEqual(r.panel.panel_id,"7")

    def test_merge_anchor_and_span_provenance(self):
        cols = self.run_banner().tables[0].columns
        self.assertEqual(cols[3].identity.location.coordinate,"F8")
        self.assertEqual(cols[3].banner_title_location.coordinate,"D5")
        self.assertEqual([(h.level,h.location.coordinate,h.first_column,h.last_column) for h in cols[3].headers],
                         [("CI","E6",5,8),("CH","E7",5,6)])
        self.assertEqual(cols[3].headers[0].label,"Subgroup")

    def test_overall_group_no_parent(self):
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS)
        for t in r.tables:
            self.assertEqual([c.identity.column for c in t.columns if c.is_total_product_tried],[3,4])
            self.assertEqual(t.columns[0].banner_path,("CT:synthetic banner","CH:total product tried"))

    def test_repeated_products_have_distinct_paths(self):
        cols = [c for c in self.run_banner().tables[0].columns if c.identity.product_code == "A-007"]
        self.assertEqual(len(cols),3)
        self.assertEqual(len({c.semantic_key for c in cols}),3)
        self.assertEqual(cols[1].banner_path,("CT:synthetic banner","CI:subgroup","CH:group a"))

    def test_reordered_product_columns(self):
        ws = self.wb["Markers"]
        ws["C8"],ws["D8"] = ws["D8"].value,ws["C8"].value
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        t = next(t for t in r.tables if t.identity.boundary.worksheet == "Markers")
        self.assertEqual(t.columns[0].identity.product_code,"0012")

    def test_reordered_complete_groups(self):
        ws = self.wb["Markers"]
        ws["E7"],ws["G7"] = ws["G7"].value,ws["E7"].value
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        t = next(t for t in r.tables if t.identity.boundary.worksheet == "Markers")
        self.assertEqual(t.columns[2].banner_path[-1],"CH:group b")

    def test_case_and_whitespace_normalization(self):
        self.wb["Markers"]["E7"] = "  GROUP   A  "
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS,r.issues)

    def test_cross_sheet_banner_mismatch(self):
        self.wb["Markers"]["E7"] = "Different subgroup"
        self.assert_review("CROSS_SHEET_BANNER_IDENTITY")

    def test_cross_sheet_parent_mismatch(self):
        self.wb["Markers"]["E6"] = "Different parent"
        self.assert_review("CROSS_SHEET_BANNER_IDENTITY")

    def test_missing_merge_no_forward_fill(self):
        self.wb["Tables"].unmerge_cells("C7:D7")
        r = self.assert_review("MISSING_PRODUCT_HEADER")
        c = next(t for t in r.tables if t.identity.boundary.worksheet == "Tables").columns[1]
        self.assertFalse(c.is_total_product_tried)
        self.assertEqual(c.headers,())

    def test_explicit_unmerged_labels_supported(self):
        for name in SHEETS:
            ws = self.wb[name]
            ws.unmerge_cells("C7:D7")
            ws["D7"] = "TOTAL PRODUCT TRIED"
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(sum(c.is_total_product_tried for t in r.tables for c in t.columns),6)

    def test_missing_parent_not_inherited(self):
        ws = self.wb["Tables"]
        ws.unmerge_cells("E6:H6")
        ws.merge_cells("E6:F6")
        self.assert_review("MISSING_PARENT_HEADER")

    def test_crossing_parent_boundary(self):
        ws = self.wb["Tables"]
        ws.unmerge_cells("E6:H6")
        ws.merge_cells("F6:H6")
        ws["F6"] = "Another parent"
        self.assert_review("CROSSING_HEADER_SPANS")

    def test_duplicate_complete_identity(self):
        for name in SHEETS:
            self.wb[name]["G7"] = "Group A"
        self.assert_review("AMBIGUOUS_BANNER_COLUMN")

    def test_overall_nested_under_parent_rejected(self):
        ws = self.wb["Tables"]
        ws["C6"] = "Subgroup"
        ws.merge_cells("C6:D6")
        self.assert_review("CONFLICTING_OVERALL_HEADER")

    def test_missing_merge_anchor(self):
        self.wb["Tables"]["E7"] = None
        self.assert_review("INVALID_HEADER_LABEL")

    def test_formula_header_rejected(self):
        self.wb["Tables"]["E7"] = '= "Group A"'
        self.assert_review("INVALID_HEADER_LABEL")

    def test_header_span_outside_column_labels(self):
        ws = self.wb["Tables"]
        ws.unmerge_cells("G7:H7")
        ws.merge_cells("G7:I7")
        self.assert_review("HEADER_SPAN_OUTSIDE_LABELS")

    def test_vertical_header_merge_rejected(self):
        ws = self.wb["Tables"]
        ws.unmerge_cells("E6:H6")
        ws.unmerge_cells("E7:F7")
        ws.merge_cells("E6:F7")
        self.assert_review("UNSUPPORTED_HEADER_MERGE")

    def test_header_after_cl_rejected(self):
        self.wb["Tables"]["A10"] = "CH"
        self.assert_review("HEADER_AFTER_CL")

    def test_child_only_headers(self):
        for name in SHEETS:
            ws = self.wb[name]
            ws.unmerge_cells("E6:H6")
            ws["E6"] = None
            ws["A6"] = "BL"
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(r.tables[0].columns[2].banner_path,("CT:synthetic banner","CH:group a"))

    def test_nonproduct_total_without_group(self):
        for name in SHEETS:
            ws = self.wb[name]
            ws.unmerge_cells("C7:D7")
            ws["C7"] = None
            ws["C8"] = "Total"
            ws["D7"] = "Standalone"
            ws.unmerge_cells("E6:H6")
            ws["E6"] = None
            ws["A6"] = "BL"
        r = self.run_banner()
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(r.tables[0].columns[0].headers,())
        self.assertFalse(r.tables[0].columns[0].is_total_product_tried)

    def test_unaccepted_identity_catalog(self):
        item,m,ids = self.prepare()
        r = extract_banners(item,m,replace(ids,status=ValidationState.REVIEW_REQUIRED))
        self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)
        self.assertEqual(r.tables,())
        self.assertEqual(r.issues[0].code,"IDENTITIES_NOT_ACCEPTED")

    def test_catalog_mismatch(self):
        item,m,ids = self.prepare()
        with self.assertRaises(InputValidationError) as ctx:
            extract_banners(item,m,replace(ids,workbook_id="different"))
        self.assertEqual(ctx.exception.code,"CATALOG_MISMATCH")

    def test_snapshot_changed(self):
        item,m,ids = self.prepare()
        self.path.write_bytes(self.path.read_bytes()+b"changed")
        with self.assertRaises(InputValidationError) as ctx:
            extract_banners(item,m,ids)
        self.assertEqual(ctx.exception.code,"INPUT_CHANGED")

    def test_template_role_rejected(self):
        item,m,ids = self.prepare()
        with self.assertRaises(InputValidationError) as ctx:
            extract_banners(WorkbookInput(item.path,InputRole.TEMPLATE),m,ids)
        self.assertEqual(ctx.exception.code,"INVALID_INPUT_ROLES")


if __name__ == "__main__":
    unittest.main()
