"""Synthetic RT fixtures; no reference research data is embedded."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from io import BytesIO

from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink

from app.skills.topline_generation.contracts import BaseKind, SubjectKind, Unit, ValidationState, ValueState
from app.skills.topline_generation.input_validation import InputRole, InputValidationError, WorkbookInput, inspect_workbook, verify_fingerprint
from app.skills.topline_generation.table_discovery import SHEETS, discover_panel_tables
from app.skills.topline_generation.identity_extraction import extract_panel_identities
from app.skills.topline_generation.banner_extraction import extract_banners
from app.skills.topline_generation.base_extraction import BaseDefinition, BaseMetadata, extract_bases


class BaseExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "synthetic.xlsx"
        self.wb = Workbook()
        self.addCleanup(self.wb.close)
        index = self.wb.active
        index.title = "Contents"
        index.append(["Table name", "Percents", "Markers", "Rows"])
        index.append([None, "(Tables) Project: Synthetic - Panel 7"])
        index.append(["Table 1", "Percents", "Markers", "Q33.1 Synthetic"])
        for j,name in enumerate(SHEETS,1):
            ws = self.wb.create_sheet(name)
            ws.append(["JH", "Project: Synthetic - Panel 7"])
            ws.append(["BL"])
            ws.append(["TB", "Return to contents sheet"])
            ws.append(["VT", "Q33.1 Synthetic"])
            ws.append(["CT", "Table 1", None, "Synthetic banner"])
            ws.append(["CI", None, None, None, "Subgroup"])
            ws.append(["CH", None, "TOTAL PRODUCT TRIED", None, "Group A"])
            ws.append(["CL", "Total eligible", "Prototype (Code 001)", "Control (Code 002)", "Prototype (Code 001)", "Control (Code 002)"])
            ws.append(["RT", "Total eligible", 10, 10, 3, 4])
            ws.append(["PV", "Response", 0, 0, 0, 0])
            ws.append(["FT", "Synthetic footer"])
            for span in ("E6:F6","C7:D7","E7:F7"):
                ws.merge_cells(span)
            index.cell(3,j).hyperlink = Hyperlink(ref=index.cell(3,j).coordinate, location=f"{name}!B3")

    def set_all(self, coord, value):
        for name in SHEETS:
            self.wb[name][coord] = value

    def prepare(self):
        self.wb.save(self.path)
        item = WorkbookInput(self.path, InputRole.PANEL)
        manifest = inspect_workbook(item)
        discovery = discover_panel_tables(item,manifest)
        self.assertEqual(discovery.status,ValidationState.PASS,discovery.issues)
        identities = extract_panel_identities(item,manifest,discovery)
        self.assertEqual(identities.status,ValidationState.PASS,identities.issues)
        banners = extract_banners(item,manifest,identities)
        self.assertEqual(banners.status,ValidationState.PASS,banners.issues)
        return item,manifest,banners

    def definitions(self, banners, *, kind=BaseKind.UNWEIGHTED_RESPONDENTS, unit=Unit.COUNT, weighting=None):
        table = next(t for t in banners.tables if t.identity.boundary.worksheet == "Tables")
        return tuple(BaseDefinition(1,c.semantic_key,"Total eligible","approved-condition",kind,unit,"synthetic-metadata",weighting) for c in table.columns)

    def run_base(self, approved=False, transform=None):
        i,m,b = self.prepare()
        metadata = None
        if approved:
            ds = self.definitions(b)
            if transform:
                ds = transform(ds)
            metadata = BaseMetadata(m.file_id,ds)
        result = extract_bases(i,m,b,metadata=metadata)
        verify_fingerprint(i,m)
        return result

    def check_issue(self, result, code):
        self.assertEqual(result.status,ValidationState.REVIEW_REQUIRED)
        self.assertIn(code,{i.code for i in result.issues})

    def test_unresolved_metadata_separate_from_extraction(self):
        r = self.run_base()
        self.assertEqual(r.extraction_status,ValidationState.PASS)
        self.check_issue(r,"BASE_METADATA_REQUIRED")
        self.assertEqual(r.unresolved_metadata_count,4)
        self.assertEqual(len(r.observations),12)
        self.assertEqual(len(r.records),4)
        self.assertTrue(all(x.base.kind is BaseKind.UNKNOWN and x.base.value.unit is Unit.UNKNOWN for x in r.records))

    def test_approved_metadata_and_provenance(self):
        r = self.run_base(True)
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        b = r.records[0].base
        self.assertEqual(b.scope.question_id,"Q33.1")
        self.assertEqual(b.scope.panel_id,"7")
        self.assertEqual(b.scope.subject_id,"001")
        self.assertEqual(b.scope.condition_id,"approved-condition")
        self.assertEqual(b.value.normalized,Decimal(10))
        self.assertEqual(len(b.provenance),6)
        self.assertEqual({p.worksheet for p in b.provenance},set(SHEETS))
        self.assertEqual({p.coordinate for p in b.provenance},{"C9","B9"})

    def test_conditional_raw_label_not_overall(self):
        r = self.run_base()
        self.assertTrue(all(x.base.scope.condition_id == "exported-rt:total eligible" for x in r.records))
        self.assertEqual({x.base.value.normalized for x in r.records},{Decimal(10),Decimal(3),Decimal(4)})

    def test_equal_product_bases_not_merged(self):
        r = self.run_base(True)
        equal = [x for x in r.records if x.base.value.normalized == 10]
        self.assertEqual(len(equal),2)
        self.assertEqual({x.base.scope.subject_id for x in equal},{"001","002"})
        self.assertNotEqual(equal[0].base.base_id,equal[1].base.base_id)

    def test_explicit_shared_group_coalesces_without_sum(self):
        r = self.run_base(True,lambda ds: tuple(replace(d,shared_group_id="shared-pair") if j<2 else d for j,d in enumerate(ds)))
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(len(r.records),3)
        group = next(x for x in r.records if x.base.scope.subject_kind is SubjectKind.SHARED_GROUP)
        self.assertEqual(group.base.value.normalized,Decimal(10))
        self.assertEqual(len(group.observations),6)
        self.assertEqual(group.base.scope.subject_id,"shared-pair")

    def test_shared_group_conflict(self):
        self.set_all("D9",11)
        r = self.run_base(True,lambda ds: tuple(replace(d,shared_group_id="shared-pair") if j<2 else d for j,d in enumerate(ds)))
        self.check_issue(r,"SHARED_BASE_CONFLICT")
        self.assertEqual(len(r.records),2)

    def test_shared_group_different_conditions_rejected(self):
        r = self.run_base(True,lambda ds: tuple(replace(d,shared_group_id="pair",condition_id=f"condition-{j}") if j<2 else d for j,d in enumerate(ds)))
        self.check_issue(r,"SHARED_BASE_CONFLICT")

    def test_shared_group_does_not_cross_banner(self):
        self.set_all("E9",10)
        self.set_all("F9",10)
        r = self.run_base(True,lambda ds: tuple(replace(d,shared_group_id="pair") for d in ds))
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(len(r.records),2)
        self.assertNotEqual(r.records[0].base.scope.banner_path,r.records[1].base.scope.banner_path)

    def test_incomplete_shared_group_not_emitted(self):
        self.wb["Markers"]["D9"] = 11
        r = self.run_base(True,lambda ds: tuple(replace(d,shared_group_id="pair") if j<2 else d for j,d in enumerate(ds)))
        self.check_issue(r,"SHARED_BASE_INCOMPLETE")
        self.assertEqual(len(r.records),2)

    def test_rt_after_statistics_rejected(self):
        for name in SHEETS:
            ws = self.wb[name]
            for c in range(1,7):
                a,b = ws.cell(9,c),ws.cell(10,c)
                a.value,b.value = b.value,a.value
        self.check_issue(self.run_base(),"INVALID_BASE_ROW")

    def test_nonproduct_label_preserves_group_scope(self):
        # Explicit labels without product codes are not evidence of shared membership.
        for name in SHEETS:
            ws = self.wb[name]
            ws["C8"] = "Group total"
        r = self.run_base(True)
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(r.records[0].base.scope.subject_kind,SubjectKind.SHARED_GROUP)
        self.assertEqual(r.records[0].base.scope.subject_id,"column:group total")
        self.assertEqual(len(r.records),4)

    def test_zero_present(self):
        self.set_all("C9",0)
        r = self.run_base(True)
        self.assertEqual(r.status,ValidationState.PASS)
        self.assertEqual(r.records[0].base.value.state,ValueState.PRESENT)
        self.assertEqual(r.records[0].base.value.normalized,0)

    def test_missing_not_zero(self):
        self.set_all("C9",None)
        r = self.run_base(True)
        self.check_issue(r,"BASE_MISSING")
        self.assertIsNone(r.records[0].base.value.normalized)
        self.assertEqual(r.records[0].base.value.state,ValueState.MISSING)

    def test_suppressed_and_unavailable(self):
        self.set_all("C9","Suppressed")
        self.set_all("D9","Not available")
        r = self.run_base(True)
        self.check_issue(r,"BASE_SUPPRESSED")
        self.check_issue(r,"BASE_UNAVAILABLE")
        self.assertEqual(r.records[0].base.value.raw,"Suppressed")
        self.assertEqual(r.records[1].base.value.state,ValueState.UNAVAILABLE)

    def test_invalid_text_formula_boolean_negative(self):
        for coord,value in zip(("C9","D9","E9","F9"),("-","=1+1",True,-1)):
            self.set_all(coord,value)
        r = self.run_base(True)
        self.check_issue(r,"BASE_INVALID")
        self.assertTrue(all(x.base.value.state is ValueState.INVALID for x in r.records))

    def test_fractional_unknown_not_assumed_weighted(self):
        self.set_all("C9",2.125)
        r = self.run_base()
        self.assertEqual(r.extraction_status,ValidationState.PASS)
        self.assertEqual(r.records[0].base.value.normalized,Decimal("2.125"))
        self.assertIs(r.records[0].base.kind,BaseKind.UNKNOWN)

    def test_fractional_unweighted_rejected(self):
        self.set_all("C9",2.125)
        r = self.run_base(True)
        self.check_issue(r,"BASE_INVALID")
        self.assertIsNone(r.records[0].base.value.normalized)

    def test_fractional_weighted_and_exact_token(self):
        self.set_all("C9",2.125)
        i,m,b = self.prepare()
        ds = self.definitions(b,kind=BaseKind.WEIGHTED_RESPONDENTS,unit=Unit.WEIGHTED_COUNT,weighting="synthetic-weight")
        r = extract_bases(i,m,b,metadata=BaseMetadata(m.file_id,ds))
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(r.records[0].base.value.raw,"2.125")
        self.assertEqual(r.records[0].base.value.normalized,Decimal("2.125"))
        self.assertEqual(r.records[0].base.weighting_id,"synthetic-weight")

    def test_exact_xml_decimal_avoids_binary_float_rounding(self):
        self.set_all("C9",1.25)
        self.wb.save(self.path)
        original = self.path.read_bytes()
        token = b"1.250000000000000123"
        out = BytesIO()
        with ZipFile(BytesIO(original)) as src, ZipFile(out,"w") as dst:
            for member in src.infolist():
                data = src.read(member)
                if member.filename in ("xl/worksheets/sheet2.xml","xl/worksheets/sheet3.xml","xl/worksheets/sheet4.xml"):
                    old = b'<c r="C9" t="n"><v>1.25</v></c>'
                    self.assertIn(old,data)
                    data = data.replace(old,old.replace(b"1.25",token))
                dst.writestr(member,data)
        self.path.write_bytes(out.getvalue())
        i = WorkbookInput(self.path,InputRole.PANEL)
        m = inspect_workbook(i)
        b = extract_banners(i,m,extract_panel_identities(i,m,discover_panel_tables(i,m)))
        ds = self.definitions(b,kind=BaseKind.WEIGHTED_RESPONDENTS,unit=Unit.WEIGHTED_COUNT,weighting="synthetic-weight")
        r = extract_bases(i,m,b,metadata=BaseMetadata(m.file_id,ds))
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(r.records[0].base.value.normalized,Decimal(token.decode()))
        self.assertEqual(r.records[0].base.value.raw,token.decode())

    def test_multiple_approved_base_types_remain_distinct(self):
        for name in SHEETS:
            ws = self.wb[name]
            ws.insert_rows(10)
            for col,v in enumerate(["RT","Weighted eligible",9.5,10.5,2.5,3.5],1):
                ws.cell(10,col,v)
        def both(ds):
            return (*ds,*(replace(d,base_label="Weighted eligible",kind=BaseKind.WEIGHTED_RESPONDENTS,
                         unit=Unit.WEIGHTED_COUNT,weighting_id="synthetic-weight") for d in ds))
        r = self.run_base(True,both)
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual(len(r.records),8)
        self.assertEqual({x.base.kind for x in r.records},{BaseKind.UNWEIGHTED_RESPONDENTS,BaseKind.WEIGHTED_RESPONDENTS})

    def test_weighted_requires_evidence(self):
        i,m,b = self.prepare()
        with self.assertRaises(ValueError):
            self.definitions(b,kind=BaseKind.WEIGHTED_RESPONDENTS,unit=Unit.WEIGHTED_COUNT)

    def test_product_evaluations_not_respondents(self):
        i,m,b = self.prepare()
        ds = self.definitions(b,kind=BaseKind.PRODUCT_EVALUATIONS)
        r = extract_bases(i,m,b,metadata=BaseMetadata(m.file_id,ds))
        self.assertEqual(r.status,ValidationState.PASS)
        self.assertIs(r.records[0].base.kind,BaseKind.PRODUCT_EVALUATIONS)

    def test_reordered_column_cross_sheet(self):
        ws = self.wb["Markers"]
        ws["E8"],ws["F8"] = ws["F8"].value,ws["E8"].value
        ws["E9"],ws["F9"] = ws["F9"].value,ws["E9"].value
        r = self.run_base(True)
        self.assertEqual(r.status,ValidationState.PASS,r.issues)
        self.assertEqual({o.location.coordinate for o in r.records[2].observations},{"E9","F9"})

    def test_cross_sheet_value_conflict(self):
        self.wb["Markers"]["C9"] = 11
        r = self.run_base(True)
        self.check_issue(r,"CROSS_SHEET_BASE_CONFLICT")
        self.assertEqual(len(r.records),3)
        self.assertEqual(len(r.observations),12)

    def test_cross_sheet_label_conflict(self):
        self.wb["Markers"]["B9"] = "Different eligibility"
        r = self.run_base()
        self.check_issue(r,"CROSS_SHEET_BASE_MISSING")
        self.assertEqual(len(r.records),0)

    def test_missing_rt(self):
        self.wb["Markers"]["A9"] = "BL"
        r = self.run_base()
        self.check_issue(r,"MISSING_BASE_ROW")
        self.check_issue(r,"CROSS_SHEET_BASE_MISSING")

    def test_multiple_distinct_rt_rows(self):
        for name in SHEETS:
            ws = self.wb[name]
            ws.insert_rows(10)
            for col,v in enumerate(["RT","Alternate base",8,8,2,3],1):
                ws.cell(10,col,v)
        r = self.run_base()
        self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        self.assertEqual(len(r.records),8)
        self.assertEqual(len({x.base.base_id for x in r.records}),8)

    def test_duplicate_rt_label(self):
        for name in SHEETS:
            ws = self.wb[name]
            ws.insert_rows(10)
            for col,v in enumerate(["RT","Total eligible",8,8,2,3],1):
                ws.cell(10,col,v)
        self.check_issue(self.run_base(),"DUPLICATE_BASE_LABEL")

    def test_unlabeled_base_column(self):
        self.set_all("G9",5)
        self.check_issue(self.run_base(),"UNLABELED_BASE_COLUMN")

    def test_invalid_base_label(self):
        self.set_all("B9",None)
        self.check_issue(self.run_base(),"INVALID_BASE_ROW")

    def test_unmatched_metadata(self):
        r = self.run_base(True,lambda ds: (*ds,replace(ds[0],base_label="Unknown base")))
        self.check_issue(r,"UNMATCHED_BASE_METADATA")

    def test_fingerprint_bound_metadata(self):
        i,m,b = self.prepare()
        with self.assertRaises(InputValidationError) as exc:
            extract_bases(i,m,b,metadata=BaseMetadata("different",self.definitions(b)))
        self.assertEqual(exc.exception.code,"BASE_METADATA_MISMATCH")

    def test_duplicate_metadata_rejected(self):
        i,m,b = self.prepare()
        ds = self.definitions(b)
        with self.assertRaises(InputValidationError) as exc:
            extract_bases(i,m,b,metadata=BaseMetadata(m.file_id,(*ds,ds[0])))
        self.assertEqual(exc.exception.code,"INVALID_BASE_METADATA")

    def test_unaccepted_banner_catalog(self):
        i,m,b = self.prepare()
        r = extract_bases(i,m,replace(b,status=ValidationState.REVIEW_REQUIRED))
        self.check_issue(r,"BANNERS_NOT_ACCEPTED")
        self.assertFalse(r.records)

    def test_changed_snapshot(self):
        i,m,b = self.prepare()
        self.wb["Markers"]["C9"] = 11
        self.wb.save(self.path)
        with self.assertRaises(InputValidationError) as exc:
            extract_bases(i,m,b)
        self.assertEqual(exc.exception.code,"INPUT_CHANGED")

    def test_catalog_mismatch(self):
        i,m,b = self.prepare()
        with self.assertRaises(InputValidationError) as exc:
            extract_bases(i,m,replace(b,workbook_id="different"))
        self.assertEqual(exc.exception.code,"CATALOG_MISMATCH")

    def test_template_rejected(self):
        i,m,b = self.prepare()
        with self.assertRaises(InputValidationError) as exc:
            extract_bases(replace(i,role=InputRole.TEMPLATE),m,b)
        self.assertEqual(exc.exception.code,"INVALID_INPUT_ROLES")


if __name__ == "__main__":
    unittest.main()
