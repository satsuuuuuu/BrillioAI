"""Synthetic scale claims and candidate discovery; no reporting approvals."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import Workbook
from app.skills.topline_generation.contracts import Metric, SourceStatisticalRecord, ValidationState
from app.skills.topline_generation.hedonics_mapping import ScalePoint, HedonicScaleClaim, assess_hedonics, _group
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, InputValidationError
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from test_topline_generation_panel_parser import fixture
from test_topline_generation_template_parser import matrix

PASS, REVIEW = ValidationState.PASS, ValidationState.REVIEW_REQUIRED

class HedonicsTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup)
        cls.items=(fixture(Path(tmp.name)/'p.xlsx',panel=7),)
        cls.batch=parse_panels(cls.items)
        if cls.batch.extraction_status is not PASS: raise AssertionError(cls.batch.issues)

    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.item=WorkbookInput(Path(tmp.name)/'t.xlsx',InputRole.TEMPLATE)
        self.wb=Workbook(); self.addCleanup(self.wb.close)
        matrix(self.wb.active); self.wb.active['B1']='Synthetic integration'
        self.wb.save(self.item.path); self.template=parse_template(self.item)
        self.assertEqual(self.template.extraction_status,PASS)

    def claim(self):
        t,p=self.template.manifest,self.batch.panels[0].manifest
        if t is None or p is None: raise AssertionError('Missing manifest')
        return HedonicScaleClaim(t.sha256,p.sha256,'Q33.1',
            (ScalePoint('Selected',Decimal(5)),ScalePoint('Not selected',Decimal(1))),
            'Top 2 Box (NET)',('synthetic unapproved scale',))

    def statistic(self,entry):
        record=entry.record
        if not isinstance(record,SourceStatisticalRecord): raise AssertionError("Expected statistical source")
        return record

    def assess(self,claims=()):
        return assess_hedonics(self.item,self.template,self.items,self.batch,claims)

    def test_coverage_and_review(self):
        r=self.assess(); self.assertEqual(len(r.assessments),6); self.assertEqual(len(r.population.assessments),18)
        self.assertTrue(all(a.status is REVIEW and not a.write_authorized for a in r.assessments));self.assertFalse(r.write_authorized)

    def test_no_inferred_top_box(self):
        for a in self.assess().assessments:
            if a.role=='TOP_BOX':
                self.assertEqual(len(a.groups[0].candidates),2)
                self.assertIn('MULTIPLE_HEDONIC_CANDIDATES',a.diagnostics)

    def test_no_synthesized_net(self):
        for a in self.assess((self.claim(),)).assessments:
            if a.role=='TOP_2_BOX':
                self.assertFalse(a.groups[0].candidates)
                self.assertIn('NO_EXPORTED_HEDONIC_CANDIDATE',a.diagnostics)

    def test_exact_top_box_claim(self):
        for a in self.assess((self.claim(),)).assessments:
            if a.role=='TOP_BOX':
                g=a.groups[0]; self.assertTrue(g.scale_inventory_consistent)
                self.assertEqual(len(g.candidates),1)
                self.assertEqual(self.statistic(g.candidates[0]).response_label,'Selected')
                self.assertIn('SCALE_CLAIM_APPROVAL_REQUIRED',a.diagnostics)

    def test_zero_preserved(self):
        a=next(a for a in self.assess((self.claim(),)).assessments if a.role=='TOP_BOX' and a.population.identity.column.header.product_code=='001')
        self.assertEqual(self.statistic(a.groups[0].candidates[0]).value.normalized,Decimal(0))

    def test_mean_export(self):
        a=next(a for a in self.assess((self.claim(),)).assessments if a.role=='MEAN' and a.population.identity.column.header.product_code=='001')
        e=a.groups[0].candidates[0]; self.assertEqual(e.metric,Metric.MEAN); self.assertEqual(self.statistic(e).value.normalized,Decimal('2.5'))

    def test_mean_outside_claim(self):
        c=replace(self.claim(),points=(ScalePoint('Selected',Decimal(2)),ScalePoint('Not selected',Decimal(1))))
        self.assertTrue(all('MEAN_OUTSIDE_CLAIMED_SCALE' in a.diagnostics for a in self.assess((c,)).assessments if a.role=='MEAN'))

    def test_missing_category(self):
        c=replace(self.claim(),points=(ScalePoint('Selected',Decimal(5)),ScalePoint('Other',Decimal(1))))
        self.assertTrue(all('SCALE_CATEGORY_INVENTORY_CONFLICT' in a.diagnostics for a in self.assess((c,)).assessments))

    def test_case_whitespace_normalization(self):
        c=replace(self.claim(),points=(ScalePoint(' SELECTED ',Decimal(5)),ScalePoint('NOT   SELECTED',Decimal(1))))
        self.assertTrue(all(g.scale_inventory_consistent for a in self.assess((c,)).assessments for g in a.groups))

    def test_inverted_score_direction(self):
        c=replace(self.claim(),points=(ScalePoint('Selected',Decimal(1)),ScalePoint('Not selected',Decimal(5))))
        self.assertTrue(all(g.scale_inventory_consistent for a in self.assess((c,)).assessments for g in a.groups))

    def test_duplicate_claim(self):
        c=self.claim()
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE'): self.assess((c,c))

    def test_foreign_panel(self):
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE'): self.assess((replace(self.claim(),panel_sha256='f'*64),))

    def test_stale_template(self):
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE'): self.assess((replace(self.claim(),template_sha256='f'*64),))

    def test_wrong_question_no_truncation(self):
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE'): self.assess((replace(self.claim(),question_id='Q33'),))

    def test_duplicate_category_label(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE_SCALE_LABEL'): replace(self.claim(),points=(ScalePoint('Selected',Decimal(5)),ScalePoint('selected',Decimal(1))))

    def test_nonfinite_score(self):
        with self.assertRaises(ValueError): ScalePoint('Selected',Decimal('NaN'))

    def test_nonmonotonic_scores(self):
        with self.assertRaisesRegex(ValueError,'SCALE_SCORE_ORDER_CONFLICT'): replace(self.claim(),points=(ScalePoint('A',Decimal(1)),ScalePoint('B',Decimal(3)),ScalePoint('C',Decimal(2))))

    def test_missing_evidence(self):
        with self.assertRaisesRegex(ValueError,'SCALE_EVIDENCE_REQUIRED'): replace(self.claim(),evidence_ids=())

    def test_category_cannot_be_net(self):
        with self.assertRaisesRegex(ValueError,'NET_CATEGORY_LABEL_CONFLICT'): replace(self.claim(),top_two_export_label='selected')

    def test_source_membership_and_scope(self):
        r=self.assess((self.claim(),)); idx=r.population.identity.source_index
        for a in r.assessments:
            for g in a.groups:
                for e in g.candidates:
                    ref=e.reference
                    if ref is None: raise AssertionError("Missing physical source reference")
                    self.assertEqual(idx.resolve(ref),e)
                    self.assertEqual(e.scope,g.base.base.scope)
                    self.assertEqual(e.scope.question_id,'Q33.1')
                    self.assertEqual(self.statistic(e).base,g.base.base)

    def test_foreign_base_rejected(self):
        a=next(a for a in self.assess().assessments if a.role=='TOP_BOX')
        g=a.groups[0]
        other=next(b for b in self.assess().population.bases if b.base.scope.question_id=='Q15')
        with self.assertRaisesRegex(ValueError,'STATISTIC_BASE_SCOPE_MISMATCH'): _group(other,g.categories,'TOP_BOX',None)

    def test_repeatability(self):
        c=self.claim(); self.assertEqual(self.assess((c,)).assessments,self.assess((c,)).assessments)

    def test_modified_template_rejected(self):
        self.item.path.write_bytes(self.item.path.read_bytes()+b'changed')
        with self.assertRaises(InputValidationError): self.assess()
