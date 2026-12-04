from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openpyxl import Workbook
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, verify_fingerprint
from app.skills.topline_generation.template_inspection import inspect_template
from app.skills.topline_generation.section_identification import identify_sections
from app.skills.topline_generation.question_identification import identify_questions
from app.skills.topline_generation.template_header_extraction import (extract_template_headers,parse_panel_label,parse_product_label)

FOOTER='90% lower case or +, 95% UPPER CASE or ++'
HED=('Top Box Score','Top-2 Box Score','Mean Score')
JAR=('Much/Somewhat too strong (4-5)','Just Right (3)','Much/Somewhat too weak (1-2)')

class TemplateHeaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'template.xlsx'
        self.wb=Workbook(); self.ws=self.wb.active; self.ws.title='Report'

    def matrix(self,kind='hed',row=3,col=2,panels=('1','2')):
        w=self.ws; a=row+1
        w.cell(row,col,'SUMMARY TABLE - HEDONICS / LIKING QUESTIONS' if kind=='hed' else 'JUST RIGHT SUMMARY TABLE')
        w.cell(a,col,'Table 1')
        for i,pid in enumerate(panels):
            c=col+1+i*6
            w.cell(a,c,f'PANEL {pid}: Group {pid}'); w.merge_cells(start_row=a,start_column=c,end_row=a,end_column=c+5)
            names=('Prototype (CODE 001)','Control (CODE 202)' if i==0 else 'Other (303)')
            for j in range(6):
                if kind=='hed':
                    if j%2==0:
                        w.cell(a+1,c+j,HED[j//2]); w.merge_cells(start_row=a+1,start_column=c+j,end_row=a+1,end_column=c+j+1)
                    w.cell(a+2,c+j,names[j%2]); w.cell(a+3,c+j,'(a)' if j%2==0 else '(B)')
                else:
                    if j%3==0:
                        w.cell(a+1,c+j,names[j//3]); w.merge_cells(start_row=a+1,start_column=c+j,end_row=a+1,end_column=c+j+2)
                    w.cell(a+2,c+j,JAR[j%3]); w.cell(a+3,c+j,'(a)' if j//3==0 else '(B)')
        w.cell(a+5,col,'All respondents'); w.cell(a+7,col,'Q33.1 LIKING'); w.cell(a+8,col,FOOTER)

    def distribution(self,kind='pref',row=2,col=2):
        w=self.ws; a=row+1
        heading,labels={
            'pref':('P1. PRODUCT PREFERENCE',['Preferred','Not Preferred']),
            'ol':('Q15. OVERALL LIKING',['Like extremely','Like very much','Dislike extremely','Mean score','Standard deviation','Standard error']),
            'pi':('Q39. PURCHASE INTENTION',['I definitely would buy it','I probably would buy it','I might or might not buy it','I probably would not buy it','Mean score','Standard deviation','Standard error']),
        }[kind]
        w.cell(row,col,heading); w.cell(a,col,'Table 9'); w.cell(a,col+1,'PRODUCT TRIED'); w.merge_cells(start_row=a,start_column=col+1,end_row=a,end_column=col+2)
        w.cell(a+1,col+1,'PANEL 7: Group A'); w.merge_cells(start_row=a+1,start_column=col+1,end_row=a+1,end_column=col+2)
        w.cell(a+2,col+1,'Prototype (CODE001)'); w.cell(a+2,col+2,'Control (202)')
        w.cell(a+3,col+1,'(A)'); w.cell(a+3,col+2,'(b)')
        for n,label in enumerate(labels,a+5): w.cell(n,col,label)
        w.cell(a+5+len(labels),col,FOOTER)

    def catalog(self):
        self.wb.save(self.path)
        i=inspect_template(WorkbookInput(self.path,InputRole.TEMPLATE))
        return identify_questions(identify_sections(i))

    def result(self): return extract_template_headers(self.catalog())
    def codes(self,r): return {i.code for i in r.issues}

    def test_panel_label(self):
        self.assertEqual(parse_panel_label(' PANEL 12: Group A '),('12','Group A'))
        self.assertEqual(parse_panel_label('panel 7'),('7',None))
    def test_panel_invalid(self):
        for x in ('PANEL 0','PANEL 01','PANEL 1/2','PANEL A','PANEL 2:','PANEL 1 - 2',None):
            self.assertIsNone(parse_panel_label(x),x)
    def test_product_notation(self):
        for x in ('Prototype (CODE 001)','Prototype (CODE001)','Prototype (001)'):
            self.assertEqual(parse_product_label(x),('001','Prototype'))
        self.assertEqual(parse_product_label('Variant (Code Ab-2)'),('Ab-2','Variant'))
    def test_product_invalid(self):
        for x in ('Product 001','Product (ABC)','Product (CODEABC)','Product (Code 1) (Code 2)','Product (1) (2)','(CODE 2)','=a (2)','Product (Code )',None):
            self.assertIsNone(parse_product_label(x),x)
    def test_hedonics(self):
        self.matrix(); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(len(r.columns),12)
        self.assertEqual([e.role for e in r.columns[0].evidence],['PANEL','METRIC','PRODUCT','COMPARISON'])
    def test_jar(self):
        self.matrix('jar'); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(len(r.columns),12)
        self.assertEqual([e.role for e in r.columns[0].evidence],['PANEL','PRODUCT','METRIC','COMPARISON'])
    def test_preference(self):
        self.distribution(); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual([e.role for e in r.columns[0].evidence],['BANNER','PANEL','PRODUCT','COMPARISON'])
    def test_overall_liking(self):
        self.distribution('ol'); self.assertEqual(self.result().status,ValidationState.PASS)
    def test_purchase_intention(self):
        self.distribution('pi',col=1); self.assertEqual(self.result().status,ValidationState.PASS)
    def test_shifted(self):
        self.matrix(row=15,col=5); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(r.columns[0].column,6); self.assertEqual(r.columns[0].evidence[0].location.coordinate,'F16')
    def test_panel_reordered(self):
        self.matrix(panels=('8','3')); r=self.result(); self.assertEqual([c.panel_id for c in r.columns],['8']*6+['3']*6)
    def test_products_reordered(self):
        self.distribution(); self.ws['C5']='Control (202)'; self.ws['D5']='Prototype (CODE001)'; r=self.result(); self.assertEqual([c.product_code for c in r.columns],['202','001'])
    def test_repeated_product_independent(self):
        self.matrix(); r=self.result(); self.assertEqual(Counter(c.panel_id for c in r.columns if c.product_code=='001'),{'1':3,'2':3})
    def test_merge_evidence(self):
        self.matrix(); r=self.result(); c=r.columns[1]; self.assertEqual(c.evidence[0].span.reference,'C4:H4'); self.assertEqual(c.metric_header.location.coordinate,'C5'); self.assertEqual(c.metric_header.span.reference,'C5:D5')
    def test_jar_merge_evidence(self):
        self.matrix('jar'); c=self.result().columns[2]; self.assertEqual(c.evidence[1].span.reference,'C5:E5'); self.assertEqual(c.evidence[1].location.coordinate,'C5')
    def test_no_fill_forward(self):
        self.distribution(); self.ws.unmerge_cells('C4:D4'); r=self.result(); self.assertIn('MISSING_OR_INVALID_PANEL_HEADER',self.codes(r)); self.assertIsNone(r.columns[1].panel_id)
    def test_missing_product(self):
        self.distribution(); self.ws['D5']=None; r=self.result(); self.assertIn('MISSING_OR_INVALID_PRODUCT_HEADER',self.codes(r)); self.assertIsNone(r.columns[1].product_code)
    def test_invalid_product(self):
        self.distribution(); self.ws['D5']='Control'; r=self.result(); self.assertIn('PRODUCT_IDENTIFIER_UNRESOLVED',self.codes(r))
    def test_repeated_panel_anchor(self):
        self.matrix(panels=('1','1')); r=self.result(); self.assertIn('REPEATED_PANEL_ANCHOR',self.codes(r))
    def test_conflicting_product_labels(self):
        self.matrix(); self.ws['E6']='Unrelated (CODE 001)'; r=self.result(); self.assertIn('CONFLICTING_PRODUCT_LABEL',self.codes(r))
    def test_duplicate_distribution_product(self):
        self.distribution(); self.ws['D5']='Prototype (001)'; r=self.result(); self.assertIn('DUPLICATE_PANEL_PRODUCT_ROLE',self.codes(r))
    def test_incomplete_metric_group(self):
        self.matrix(); self.ws['G6']='Extra (CODE 999)'; r=self.result(); self.assertIn('INCOMPLETE_OR_DUPLICATE_METRIC_GROUP',self.codes(r))
    def test_merged_leaf(self):
        self.distribution(); self.ws.merge_cells('C5:D5'); r=self.result(); self.assertIn('MERGED_STATISTICAL_LEAF',self.codes(r))
    def test_parent_crossing(self):
        self.matrix(); self.ws.unmerge_cells('G5:H5'); self.ws.unmerge_cells('I5:J5'); self.ws.merge_cells('G5:I5'); self.ws['J5']='Top Box Score'; r=self.result(); self.assertIn('HEADER_SPAN_CROSSES_PARENT',self.codes(r))
    def test_missing_metric(self):
        self.matrix(); self.ws['C5']=None; r=self.result(); self.assertIn('MISSING_OR_INVALID_METRIC_HEADER',self.codes(r))
    def test_unsupported_metric(self):
        self.matrix(); self.ws['C5']='Other metric'; r=self.result(); self.assertIn('UNSUPPORTED_METRIC_HEADER',self.codes(r))
    def test_marker_case_raw(self):
        self.distribution(); r=self.result(); self.assertEqual([c.comparison_header.raw for c in r.columns],['(A)','(b)'])
    def test_optional_marker(self):
        self.distribution(); self.ws['D6']=None; r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertIsNone(r.columns[1].comparison_header)
    def test_hidden_column(self):
        self.distribution(); self.ws.column_dimensions['D'].hidden=True
        r=self.result(); self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)
        self.assertIn('HEADER_CELL_HIDDEN_OR_UNRESOLVED',self.codes(r)); self.assertTrue(r.columns[1].hidden)
    def test_hidden_panel_anchor_upstream(self):
        self.distribution(); self.ws.row_dimensions[4].hidden=True
        with self.assertRaises(ValueError): self.result()
    def test_multiple_sections(self):
        self.matrix(); self.distribution(row=18); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual([len(s.columns) for s in r.sections],[12,2])
    def test_foreign_catalog(self):
        self.distribution(); q=self.catalog()
        with self.assertRaises(ValueError): extract_template_headers(replace(q,workbook_id='foreign'))
    def test_reviewed_catalog(self):
        self.distribution(); q=self.catalog()
        with self.assertRaises(ValueError): extract_template_headers(replace(q,status=ValidationState.REVIEW_REQUIRED))
    def test_changed_question_catalog(self):
        self.distribution(); q=self.catalog()
        with self.assertRaises(ValueError): extract_template_headers(replace(q,sections=()))
    def test_repeatability_fingerprint(self):
        self.matrix(); q=self.catalog(); before=sha256(self.path.read_bytes()).hexdigest(); r=extract_template_headers(q)
        self.assertEqual(r,extract_template_headers(q)); self.assertIs(r.source,q); self.assertEqual(r.preservation_status,q.preservation_status)
        self.assertTrue(all(e.location.workbook_id==q.workbook_id for c in r.columns for e in c.evidence)); self.assertEqual(sha256(self.path.read_bytes()).hexdigest(),before)
        verify_fingerprint(WorkbookInput(self.path,InputRole.TEMPLATE),q.source.inspection.manifest)

if __name__=='__main__': unittest.main()
