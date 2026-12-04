"""Synthetic marker evidence and comparison claims; never approve writes."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import Workbook
from app.skills.topline_generation.contracts import (MarkerState, Metric, NumericValue, ResponseKind, SignificanceRecord, SourceLocation, SourceStatisticalRecord, StatisticalIdentity, StatisticalScope, SubjectKind, Unit, ValidationState, ValueState)
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole
from app.skills.topline_generation.mapping_contracts import SourceKind, SourceReference
from app.skills.topline_generation.source_index import IndexedSource, SourceIndex
from app.skills.topline_generation.template_parser import parse_template
from app.skills.topline_generation.significance_mapping import assess_significance, ComparisonClaim, ComparisonTarget, LEGEND, _confidence
from test_topline_generation_template_parser import matrix

class SignificanceMappingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup)
        for absent in (False,True):
            wb=Workbook();ws=wb.active;matrix(ws,slots=not absent)
            if not absent: ws['C12']='b'
            p=Path(tmp.name)/f'{absent}.xlsx';wb.save(p);wb.close()
            r=parse_template(WorkbookInput(p,InputRole.TEMPLATE))
            if r.extraction_status is not ValidationState.PASS or r.inventory is None:raise AssertionError(r.issues)
            if absent:cls.absent=r.inventory
            else:cls.inventory=r.inventory
    def setUp(self):
        self.wid='b'*64;self.entries={};self.pairs=[]
        self.dests=sorted((d for d in self.inventory.source.source.destinations if d.record.cell.location.coordinate in ('C11','D11')),key=lambda d:d.record.cell.location.coordinate)
        for n,d in enumerate(self.dests):
            scope=StatisticalScope('Synthetic','7','Q33.1','1',SubjectKind.PRODUCT,d.header.product_code,('Total',),'All')
            stat=SourceStatisticalRecord(f's{n}',StatisticalIdentity(scope,Metric.PERCENTAGE,ResponseKind.CATEGORY,'high'),'Q33.1 LIKING',NumericValue('50',Decimal(50),Unit.PERCENT,ValueState.PRESENT),(SourceLocation(self.wid,'Percents',f'{"CD"[n]}20'),),'High')
            e=IndexedSource((self.wid,SourceKind.STATISTIC,stat.record_id),scope,Metric.PERCENTAGE,stat);self.entries[e.key]=e
            self.pairs.append((d.record.destination_id,e.reference))
            m=SignificanceRecord(stat.record_id,scope.subject_id,MarkerState.PRESENT,'B' if n==0 else 'a',(SourceLocation(self.wid,'Markers',f'{"CD"[n]}21'),),confidence_legend=LEGEND)
            e=IndexedSource((self.wid,SourceKind.SIGNIFICANCE,stat.record_id),scope,Metric.PERCENTAGE,m);self.entries[e.key]=e
        self.first=self.pairs[0][0];self.second=self.pairs[1][0]
        self.marker_key=(self.wid,SourceKind.SIGNIFICANCE,'s0')
        self.slot=next(s for s in self.inventory.slots if s.numerical_destination_id==self.first)
        self.claim=ComparisonClaim(self.inventory.workbook_id,self.slot.record.destination_id,self.entries[self.marker_key].reference,'synthetic group',(ComparisonTarget('B',self.second,self.pairs[1][1]),),('unapproved synthetic evidence',))
    def index(self):return SourceIndex(self.entries,{},{},())
    def run_assessment(self,claims=(),pairs=None,inventory=None):return assess_significance(inventory or self.inventory,self.index(),tuple(self.pairs if pairs is None else pairs),claims)
    def first_result(self,claims=()):return next(a for a in self.run_assessment(claims).assessments if a.numerical.destination_id==self.first).candidates[0]
    def modify_marker(self,**changes):
        e=self.entries[self.marker_key];self.entries[e.key]=replace(e,record=replace(e.record,**changes))
    def test_exact_link(self):
        c=self.first_result();self.assertEqual(c.marker.statistical_record_id,c.statistic.record_id);self.assertEqual(c.reference.key,self.marker_key)
    def test_case_preserved(self):
        c=self.first_result();self.assertEqual(c.marker.raw_marker,'B');self.assertEqual(c.confidence,(('B',95),));self.assertIn('EXISTING_MARKER_REPLACEMENT_APPROVAL_REQUIRED',c.diagnostics)
    def test_lowercase(self):self.modify_marker(raw_marker='b');self.assertEqual(self.first_result().confidence,(('b',90),))
    def test_legend_unknown(self):self.modify_marker(confidence_legend=None);self.assertIn('CONFIDENCE_LEGEND_REVIEW',self.first_result().diagnostics)
    def test_plus_confidence(self):self.assertEqual((_confidence(LEGEND,'+'),_confidence(LEGEND,'++')),(90,95))
    def test_all_slots_review(self):
        r=self.run_assessment();self.assertEqual(len(r.assessments),6);self.assertTrue(all(a.status is ValidationState.REVIEW_REQUIRED and not a.write_authorized for a in r.assessments));self.assertFalse(r.write_authorized)
    def test_missing_parent(self):self.assertTrue(all('NO_NUMERICAL_PARENT_CANDIDATE' in a.diagnostics for a in self.run_assessment(pairs=()).assessments))
    def test_blank_no_deletion(self):
        self.modify_marker(state=MarkerState.VERIFIED_BLANK,raw_marker=None);c=self.first_result();self.assertIsNotNone(c.reference);self.assertIn('EXISTING_MARKER_DELETION_NOT_AUTHORIZED',c.diagnostics)
    def test_absent_no_reference(self):
        self.modify_marker(state=MarkerState.ABSENT,raw_marker=None,provenance=());c=self.first_result();self.assertIsNone(c.reference);self.assertIn('EXISTING_MARKER_RETAIN_FOR_REVIEW',c.diagnostics)
    def test_missing_record_distinct(self):
        del self.entries[self.marker_key];c=self.first_result();self.assertIsNone(c.marker);self.assertIn('SOURCE_MARKER_RECORD_MISSING',c.diagnostics)
    def test_absent_template_slot(self):
        ds={d.record.cell.location.coordinate:d.record.destination_id for d in self.absent.source.source.destinations}
        pairs=((ds['C11'],self.pairs[0][1]),);r=self.run_assessment(pairs=pairs,inventory=self.absent)
        a=next(a for a in r.assessments if a.numerical.destination_id==ds['C11']);self.assertIn('SOURCE_MARKER_WITHOUT_TEMPLATE_SLOT',a.candidates[0].diagnostics);self.assertIsNone(a.slot.record)
    def test_parent_conflict(self):
        self.modify_marker(receiving_subject_id='other')
        with self.assertRaisesRegex(ValueError,'SOURCE_MARKER_PARENT_CONFLICT'):self.run_assessment()
    def test_wrong_product(self):
        with self.assertRaisesRegex(ValueError,'MARKER_PARENT_IDENTITY_CONFLICT'):self.run_assessment(pairs=((self.first,self.pairs[1][1]),))
    def test_duplicate_parent(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE_MARKER_PARENT_CANDIDATE'):self.run_assessment(pairs=(*self.pairs,self.pairs[0]))
    def test_foreign_ref(self):
        with self.assertRaisesRegex(ValueError,'SOURCE_NOT_FOUND'):self.run_assessment(pairs=((self.first,replace(self.pairs[0][1],record_id='missing')),))
    def test_consistent_claim_is_not_approval(self):
        c=self.first_result((self.claim,));self.assertTrue(c.claim_consistent);self.assertIn('COMPARISON_CLAIM_APPROVAL_REQUIRED',c.diagnostics);self.assertIn('COMPARISON_GROUP_EQUIVALENCE_REQUIRED',c.diagnostics)
    def test_wrong_token(self):
        c=self.first_result((replace(self.claim,targets=(replace(self.claim.targets[0],token='b'),)),));self.assertFalse(c.claim_consistent)
    def test_self_comparison(self):
        c=self.first_result((replace(self.claim,targets=(ComparisonTarget('B',self.first,self.pairs[0][1]),)),));self.assertFalse(c.claim_consistent)
    def test_stale_claim(self):
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE_COMPARISON_CLAIM'):self.run_assessment((replace(self.claim,template_sha256='c'*64),))
    def test_conflicting_source_group(self):self.modify_marker(comparison_group_id='other');self.assertFalse(self.first_result((self.claim,)).claim_consistent)
    def test_reversed_pairs(self):self.assertEqual(self.run_assessment(),self.run_assessment(pairs=tuple(reversed(self.pairs))))
