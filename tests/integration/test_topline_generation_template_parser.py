"""Integrated synthetic tests with no real project data."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock
from openpyxl import Workbook
from openpyxl.styles import Font
from app.skills.topline_generation import template_parser as tp
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, InputLimits
from app.skills.topline_generation.destination_contracts import CellState
from scripts.validate_topline_template_parser import audit_template

PASS, REVIEW, FAILED = ValidationState.PASS, ValidationState.REVIEW_REQUIRED, ValidationState.FAILED


def matrix(ws, kind='hed', row=3, col=2, slots=True):
    a=row+1; c=col+1
    ws.cell(row,col,'SUMMARY TABLE - HEDONICS / LIKING QUESTIONS' if kind=='hed' else 'JUST RIGHT SUMMARY TABLE')
    ws.cell(a,col,'Table 1')
    ws.cell(a,c,'PANEL 7: Synthetic group')
    ws.merge_cells(start_row=a,start_column=c,end_row=a,end_column=c+5)
    names=('Prototype (CODE 001)','Control (002)')
    for j in range(6):
        if kind=='hed':
            if j%2==0:
                ws.cell(a+1,c+j,('Top Box Score','Top-2 Box Score','Mean Score')[j//2]); ws.merge_cells(start_row=a+1,start_column=c+j,end_row=a+1,end_column=c+j+1)
            ws.cell(a+2,c+j,names[j%2]); ws.cell(a+3,c+j,('(a)','(B)')[j%2])
        else:
            if j%3==0:
                ws.cell(a+1,c+j,names[j//3]); ws.merge_cells(start_row=a+1,start_column=c+j,end_row=a+1,end_column=c+j+2)
            ws.cell(a+2,c+j,('Much/Somewhat too strong (4-5)','Just Right (3)','Much/Somewhat too weak (1-2)')[j%3]); ws.cell(a+3,c+j,('(a)','(B)')[j//3])
        ws.cell(a+5,c+j,20).number_format='0'
        ws.cell(a+6,c+j,'%')
        ws.cell(a+7,c+j).number_format='0.0'
        if slots: ws.cell(a+8,c+j).font=Font(bold=True)
    ws.cell(a+5,col,'All respondents'); ws.cell(a+7,col,'Q33.1 LIKING' if kind=='hed' else 'Q7 DISSOLVING')
    ws.cell(a+9 if slots else a+8,col,'90% lower case or +, 95% UPPER CASE or ++')


class TemplateParserTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'synthetic.xlsx'; self.wb=Workbook(); self.ws=self.wb.active; self.ws.title='Synthetic'
        self.addCleanup(self.wb.close)
        self.item=WorkbookInput(self.path,InputRole.TEMPLATE)
    def save(self): self.wb.save(self.path)
    def run_parser(self): self.save(); return tp.parse_template(self.item)
    def valid(self): matrix(self.ws); return self.run_parser()
    def codes(self,r): return {i.code for i in r.issues}
    def test_valid(self):
        r=self.valid(); self.assertEqual(r.extraction_status,PASS); self.assertEqual(r.status,REVIEW)
        self.assertEqual(len(r.catalog.records),18); self.assertEqual(len(r.inventory.marker_records),6); self.assertEqual(len(r.stages),11)
    def test_review_not_promoted(self):
        r=self.valid(); self.assertEqual((r.semantic_status,r.preservation_status,r.catalog.status),(REVIEW,REVIEW,REVIEW)); self.assertFalse(r.write_authorized)
    def test_zero_and_marker(self):
        matrix(self.ws); self.ws['C11']=0; self.ws['C12']='B'; r=self.run_parser()
        m={x.cell.location.coordinate:x.cell for x in r.catalog.records}; self.assertEqual(m['C11'].number,0); self.assertEqual(m['C12'].raw,'B')
    def test_repeatable(self):
        a=self.valid(); b=tp.parse_template(self.item); self.assertEqual(a.inventory,b.inventory)
    def test_no_input_modification(self):
        matrix(self.ws); self.save(); h=sha256(self.path.read_bytes()).hexdigest(); r=tp.parse_template(self.item); self.assertTrue(r.fingerprint_verified); self.assertEqual(h,sha256(self.path.read_bytes()).hexdigest())
    def test_two_sections(self):
        matrix(self.ws); matrix(self.wb.create_sheet('Second'),'jar',row=6,col=4); r=self.run_parser(); self.assertEqual(r.extraction_status,PASS); self.assertEqual(len(r.catalog.records),36)
    def test_shifted(self):
        matrix(self.ws,row=6,col=4); r=self.run_parser(); self.assertEqual(r.extraction_status,PASS); self.assertTrue(any(x.cell.location.coordinate=='E14' for x in r.catalog.records))
    def test_absent_slots(self):
        matrix(self.ws,slots=False); r=self.run_parser(); self.assertEqual(r.extraction_status,PASS); self.assertEqual(len(r.inventory.marker_records),0); self.assertEqual(r.coverage_status,REVIEW)
    def test_wrong_role(self):
        self.save(); r=tp.parse_template(WorkbookInput(self.path,InputRole.PANEL)); self.assertEqual(r.extraction_status,FAILED); self.assertIsNone(r.catalog); self.assertFalse(r.fingerprint_verified)
    def test_missing_file(self):
        r=tp.parse_template(self.item); self.assertEqual(r.extraction_status,FAILED); self.assertIsNone(r.catalog)
    def test_bad_zip(self):
        self.path.write_bytes(b'not zip'); r=tp.parse_template(self.item); self.assertEqual(r.extraction_status,FAILED); self.assertIsNone(r.catalog)
    def test_unsupported_structure(self):
        self.ws['A1']='Unsupported report'; r=self.run_parser(); self.assertIsNot(r.extraction_status,PASS); self.assertIsNone(r.catalog); self.assertTrue(r.fingerprint_verified)
    def test_malformed_question(self):
        matrix(self.ws); self.ws['B11']='Q33. 1 LIKING'; r=self.run_parser(); self.assertEqual(r.extraction_status,REVIEW); self.assertIsNone(r.catalog); self.assertNotIn('template_header_extraction',[s.stage for s in r.stages])
    def test_missing_product(self):
        matrix(self.ws); self.ws['C6']=None; r=self.run_parser(); self.assertIsNot(r.extraction_status,PASS); self.assertIsNone(r.catalog)
    def test_unrecognized_marker(self):
        matrix(self.ws); self.ws['C12']='Unexpected note'; r=self.run_parser(); self.assertEqual(r.extraction_status,REVIEW); self.assertIsNone(r.catalog)
    def test_unknown_formula_extent(self):
        matrix(self.ws); self.ws['A1']='=FILTER(A2:A9,A2:A9>0)'; r=self.run_parser(); self.assertIsNot(r.extraction_status,PASS); self.assertIsNone(r.catalog)
    def test_exception_stops_pipeline(self):
        matrix(self.ws); self.save()
        with mock.patch.object(tp,'identify_questions',side_effect=RuntimeError('sensitive fixture value')), mock.patch.object(tp,'extract_template_headers') as later:
            r=tp.parse_template(self.item); later.assert_not_called()
        self.assertEqual(r.extraction_status,FAILED); self.assertIn('UNEXPECTED_STAGE_ERROR',self.codes(r)); self.assertNotIn('sensitive fixture value',str(r.issues)); self.assertTrue(r.fingerprint_verified)
    def test_changed_input_at_final_boundary(self):
        matrix(self.ws); self.save(); original=tp.inventory_template_significance
        def mutate(protection):
            result=original(protection); self.path.write_bytes(self.path.read_bytes()+b'changed'); return result
        with mock.patch.object(tp,'inventory_template_significance',side_effect=mutate): r=tp.parse_template(self.item)
        self.assertEqual(r.extraction_status,FAILED); self.assertIsNone(r.catalog); self.assertFalse(r.fingerprint_verified); self.assertIn('INPUT_CHANGED',self.codes(r))
    def test_integrity_mismatch(self):
        matrix(self.ws); self.save(); original=tp.inventory_template_significance
        with mock.patch.object(tp,'inventory_template_significance',side_effect=lambda x:replace(original(x),formatting=())): r=tp.parse_template(self.item)
        self.assertEqual(r.extraction_status,FAILED); self.assertIsNone(r.catalog); self.assertIn('catalog_integrity',[s.stage for s in r.stages])
    def test_independent_xml_audit(self):
        matrix(self.ws); self.ws['C11']=0; self.ws['C12']='b'; r=self.run_parser(); checks,errors=audit_template(self.item,r)
        self.assertEqual(checks['cell_snapshots'],18); self.assertEqual(checks['style_associations'],18); self.assertEqual(checks['existing_numbers'],7); self.assertEqual(checks['existing_markers'],1); self.assertFalse(errors)
    def test_audit_detects_altered_snapshot(self):
        matrix(self.ws); self.ws['C11']=0; r=self.run_parser(); cat=r.catalog
        rec=next(x for x in cat.records if x.cell.location.coordinate=='C11'); changed=replace(rec,cell=replace(rec.cell,raw='1',number=rec.cell.number+1))
        newcat=replace(cat,records=tuple(changed if x==rec else x for x in cat.records)); fake=replace(r,inventory=replace(r.inventory,canonical=newcat)); _,errors=audit_template(self.item,fake); self.assertIn('CELL_STATE_OR_RAW_MISMATCH',errors)
    def test_audit_detects_style_tamper(self):
        r=self.valid(); f=r.inventory.formatting[0]; changed=replace(f,style=replace(f.style,xml='tampered')); fake=replace(r,inventory=replace(r.inventory,formatting=(changed,*r.inventory.formatting[1:]))); _,errors=audit_template(self.item,fake); self.assertIn('STYLE_DEFINITION_MISMATCH',errors)

if __name__=='__main__': unittest.main()
