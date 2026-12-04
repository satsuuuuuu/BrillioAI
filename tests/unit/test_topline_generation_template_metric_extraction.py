from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openpyxl import Workbook
from app.skills.topline_generation.contracts import Metric, ResponseKind, Unit, ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, verify_fingerprint
from app.skills.topline_generation.template_inspection import inspect_template
from app.skills.topline_generation.section_identification import identify_sections
from app.skills.topline_generation.question_identification import identify_questions
from app.skills.topline_generation.template_header_extraction import extract_template_headers
from app.skills.topline_generation.template_metric_extraction import extract_template_metrics
import test_topline_generation_template_header_extraction as fixtures

class TemplateMetricTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'metric.xlsx'; self.wb=Workbook(); self.ws=self.wb.active; self.ws.title='Report'

    def matrix(self,kind='hed',row=3,col=2):
        fixtures.TemplateHeaderTests.matrix(self,kind,row,col,panels=('1',))
        a=row+1; w=self.ws
        for c in range(col+1,col+7):
            w.cell(a+5,c,20).number_format='0'
            w.cell(a+6,c,'%')
            w.cell(a+7,c).number_format='0.0'
        return a

    def distribution(self,kind='pref',row=2,col=2,omit=False):
        w=self.ws; a=row+1
        heading,labels={
            'pref':('P1. PRODUCT PREFERENCE',['Preferred','Not Preferred']),
            'ol':('Q15. OVERALL LIKING',['Top 2 Box (NET)','Like extremely','Like very much','Like slightly','Neither like nor dislike','Dislike slightly','Dislike very much','Dislike extremely','Bottom 2 Box (NET)']),
            'pi':('Q39. PURCHASE INTENTION',['Top 2 Box (NET)','I definitely would buy it','I probably would buy it','I might or might not buy it','I probably would not buy it','I definitely would not buy it','Bottom 2 Box (NET)']),
        }[kind]
        if omit: labels.remove('I definitely would not buy it')
        w.cell(row,col,heading); w.cell(a,col,'Table 9'); w.cell(a,col+1,'PRODUCT TRIED'); w.merge_cells(start_row=a,start_column=col+1,end_row=a,end_column=col+2)
        w.cell(a+1,col+1,'PANEL 7: Group A'); w.merge_cells(start_row=a+1,start_column=col+1,end_row=a+1,end_column=col+2)
        w.cell(a+2,col+1,'Prototype (CODE001)'); w.cell(a+2,col+2,'Control (202)')
        w.cell(a+3,col+1,'(A)'); w.cell(a+3,col+2,'(b)')
        w.cell(a+5,col,'All respondents')
        for c in (col+1,col+2):
            w.cell(a+5,c,20).number_format='0'; w.cell(a+6,c,'%')
        r=a+7
        for label in labels:
            w.cell(r,col,label)
            for c in (col+1,col+2):
                w.cell(r,c,0).number_format='0'; w.cell(r+1,c,0).number_format='0.0'
            r+=2
        if kind!='pref':
            for label in ('Mean score','Standard deviation','Standard error'):
                w.cell(r,col,label)
                for c in (col+1,col+2): w.cell(r,c,1).number_format='0.00'
                r+=1
        w.cell(r,col,fixtures.FOOTER)
        return a

    def catalog(self):
        self.wb.save(self.path)
        return extract_template_headers(identify_questions(identify_sections(inspect_template(WorkbookInput(self.path,InputRole.TEMPLATE)))))
    def result(self): return extract_template_metrics(self.catalog())
    def codes(self,r): return {i.code for i in r.issues}
    def counts(self,r): return Counter(x.metric for x in r.requests)
    def test_hedonics(self):
        self.matrix(); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(self.counts(r),{Metric.BASE:6,Metric.PERCENTAGE:4,Metric.MEAN:2})
    def test_jar(self):
        self.matrix('jar'); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(self.counts(r),{Metric.BASE:6,Metric.PERCENTAGE:6})
    def test_top_box_unresolved(self):
        self.matrix(); r=self.result(); self.assertTrue(all(x.response_kind is None for x in r.requests if x.requested_role=='TOP_BOX')); self.assertIn('TOP_BOX_CATEGORY_OR_NET_REQUIRED',self.codes(r))
    def test_top_two_net(self):
        self.matrix(); r=self.result(); self.assertTrue(all(x.response_kind is ResponseKind.NET for x in r.requests if x.requested_role=='TOP_2_BOX'))
    def test_jar_printed_codes(self):
        self.matrix('jar'); r=self.result(); self.assertEqual({x.printed_code_tokens for x in r.requests if x.requested_role=='JAR_UPPER'},{('4','5')}); self.assertIn('QUESTION_SPECIFIC_JAR_SEMANTICS_REQUIRED',self.codes(r))
    def test_jar_midpoint(self):
        self.matrix('jar'); r=self.result(); self.assertTrue(all(x.response_kind is ResponseKind.CATEGORY for x in r.requests if x.requested_role=='JAR_MIDPOINT'))
    def test_mean_percent_conflict(self):
        self.matrix(); r=self.result(); self.assertIn('GENERIC_PERCENT_HEADER_ON_MEAN',self.codes(r)); self.assertTrue(all(x.requested_unit is Unit.SCALE_POINT for x in r.requests if x.metric is Metric.MEAN))
    def test_mean_percent_format(self):
        self.matrix(); self.ws['G11'].number_format='0.0%'; self.assertIn('STATISTICAL_LAYOUT_EVIDENCE_UNRESOLVED',self.codes(self.result()))
    def test_preference(self):
        self.distribution(); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(self.counts(r),{Metric.BASE:2,Metric.FREQUENCY:4,Metric.PERCENTAGE:4}); self.assertIn('SHARED_PREFERENCE_BASE_DEFINITION_REQUIRED',self.codes(r))
    def test_overall_liking(self):
        self.distribution('ol'); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(len(r.requests),44)
    def test_purchase_intention(self):
        self.distribution('pi'); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(len(r.requests),36)
    def test_missing_pi_category(self):
        self.distribution('pi',omit=True); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(len(r.requests),32); self.assertIn('CATEGORY_INVENTORY_REQUIRES_REVIEW',self.codes(r))
    def test_count_unit_unknown(self):
        self.distribution(); r=self.result(); self.assertTrue(all(x.requested_unit is Unit.UNKNOWN for x in r.requests if x.metric in (Metric.BASE,Metric.FREQUENCY)))
    def test_no_base_assignment(self):
        self.matrix(); r=self.result(); self.assertTrue(all(x.question_id is None for x in r.requests if x.metric is Metric.BASE))
    def test_conditional_context(self):
        self.matrix(); self.ws['B12']='Total who noticed'; self.ws['B13']='Q45.1 LIKING'; self.ws['B14']=fixtures.FOOTER
        for c in range(3,9): self.ws.cell(12,c).number_format='0'; self.ws.cell(13,c).number_format='0.0'
        r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertIn('CONDITIONAL_BASE_ASSOCIATION_REQUIRED',self.codes(r)); self.assertEqual(self.counts(r)[Metric.BASE],12)
    def test_shifted(self):
        self.distribution('pi',row=12,col=5); r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertEqual({x.column for x in r.requests},{6,7})
    def test_reordered(self):
        self.distribution(); self.ws['C5']='Control (202)'; self.ws['D5']='Prototype (CODE001)'; r=self.result(); self.assertEqual({x.product_code for x in r.requests if x.column==3},{'202'})
    def test_missing_percent_header(self):
        self.distribution(); self.ws['C9']=None; self.ws['D9']=None; r=self.result(); self.assertIn('PERCENT_HEADER_UNRESOLVED',self.codes(r)); self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)
    def test_partial_percent_header(self):
        self.distribution(); self.ws['C9']=None; self.assertIn('PERCENT_COLUMN_EVIDENCE_UNRESOLVED',self.codes(self.result()))
    def test_missing_base(self):
        self.distribution(); self.ws['B8']=None; self.assertIn('ALL_RESPONDENTS_BASE_UNRESOLVED',self.codes(self.result()))
    def test_format_ambiguous(self):
        self.distribution(); self.ws['C11'].number_format='General'; self.assertIn('STATISTICAL_LAYOUT_EVIDENCE_UNRESOLVED',self.codes(self.result()))
    def test_duplicate_label(self):
        self.distribution('ol'); self.ws['B14']='Like extremely'; self.assertIn('DUPLICATE_DISTRIBUTION_ROLE',self.codes(self.result()))
    def test_unknown_label(self):
        self.distribution('ol'); self.ws['B14']='Other response'; self.assertIn('UNSUPPORTED_DISTRIBUTION_LABEL',self.codes(self.result()))
    def test_missing_paired_row(self):
        self.distribution('ol'); self.ws['B11']='Unexpected response'; self.assertIn('PAIRED_PERCENT_ROW_UNRESOLVED',self.codes(self.result()))
    def test_no_marker_classification(self):
        self.distribution(); self.ws.insert_rows(12); self.ws['C12']='B'; r=self.result(); self.assertFalse(any(x.row==12 for x in r.requests)); self.assertEqual(r.status,ValidationState.PASS)
    def test_formula_not_evaluated(self):
        self.distribution(); self.ws['C11']='=1+1'; r=self.result(); self.assertEqual(r.status,ValidationState.PASS); self.assertTrue(any(x.row==11 and x.column==3 for x in r.requests))
    def test_numeric_text(self):
        self.distribution(); self.ws['C11']='0'; self.assertIn('UNEXPECTED_STATISTICAL_CELL_CONTENT',self.codes(self.result()))
    def test_changed_catalog(self):
        self.distribution(); h=self.catalog(); self.assertRaises(ValueError,extract_template_metrics,replace(h,sections=()))
    def test_reviewed_catalog(self):
        self.distribution(); h=self.catalog(); self.assertRaises(ValueError,extract_template_metrics,replace(h,status=ValidationState.REVIEW_REQUIRED))
    def test_repeatability(self):
        self.distribution(); h=self.catalog(); before=sha256(self.path.read_bytes()).hexdigest(); r=extract_template_metrics(h); self.assertEqual(r,extract_template_metrics(h)); self.assertEqual(r.semantic_status,ValidationState.REVIEW_REQUIRED); self.assertEqual(before,sha256(self.path.read_bytes()).hexdigest()); verify_fingerprint(WorkbookInput(self.path,InputRole.TEMPLATE),h.source.source.inspection.manifest)

if __name__=='__main__': unittest.main()
