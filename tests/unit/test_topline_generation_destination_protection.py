from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED
from openpyxl import Workbook
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput,InputRole
from app.skills.topline_generation.template_inspection import inspect_template,M
from app.skills.topline_generation.section_identification import identify_sections
from app.skills.topline_generation.question_identification import identify_questions
from app.skills.topline_generation.template_header_extraction import extract_template_headers
from app.skills.topline_generation.template_metric_extraction import extract_template_metrics
from app.skills.topline_generation.destination_identification import identify_destinations
from app.skills.topline_generation.destination_protection import (assess_destination_protection,ProcessingMode as Mode,ProtectionPolicy as Policy)
import test_topline_generation_destination_identification as fixtures

class DestinationProtectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'protection.xlsx'; self.wb=Workbook(); self.ws=self.wb.active; self.ws.title='Report'
    def matrix(self,*a,**k): return fixtures.DestinationIdentificationTests.matrix(self,*a,**k)
    def distribution(self,*a,**k): return fixtures.DestinationIdentificationTests.distribution(self,*a,**k)
    def catalog(self): return fixtures.DestinationIdentificationTests.catalog(self)
    def result(self): return assess_destination_protection(identify_destinations(self.catalog()))
    def from_file(self):
        i=inspect_template(WorkbookInput(self.path,InputRole.TEMPLATE))
        return assess_destination_protection(identify_destinations(extract_template_metrics(extract_template_headers(identify_questions(identify_sections(i))))))
    def patch_formulas(self, changes):
        self.wb.save(self.path)
        with ZipFile(self.path) as z: data={n:z.read(n) for n in z.namelist()}
        part='xl/worksheets/sheet1.xml'; root=ET.fromstring(data[part]); cells={c.get('r'):c for c in root.iter(M+'c')}
        for coord,attrs,expr in changes:
            c=cells[coord]; f=c.find(M+'f')
            if f is None: f=ET.SubElement(c,M+'f')
            f.attrib.clear(); f.attrib.update(attrs); f.text=expr
        data[part]=ET.tostring(root,encoding='utf-8')
        with ZipFile(self.path,'w',ZIP_DEFLATED) as z:
            for n,b in data.items(): z.writestr(n,b)
        return self.from_file()
    def at(self,r,coord): return next(a for a in r.assessments if a.physical.snapshot.location.coordinate==coord)
    def codes(self,r): return {i.code for i in r.issues}
    def test_modes(self):
        self.matrix(); r=self.result(); self.assertEqual(Counter(a.fill_policy for a in r.assessments),{Policy.PRESERVE:6,Policy.CONDITIONAL_FILL:6}); self.assertTrue(all(a.policy()==Policy.INSPECT_ONLY and not a.write_authorized for a in r.assessments))
    def test_refresh(self):
        self.matrix(); r=self.result(); self.assertEqual(Counter(a.refresh_policy for a in r.assessments),{Policy.REPLACEMENT_APPROVAL_REQUIRED:6,Policy.CONDITIONAL_FILL:6})
    def test_zero(self):
        self.matrix(); self.ws['C11']=0; a=self.at(self.result(),'C11'); self.assertEqual(a.fill_policy,Policy.PRESERVE); self.assertEqual(a.refresh_policy,Policy.REPLACEMENT_APPROVAL_REQUIRED)
    def test_no_mode_string(self):
        self.matrix(); self.assertRaises(ValueError,self.result().assessments[0].policy,'REFRESH_VALUES')
    def test_no_semantic_promotion(self):
        self.matrix(); r=self.result(); self.assertEqual(r.semantic_status,ValidationState.REVIEW_REQUIRED); self.assertTrue(all(not a.write_authorized for a in r.assessments)); self.assertEqual(r.coverage_status,r.source.coverage_status)
    def test_scalar_formula(self):
        self.matrix(); self.ws['C11']='=1+2'; r=self.result(); self.assertEqual(len(r.formulas),1); self.assertEqual(self.at(r,'C11').fill_policy,Policy.BLOCKED); self.assertEqual(self.at(r,'D11').fill_policy,Policy.CONDITIONAL_FILL)
    def test_formula_elsewhere(self):
        self.matrix(); self.ws['A1']='=1+2'; r=self.result(); self.assertEqual(len(r.formulas),1); self.assertEqual(r.status,ValidationState.PASS)
    def test_unknown_extent(self):
        self.matrix(); self.ws['A1']='=FILTER(A2:A9,A2:A9>0)'; r=self.result(); self.assertIn('ORDINARY_FORMULA_EXTENT_REVIEW',self.codes(r)); self.assertTrue(all(a.fill_policy==Policy.BLOCKED for a in r.assessments))
    def test_array_range(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'array','ref':'C11:D11'},'1+2')]); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(self.at(r,'D11').fill_policy,Policy.BLOCKED); self.assertIn('FORMULA_CONTROLLED_RANGE',self.at(r,'D11').reasons); self.assertEqual(self.at(r,'E11').fill_policy,Policy.CONDITIONAL_FILL)
    def test_data_table_range(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'dataTable','ref':'C11:D11'},None)]); self.assertEqual(self.at(r,'D11').fill_policy,Policy.BLOCKED); self.assertEqual(r.formulas[0].kind,'dataTable')
    def test_shared_range(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'shared','ref':'C11:E11','si':'1'},'1+2'),('D11',{'t':'shared','si':'1'},None)]); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(self.at(r,'E11').fill_policy,Policy.BLOCKED); self.assertEqual(self.at(r,'F11').fill_policy,Policy.CONDITIONAL_FILL)
    def test_shared_missing_master(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'shared','si':'1'},None)]); self.assertIn('SHARED_FORMULA_MASTER_UNRESOLVED',self.codes(r)); self.assertEqual(self.at(r,'F11').fill_policy,Policy.BLOCKED)
    def test_shared_outside_range(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'shared','ref':'C11:D11','si':'1'},'1'),('E11',{'t':'shared','si':'1'},None)]); self.assertIn('SHARED_FORMULA_MEMBER_CONFLICT',self.codes(r))
    def test_shared_duplicate_master(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'shared','ref':'C11:D11','si':'1'},'1'),('E11',{'t':'shared','ref':'E11:F11','si':'1'},'1')]); self.assertIn('SHARED_FORMULA_MASTER_UNRESOLVED',self.codes(r))
    def test_bad_shared_id(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'shared','si':'x'},None)]); self.assertIn('INVALID_SHARED_FORMULA_ID',self.codes(r))
    def test_invalid_range(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'array','ref':'D11:C11'},'1')]); self.assertIn('INVALID_FORMULA_RANGE',self.codes(r)); self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)
    def test_missing_array_range(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'array'},'1')]); self.assertIn('FORMULA_RANGE_ANCHOR_UNRESOLVED',self.codes(r))
    def test_anchor_not_top_left(self):
        self.matrix(); r=self.patch_formulas([('D11',{'t':'array','ref':'C11:E11'},'1')]); self.assertIn('FORMULA_RANGE_ANCHOR_UNRESOLVED',self.codes(r))
    def test_overlap(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'array','ref':'C11:E11'},'1'),('D11',{'t':'array','ref':'D11:F11'},'1')]); self.assertIn('OVERLAPPING_FORMULA_RANGES',self.codes(r))
    def test_unknown_formula_type(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'future'},'1')]); self.assertIn('UNSUPPORTED_FORMULA_TYPE',self.codes(r))
    def test_protected_sheet(self):
        self.matrix(); self.ws.protection.sheet=True; r=self.result(); self.assertTrue(all(a.fill_policy==Policy.BLOCKED for a in r.assessments))
    def test_changed_catalog(self):
        self.matrix(); r=self.result(); self.assertRaises(ValueError,assess_destination_protection,replace(r.source,workbook_id='foreign'))
    def test_repeatability_fingerprint(self):
        self.matrix(); r=self.result(); before=sha256(self.path.read_bytes()).hexdigest(); self.assertEqual(r,assess_destination_protection(r.source)); self.assertEqual(before,sha256(self.path.read_bytes()).hexdigest())
    def test_cross_sheet_independence(self):
        self.matrix(); self.ws['A1']='=FILTER(A2:A9,A2:A9>0)'; self.ws=self.wb.create_sheet('Second'); self.matrix(); r=self.result(); self.assertTrue(all(a.fill_policy==Policy.BLOCKED for a in r.assessments if a.physical.snapshot.location.worksheet=='Report')); self.assertTrue(any(a.fill_policy==Policy.CONDITIONAL_FILL for a in r.assessments if a.physical.snapshot.location.worksheet=='Second'))
    def test_range_member_existing_number(self):
        self.matrix(); self.ws['D11']=0; r=self.patch_formulas([('C11',{'t':'array','ref':'C11:D11'},'1')]); a=self.at(r,'D11'); self.assertEqual(a.refresh_policy,Policy.BLOCKED); self.assertEqual(a.physical.snapshot.number,0)
    def test_empty_array(self):
        self.matrix(); r=self.patch_formulas([('C11',{'t':'array','ref':'C11:D11'},None)]); self.assertIn('EMPTY_ARRAY_FORMULA',self.codes(r))

if __name__=='__main__': unittest.main()
