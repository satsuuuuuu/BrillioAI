from dataclasses import replace
from hashlib import sha256
import unittest

import test_topline_generation_section_identification as fixture
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.destination_contracts import SectionKind
from app.skills.topline_generation.question_identification import identify_questions, parse_question_label


class QuestionIdentificationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SectionIdentificationTests(methodName='test_hedonics')
        self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.ws = self.f.ws

    def result(self):
        return identify_questions(self.f.result())

    def codes(self, result):
        return {i.code for i in result.issues}

    def test_matrix_occurrences(self):
        self.f.matrix(); r=self.result()
        self.assertEqual(r.status,ValidationState.PASS)
        self.assertEqual([(q.question_id,q.location.coordinate) for q in r.questions],[('Q15','B6'),('Q33.1','B7')])

    def test_jar(self):
        self.f.matrix('jar'); self.assertEqual(self.result().sections[0].section_kind,SectionKind.JUST_RIGHT)

    def test_preference(self):
        self.f.distribution('pref'); self.assertEqual(self.result().questions[0].question_id,'P1')

    def test_overall_liking(self):
        self.f.distribution(); q=self.result().questions[0]; self.assertEqual((q.question_id,q.location.coordinate),('Q15','B2'))

    def test_purchase_intention(self):
        self.f.distribution('pi',col=1); q=self.result().questions[0]; self.assertEqual((q.question_id,q.location.coordinate),('Q39','A2'))

    def test_standalone_not_hardcoded(self):
        self.f.distribution('pi'); self.ws['B2']='Q105. PURCHASE INTENTION'; self.assertEqual(self.result().questions[0].question_id,'Q105')

    def test_shifted_coordinates(self):
        self.f.matrix(row=14,col=5); self.assertEqual([q.location.coordinate for q in self.result().questions],['E17','E18'])

    def test_decimal_subcodes(self):
        self.f.matrix(); self.ws['B6']='Q33.2 AFTERTASTE'; r=self.result(); self.assertEqual([q.question_id for q in r.questions],['Q33.2','Q33.1'])

    def test_full_code_and_raw(self):
        self.f.matrix(); self.ws['B6']='  q014.02   Liking  on aroma  '; q=self.result().questions[0]
        self.assertEqual(q.question_id,'Q014.02'); self.assertEqual(q.raw_label,'  q014.02   Liking  on aroma  '); self.assertEqual(q.question_label,'Liking  on aroma')

    def test_repeated_question_across_sections(self):
        self.f.matrix(); self.f.distribution(row=15); r=self.result(); qs=[q for q in r.questions if q.question_id=='Q15']
        self.assertEqual(r.status,ValidationState.PASS); self.assertEqual(len(qs),2); self.assertNotEqual(qs[0].occurrence_id,qs[1].occurrence_id); self.assertNotEqual(qs[0].section_id,qs[1].section_id)

    def test_same_code_different_worksheets(self):
        self.f.matrix(); other=self.f.wb.create_sheet('Another'); self.f.matrix(sheet=other); r=self.result(); self.assertEqual(len(r.questions),4); self.assertEqual(r.status,ValidationState.PASS)

    def test_duplicate_within_section(self):
        self.f.matrix(); self.ws['B7']='Q15. OVERALL LIKING'; r=self.result(); self.assertIn('DUPLICATE_QUESTION_IN_SECTION',self.codes(r)); self.assertTrue(all(q.status is ValidationState.REVIEW_REQUIRED for q in r.questions))

    def test_conflicting_label_same_code(self):
        self.f.matrix(); self.ws['B7']='Q15. OTHER LABEL'; r=self.result(); self.assertIn('DUPLICATE_QUESTION_IN_SECTION',self.codes(r)); self.assertEqual(len(r.questions),2)

    def test_missing_identifier(self):
        self.f.matrix(); self.ws['B7']='Liking on aroma'; r=self.result(); self.assertIn('QUESTION_IDENTIFIER_UNRESOLVED',self.codes(r)); self.assertIsNone(r.questions[1].question_id)

    def test_malformed_subcode(self):
        self.f.matrix(); self.ws['B7']='Q33. 1 LIKING'; r=self.result(); self.assertIn('QUESTION_IDENTIFIER_UNRESOLVED',self.codes(r)); self.assertIsNone(r.questions[1].question_id)

    def test_compound_not_truncated(self):
        for text in ('Q1-Q2 Liking','Q1 / Q2 Liking','Q1 and Q2 Liking','Q1 & Q2 Liking','Q1 Q2 Liking'):
            with self.subTest(text=text): self.assertIsNone(parse_question_label(text))

    def test_code_grammar(self):
        for text,expected in [('Q1.2.3 Label',('Q1.2.3','Label')),('p007. Label',('P007','Label')),('Q2 Label',('Q2','Label')),('Q2. Label',('Q2','Label'))]:
            self.assertEqual(parse_question_label(text),expected)
        for text in ('Q 1 Label','Q1: Label','Q1A Label','Q1..2 Label','Q1. 2 Label','Q1','Q1.','S1 Label','F2 Label','Q1 - Label','Q１ Label',None,1):
            with self.subTest(text=text): self.assertIsNone(parse_question_label(text))

    def test_wrong_prefix(self):
        self.f.matrix(); self.ws['B7']='P1. PREFERENCE'; r=self.result(); self.assertIn('QUESTION_PREFIX_SECTION_CONFLICT',self.codes(r)); self.assertEqual(r.questions[1].status,ValidationState.REVIEW_REQUIRED)

    def test_wrong_standalone_prefix(self):
        self.f.distribution('pref'); self.ws['B2']='Q1. PRODUCT PREFERENCE'; r=self.result(); self.assertIn('QUESTION_PREFIX_SECTION_CONFLICT',self.codes(r))

    def test_missing_standalone_code(self):
        self.f.distribution(); self.ws['B2']='OVERALL LIKING'; r=self.result(); self.assertIn('QUESTION_IDENTIFIER_UNRESOLVED',self.codes(r)); self.assertIsNone(r.questions[0].question_id)

    def test_nontext_label(self):
        self.f.matrix(); self.ws['B7']='=1+2'; r=self.result(); self.assertIn('QUESTION_IDENTIFIER_UNRESOLVED',self.codes(r)); self.assertIsNone(r.questions[1].question_id)

    def test_question_wrong_column(self):
        self.f.matrix(); self.ws['C7']='Q2. OTHER'; r=self.result(); self.assertIn('QUESTION_OUTSIDE_LABEL_COLUMN',self.codes(r)); self.assertEqual(len(r.questions),2)

    def test_unexpected_distribution_question(self):
        self.f.distribution(); self.ws['C8']='Q2. OTHER'; r=self.result(); self.assertIn('UNEXPECTED_ADDITIONAL_QUESTION',self.codes(r)); self.assertEqual(len(r.questions),1)

    def test_context_not_question(self):
        self.f.matrix(); self.ws['B8']='Total who noticed a feature'; self.ws['B9']=fixture.FOOTER
        self.ws['B5']='All respondents'; r=self.result(); self.assertEqual(len(r.questions),2); self.assertEqual([x.raw for x in r.sections[0].context_labels],['All respondents','Total who noticed a feature'])

    def test_hidden_context(self):
        self.f.matrix(); self.ws["B5"]="All respondents"; self.ws["B9"]=fixture.FOOTER; self.ws["B8"]="Total who noticed a feature"; self.ws.row_dimensions[8].hidden=True
        r=self.result(); self.assertIn("CONTEXT_EVIDENCE_HIDDEN_OR_UNRESOLVED",self.codes(r))

    def test_preamble_not_question(self):
        self.f.matrix(); self.ws['B1']='Q999. Project note'; r=self.result(); self.assertEqual(len(r.questions),2)

    def test_reviewed_upstream_rejected(self):
        self.f.matrix(); self.ws.row_dimensions[6].hidden=True; c=self.f.result(); self.assertEqual(c.status,ValidationState.REVIEW_REQUIRED)
        with self.assertRaises(ValueError): identify_questions(c)

    def test_foreign_catalog_rejected(self):
        self.f.matrix(); c=self.f.result()
        with self.assertRaises(ValueError): identify_questions(replace(c,workbook_id='foreign'))

    def test_changed_section_rejected(self):
        self.f.matrix(); c=self.f.result(); sheet=c.worksheets[0]; s=sheet.sections[0]
        with self.assertRaises(ValueError): identify_questions(replace(c,worksheets=(replace(sheet,sections=(replace(s,section_id='modified'),)),)))

    def test_repeatability_and_evidence(self):
        self.f.matrix(); c=self.f.result(); before=sha256(self.f.path.read_bytes()).hexdigest(); r=identify_questions(c)
        self.assertEqual(r,identify_questions(c)); self.assertIs(r.source,c); self.assertEqual(r.preservation_status,c.preservation_status)
        self.assertTrue(all(q.location.workbook_id==c.workbook_id for q in r.questions)); self.assertEqual(sha256(self.f.path.read_bytes()).hexdigest(),before)

    def test_no_fabricated_default(self):
        self.f.matrix(); self.ws['B7']='Question without a code'; r=self.result(); self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED); self.assertIsNone(r.questions[1].question_id)

if __name__=='__main__': unittest.main()
