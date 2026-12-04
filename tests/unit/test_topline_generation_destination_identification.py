from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openpyxl import Workbook
from app.skills.topline_generation.contracts import Metric, ResponseKind, Unit, ValidationState
from app.skills.topline_generation.destination_contracts import CellState, Eligibility, ValueKind
from app.skills.topline_generation.destination_identification import identify_destinations
from app.skills.topline_generation.template_metric_extraction import extract_template_metrics
import test_topline_generation_template_metric_extraction as fixtures

class DestinationIdentificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'destination.xlsx'; self.wb=Workbook(); self.ws=self.wb.active; self.ws.title='Report'
    def matrix(self,*args,**kwargs): return fixtures.TemplateMetricTests.matrix(self,*args,**kwargs)
    def distribution(self,*args,**kwargs): return fixtures.TemplateMetricTests.distribution(self,*args,**kwargs)
    def catalog(self): return extract_template_metrics(fixtures.TemplateMetricTests.catalog(self))
    def result(self): return identify_destinations(self.catalog())
    def test_hedonics(self):
        self.matrix(); r=self.result(); self.assertEqual(len(r.records),12); self.assertEqual(r.status,ValidationState.PASS)
    def test_jar(self):
        self.matrix('jar'); r=self.result(); self.assertEqual(len(r.records),12); self.assertEqual(Counter(x.metric for x in r.records),{Metric.BASE:6,Metric.PERCENTAGE:6})
    def test_preference(self):
        self.distribution(); r=self.result(); self.assertEqual(len(r.records),10); self.assertTrue(all(x.scope.subject_kind is None for x in r.records)); self.assertEqual({d.header.product_code for d in r.destinations},{'001','202'})
    def test_overall(self):
        self.distribution('ol'); self.assertEqual(len(self.result().records),44)
    def test_purchase(self):
        self.distribution('pi'); self.assertEqual(len(self.result().records),36)
    def test_missing_category_not_created(self):
        self.distribution('pi',omit=True); r=self.result(); self.assertEqual(len(r.records),32); self.assertIn('CATEGORY_INVENTORY_REQUIRES_REVIEW',{i.code for i in r.canonical.issues})
    def test_no_authorization(self):
        self.matrix(); r=self.result(); self.assertEqual({x.eligibility for x in r.records},{Eligibility.UNRESOLVED}); self.assertEqual(r.canonical.status,ValidationState.REVIEW_REQUIRED)
    def test_storage_unknown(self):
        self.matrix(); self.assertTrue(all(x.unit is Unit.UNKNOWN for x in self.result().records))
    def test_unresolved_scope(self):
        self.matrix(); self.assertTrue(all(not x.scope.complete and x.scope.project_id is None and x.scope.base_definition_id is None for x in self.result().records))
    def test_top_box_unresolved(self):
        self.matrix(); r=self.result(); self.assertTrue(all(d.record.response_id is None for d in r.destinations if d.request.requested_role=='TOP_BOX'))
    def test_local_response_identity(self):
        self.matrix(); r=self.result(); d=next(d for d in r.destinations if d.request.requested_role=='TOP_2_BOX'); self.assertEqual(d.record.response_kind,ResponseKind.NET); self.assertTrue(d.record.response_id.startswith('template-label:'))
    def test_base_not_assigned_to_question(self):
        self.matrix(); self.assertTrue(all(x.scope.question_id is None for x in self.result().records if x.metric is Metric.BASE))
    def test_physical_evidence(self):
        self.matrix(); r=self.result(); self.assertTrue(all(d.physical.explicit and d.physical.snapshot==d.record.cell and d.record.evidence for d in r.destinations))
    def test_unique_physical_ids(self):
        self.matrix(); r=self.result(); self.assertEqual(len({x.destination_id for x in r.records}),12); self.assertEqual(len({x.cell.location for x in r.records}),12)
    def test_zero_replacement(self):
        self.distribution(); r=self.result(); nums=[x for x in r.records if x.cell.number==0]; self.assertTrue(nums); self.assertTrue(all(x.requires_replacement_approval for x in nums))
    def test_blank_no_replacement(self):
        self.matrix(); r=self.result(); self.assertTrue(all(not x.requires_replacement_approval for x in r.records if x.cell.state is CellState.BLANK))
    def test_formula_protected(self):
        a=self.matrix(); self.ws.cell(a+7,3,'=1+2'); r=self.result(); f=next(x for x in r.records if x.cell.state is CellState.FORMULA); self.assertEqual(f.eligibility,Eligibility.PROTECTED); self.assertEqual(f.cell.raw,'=1+2')
    def test_sheet_protection(self):
        self.matrix(); self.ws.protection.sheet=True; self.assertEqual({x.eligibility for x in self.result().records},{Eligibility.PROTECTED})
    def test_unassigned_number(self):
        a=self.matrix(); self.ws.cell(1,1,99); r=self.result(); self.assertEqual(r.coverage_status,ValidationState.REVIEW_REQUIRED); self.assertIn('UNASSIGNED_NON_TEXT_VALUE',{x.reason for x in r.unassigned})
    def test_unassigned_text(self):
        a=self.matrix(); self.ws.cell(a+8,3,'b'); r=self.result(); self.assertIn('UNASSIGNED_STATISTICAL_TEXT',{x.reason for x in r.unassigned}); self.assertTrue(all(x.value_kind is ValueKind.NUMERIC for x in r.records))
    def test_header_not_unassigned(self):
        self.matrix(); r=self.result(); self.assertFalse(r.unassigned); self.assertEqual(r.coverage_status,ValidationState.PASS)
    def test_unassigned_blank_not_destination(self):
        a=self.matrix(); self.ws.cell(a+8,3).number_format='0.0'; r=self.result(); self.assertEqual(len(r.records),12); self.assertFalse(r.unassigned)
    def test_changed_request(self):
        self.matrix(); m=self.catalog(); s=m.sections[0]; bad=replace(s.requests[0],product_code='999'); m=replace(m,sections=(replace(s,requests=(bad,*s.requests[1:])),)); self.assertRaises(ValueError,identify_destinations,m)
    def test_duplicate_request(self):
        self.matrix(); m=self.catalog(); s=m.sections[0]; m=replace(m,sections=(replace(s,requests=(*s.requests,s.requests[0])),)); self.assertRaises(ValueError,identify_destinations,m)
    def test_reviewed_metric_catalog(self):
        a=self.matrix(); self.ws.cell(a+7,3).number_format='General'; self.assertRaises(ValueError,identify_destinations,self.catalog())
    def test_shifted(self):
        self.matrix(row=8,col=5); r=self.result(); self.assertEqual({d.request.column for d in r.destinations},set(range(6,12)))
    def test_repeatability_fingerprint(self):
        self.matrix(); m=self.catalog(); before=sha256(self.path.read_bytes()).hexdigest(); self.assertEqual(identify_destinations(m),identify_destinations(m)); self.assertEqual(before,sha256(self.path.read_bytes()).hexdigest())
    def test_upstream_diagnostics(self):
        self.matrix(); r=self.result(); self.assertTrue({i.code for i in r.source.issues}.issubset({i.code for i in r.canonical.issues})); self.assertEqual(r.semantic_status,ValidationState.REVIEW_REQUIRED)
    def test_preservation_retained(self):
        self.matrix(); r=self.result(); self.assertEqual(r.preservation_status,r.source.preservation_status)

    def test_repeated_base_columns_preserved(self):
        self.matrix(); r=self.result(); bases=[x for x in r.records if x.metric is Metric.BASE]; self.assertEqual(len(bases),6); self.assertEqual(len({x.cell.location for x in bases}),6); self.assertEqual(r.status,ValidationState.PASS)
    def test_repeated_question_independent_sections(self):
        self.matrix(); self.ws=self.wb.create_sheet('Second'); self.matrix(); r=self.result(); self.assertEqual(len(r.records),24); self.assertEqual(len({x.destination_id for x in r.records}),24); self.assertEqual(len({d.section_id for d in r.destinations}),2)
    def test_unassigned_formula_preserved(self):
        self.matrix(); self.ws['A1']='=1+2'; r=self.result(); self.assertEqual(len(r.unassigned),1); self.assertEqual(r.unassigned[0].physical.snapshot.state,CellState.FORMULA); self.assertEqual(r.coverage_status,ValidationState.REVIEW_REQUIRED)
    def test_foreign_workbook_identity(self):
        self.matrix(); m=self.catalog(); self.assertRaises(ValueError,identify_destinations,replace(m,workbook_id='foreign'))
    def test_storage_request_retained(self):
        self.matrix(); r=self.result(); self.assertTrue(all(d.request.requested_unit is Unit.PERCENT and d.record.unit is Unit.UNKNOWN for d in r.destinations if d.record.metric is Metric.PERCENTAGE))

if __name__=='__main__': unittest.main()
