from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from openpyxl import Workbook
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.destination_contracts import SectionKind
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole
from app.skills.topline_generation.template_inspection import inspect_template
from app.skills.topline_generation.section_identification import identify_sections

FOOTER='90% lower case or +, 95% UPPER CASE or ++'

class SectionIdentificationTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'synthetic.xlsx'
        self.wb=Workbook(); self.ws=self.wb.active; self.ws.title='Report'

    def matrix(self, kind='hed', row=3, col=2, sheet=None):
        w=self.ws if sheet is None else sheet
        labels=('Top Box Score','Top-2 Box Score','Mean Score') if kind=='hed' else ('Much/Somewhat too strong (4-5)','Just Right (3)','Much/Somewhat too weak (1-2)')
        w.cell(row,col,'SUMMARY TABLE - HEDONICS / LIKING QUESTIONS' if kind=='hed' else 'JUST RIGHT SUMMARY TABLE')
        w.cell(row+1,col,'Table 1'); w.cell(row+1,col+1,'PANEL 1: Group A')
        w.merge_cells(start_row=row+1,start_column=col+1,end_row=row+1,end_column=col+3)
        for i,label in enumerate(labels,1): w.cell(row+2,col+i,label)
        w.cell(row+3,col,'Q15. OVERALL LIKING'); w.cell(row+4,col,'Q33.1 LIKING'); w.cell(row+5,col,FOOTER)

    def distribution(self,kind='ol',row=2,col=2,sheet=None):
        w=self.ws if sheet is None else sheet
        heading,labels={
            'ol':('Q15. OVERALL LIKING',['Top 2 Box (NET)','Like extremely','Like very much','Neither like nor dislike','Dislike extremely','Mean score','Standard deviation','Standard error']),
            'pi':('Q39. PURCHASE INTENTION',['Top 2 Box (NET)','I definitely would buy it','I probably would buy it','I might or might not buy it','I probably would not buy it','Mean score','Standard deviation','Standard error']),
            'pref':('P1. PRODUCT PREFERENCE',['Preferred','Not Preferred']),
        }[kind]
        w.cell(row,col,heading); w.cell(row+1,col,'Table 9'); w.cell(row+1,col+1,'PRODUCT TRIED'); w.cell(row+2,col+1,'PANEL 1')
        for i,label in enumerate(labels,row+3): w.cell(i,col,label)
        w.cell(row+3+len(labels),col,FOOTER)

    def inspect(self):
        self.wb.save(self.path); return inspect_template(WorkbookInput(self.path,InputRole.TEMPLATE))

    def result(self): return identify_sections(self.inspect())
    def codes(self,result): return {x.code for x in result.issues}

    def test_hedonics(self):
        self.matrix(); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(r.sections[0].kind,SectionKind.HEDONICS)
    def test_jar(self):
        self.matrix('jar'); self.assertEqual(self.result().sections[0].kind,SectionKind.JUST_RIGHT)
    def test_preference(self):
        self.distribution('pref'); self.assertEqual(self.result().sections[0].kind,SectionKind.PREFERENCE)
    def test_overall_liking(self):
        self.distribution(); self.assertEqual(self.result().sections[0].kind,SectionKind.OVERALL_LIKING)
    def test_purchase_intention(self):
        self.distribution('pi',col=1); self.assertEqual(self.result().sections[0].kind,SectionKind.PURCHASE_INTENTION)
    def test_shifted_coordinates(self):
        self.matrix(row=13,col=5); s=self.result().sections[0]; self.assertEqual(s.bounds.reference,'E13:H18'); self.assertEqual(s.table_location.coordinate,'E14')
    def test_name_alias(self):
        self.ws.title='Hedonic Scores'; self.matrix(); r=self.result(); self.assertEqual(r.worksheets[0].name_hint,SectionKind.HEDONICS); self.assertEqual(r.status,ValidationState.PASS)
    def test_name_only_not_sufficient(self):
        self.ws.title='Hedonics'; self.ws['A1']='Other content'; r=self.result(); self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED); self.assertFalse(r.sections)
    def test_wrong_name(self):
        self.ws.title='Preference'; self.matrix(); self.assertIn('WORKSHEET_NAME_CONTENT_CONFLICT',self.codes(self.result()))
    def test_wrong_heading(self):
        self.matrix(); self.ws['B3']='JUST RIGHT SUMMARY TABLE'; r=self.result(); self.assertEqual(r.sections[0].kind,SectionKind.UNKNOWN); self.assertIn('HEADING_SIGNATURE_CONFLICT',self.codes(r))
    def test_missing_heading(self):
        self.matrix(); self.ws['B3']=None; r=self.result(); self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED); self.assertIn('SECTION_HEADING_UNRESOLVED',self.codes(r))
    def test_missing_metric(self):
        self.matrix(); self.ws['E5']=None; r=self.result(); self.assertEqual(r.sections[0].kind,SectionKind.UNKNOWN)
    def test_conflicting_signatures(self):
        self.matrix(); self.ws['F5']='Too strong'; self.ws['G5']='Just right'; self.ws['H5']='Too weak'; r=self.result(); self.assertIn('CONFLICTING_SECTION_SIGNATURES',self.codes(r))
    def test_missing_panel(self):
        self.matrix(); self.ws['C4']=None; self.assertIn('PANEL_HEADER_MISSING',self.codes(self.result()))
    def test_missing_product_tried(self):
        self.distribution('pref'); self.ws['C3']=None; self.assertEqual(self.result().sections[0].kind,SectionKind.UNKNOWN)
    def test_question_not_section(self):
        self.matrix(); self.assertEqual(len(self.result().sections),1)
    def test_multiple_sections(self):
        self.matrix(); self.distribution('pref',row=15); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual([s.kind for s in r.sections],[SectionKind.HEDONICS,SectionKind.PREFERENCE]); self.assertNotEqual(r.sections[0].section_id,r.sections[1].section_id)
    def test_duplicate_anchor(self):
        self.matrix(); self.ws['F4']='Table 2'; r=self.result(); self.assertIn('AMBIGUOUS_TABLE_ANCHOR',self.codes(r)); self.assertEqual(r.sections[0].kind,SectionKind.UNKNOWN)
    def test_missing_footer(self):
        self.matrix(); self.ws['B8']=None; self.assertIn('SECTION_END_UNVERIFIED',self.codes(self.result()))
    def test_trailing_content(self):
        self.matrix(); self.ws['B12']='unassigned content'; r=self.result(); self.assertEqual(r.sections[0].bounds.max_row,8); self.assertIn(12,r.worksheets[0].unassigned_occupied_rows); self.assertIn('UNASSIGNED_SECTION_CONTENT',self.codes(r))
    def test_preamble_preserved(self):
        self.ws['A1']='Project identity'; self.matrix(); r=self.result(); self.assertEqual(r.worksheets[0].unassigned_occupied_rows,(1,)); self.assertEqual(r.status,ValidationState.PASS)
    def test_hidden_sheet(self):
        self.matrix(); hidden=self.wb.create_sheet('Hidden'); hidden.sheet_state='hidden'; self.matrix(sheet=hidden); r=self.result(); self.assertIn('NONVISIBLE_WORKSHEET',self.codes(r)); self.assertEqual(r.worksheets[1].visibility,'hidden')
    def test_hidden_header(self):
        self.matrix(); self.ws.row_dimensions[5].hidden=True; self.assertIn('HIDDEN_OR_UNRESOLVED_SECTION_EVIDENCE',self.codes(self.result()))
    def test_merge_crosses_boundary(self):
        self.matrix(); self.ws.merge_cells('F7:F9'); self.assertIn('MERGE_CROSSES_SECTION',self.codes(self.result()))
    def test_hidden_question_row(self):
        self.matrix(); self.ws.row_dimensions[6].hidden=True; self.assertIn('HIDDEN_OR_UNRESOLVED_SECTION_EVIDENCE',self.codes(self.result()))
    def test_complexity_limit(self):
        self.matrix(); self.distribution('pref',row=15)
        with patch('app.skills.topline_generation.section_identification.MAX_SECTIONS_PER_SHEET',1):
            r=self.result(); self.assertIn('SECTION_COMPLEXITY_LIMIT',self.codes(r)); self.assertFalse(r.sections)
    def test_empty_sheet(self):
        r=self.result(); self.assertFalse(r.sections); self.assertIn('NO_SUPPORTED_TABLE_ANCHOR',self.codes(r))
    def test_unaccepted_inspection(self):
        self.matrix(); i=self.inspect()
        with self.assertRaises(ValueError): identify_sections(replace(i,status=ValidationState.REVIEW_REQUIRED))
        with self.assertRaises(ValueError): identify_sections(replace(i,fingerprint_verified=False))
    def test_foreign_sheet(self):
        self.matrix(); i=self.inspect()
        with self.assertRaises(ValueError): identify_sections(replace(i,sheets=(replace(i.sheets[0],workbook_id='foreign'),)))
    def test_evidence_and_read_only(self):
        self.matrix(); i=self.inspect(); before=sha256(self.path.read_bytes()).hexdigest(); r=identify_sections(i); s=r.sections[0]
        self.assertEqual(r.workbook_id,i.manifest.file_id); self.assertIs(r.inspection,i); self.assertTrue(all(e.location.workbook_id==r.workbook_id for e in s.evidence)); self.assertEqual(sha256(self.path.read_bytes()).hexdigest(),before); self.assertEqual(r,identify_sections(i)); self.assertEqual(r.preservation_status,i.preservation_status)

if __name__=='__main__': unittest.main()
