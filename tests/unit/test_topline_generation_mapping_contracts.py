from dataclasses import replace
import unittest

from app.skills.topline_generation.contracts import Metric, ResponseKind, SourceLocation, Unit, ValidationState
from app.skills.topline_generation.destination_contracts import (CellSnapshot, CellState, DestinationCatalog, DestinationRecord, DestinationScope, SectionKind, ValueKind)
from app.skills.topline_generation.mapping_contracts import (MappingCatalog, MappingRecord, MappingStatus, MatchCheck, MatchDimension, SourceKind, SourceReference, required_dimensions)


class MappingContractTests(unittest.TestCase):
    def setUp(self):
        self.template = 'a'*64
        self.panel = 'b'*64
        self.dest = DestinationRecord('d1', self.template, SectionKind.HEDONICS,
            DestinationScope(question_id='Q33.1'), CellSnapshot(SourceLocation(self.template,'Synthetic','C11'), CellState.BLANK),
            ValueKind.NUMERIC, Metric.PERCENTAGE, Unit.UNKNOWN, ResponseKind.NET, 'template-label:top-2')
        self.source = SourceReference(self.panel,SourceKind.STATISTIC,'s1',(SourceLocation(self.panel,'Percents','C10'),))

    def checks(self, dest):
        return tuple(MatchCheck(d,ValidationState.PASS,('synthetic-evidence:'+d.value,)) for d in sorted(required_dimensions(dest)))

    def matched(self, dest=None, source=None):
        d=dest or self.dest
        return MappingRecord(d,MappingStatus.MATCHED,(source or self.source,),self.checks(d))

    def catalog(self, records, destinations=None, panels=None):
        return MappingCatalog(DestinationCatalog(self.template,self.template,tuple(destinations or [self.dest])),panels or (self.panel,),tuple(records))

    def unmatched(self, dest=None):
        return MappingRecord(dest or self.dest, MappingStatus.UNMATCHED, diagnostics=('UNRESOLVED',))

    def marker(self):
        return replace(self.dest,destination_id='m1',cell=CellSnapshot(SourceLocation(self.template,'Synthetic','C12'),CellState.TEXT,'b'),value_kind=ValueKind.SIGNIFICANCE,associated_destination_id='d1')

    def test_unmatched(self):
        self.assertEqual(self.catalog([self.unmatched()]).status,ValidationState.REVIEW_REQUIRED)
    def test_matched_claim_not_authorized(self):
        r=self.matched(); c=self.catalog([r]); self.assertFalse(r.write_authorized);self.assertFalse(c.write_authorized);self.assertEqual(c.status,ValidationState.REVIEW_REQUIRED)
    def test_missing_check(self):
        r=self.matched()
        for dimension in required_dimensions(self.dest):
            with self.subTest(dimension=dimension),self.assertRaises(ValueError):replace(r,checks=tuple(c for c in r.checks if c.dimension!=dimension))
    def test_failed_check(self):
        r=self.matched()
        with self.assertRaises(ValueError):replace(r,checks=(replace(r.checks[0],status=ValidationState.FAILED),*r.checks[1:]))
    def test_check_without_evidence(self):
        with self.assertRaises(ValueError):MatchCheck(MatchDimension.PROJECT,ValidationState.PASS)
    def test_duplicate_check(self):
        r=self.matched()
        with self.assertRaises(ValueError):replace(r,checks=(*r.checks,r.checks[0]))
    def test_no_source(self):
        with self.assertRaises(ValueError):replace(self.matched(),sources=())
    def test_multiple_match_sources(self):
        with self.assertRaises(ValueError):replace(self.matched(),sources=(self.source,replace(self.source,record_id='s2')))
    def test_duplicate_source(self):
        with self.assertRaises(ValueError):replace(self.unmatched(),sources=(self.source,self.source))
    def test_ambiguous(self):
        self.assertEqual(MappingRecord(self.dest,MappingStatus.AMBIGUOUS,(self.source,replace(self.source,record_id='s2')),diagnostics=('MULTIPLE',)).status,MappingStatus.AMBIGUOUS)
        with self.assertRaises(ValueError):MappingRecord(self.dest,MappingStatus.AMBIGUOUS,(self.source,),diagnostics=('MULTIPLE',))
    def test_conflict(self):
        self.assertEqual(MappingRecord(self.dest,MappingStatus.CONFLICT,(self.source,),diagnostics=('INCOMPATIBLE',)).status,MappingStatus.CONFLICT)
    def test_unresolved_requires_diagnostic(self):
        with self.assertRaises(ValueError):MappingRecord(self.dest,MappingStatus.UNMATCHED)
    def test_match_cannot_hide_diagnostic(self):
        with self.assertRaises(ValueError):replace(self.matched(),diagnostics=('UNRESOLVED',))
    def test_foreign_location(self):
        with self.assertRaises(ValueError):replace(self.source,locations=(SourceLocation('c'*64,'Percents','C10'),))
    def test_missing_location(self):
        with self.assertRaises(ValueError):replace(self.source,locations=())
    def test_bad_fingerprint(self):
        with self.assertRaises(ValueError):replace(self.source,workbook_sha256='wrong')
    def test_foreign_source(self):
        with self.assertRaises(ValueError):self.catalog([self.matched()],panels=('c'*64,))
    def test_template_as_panel(self):
        with self.assertRaises(ValueError):self.catalog([self.unmatched()],panels=(self.template,))
    def test_duplicate_panels(self):
        with self.assertRaises(ValueError):self.catalog([self.unmatched()],panels=(self.panel,self.panel))
    def test_duplicate_outcomes(self):
        with self.assertRaises(ValueError):self.catalog([self.unmatched(),self.unmatched()])
    def test_missing_outcome(self):
        with self.assertRaises(ValueError):self.catalog([])
    def test_changed_destination(self):
        r=replace(self.unmatched(),destination=replace(self.dest,scope=DestinationScope(question_id='Q33.2')))
        with self.assertRaises(ValueError):self.catalog([r])
    def test_wrong_kind(self):
        with self.assertRaises(ValueError):self.matched(source=replace(self.source,kind=SourceKind.BASE))
    def test_base_kind(self):
        d=replace(self.dest,metric=Metric.BASE,response_kind=ResponseKind.NONE,response_id=None)
        self.assertEqual(self.matched(d,replace(self.source,kind=SourceKind.BASE)).status,MappingStatus.MATCHED)
        self.assertNotIn(MatchDimension.SCALE,required_dimensions(d))
    def test_marker_parent(self):
        m=self.marker(); mr=self.matched(m,replace(self.source,kind=SourceKind.SIGNIFICANCE))
        self.assertIn(MatchDimension.COMPARISON,required_dimensions(m))
        self.assertEqual(len(self.catalog([self.matched(),mr],[self.dest,m]).records),2)
        with self.assertRaises(ValueError):self.catalog([self.unmatched(),mr],[self.dest,m])
    def test_marker_mismatch(self):
        m=self.marker(); mr=self.matched(m,replace(self.source,kind=SourceKind.SIGNIFICANCE,record_id='s2'))
        with self.assertRaises(ValueError):self.catalog([self.matched(),mr],[self.dest,m])
    def test_reuse_source(self):
        d=replace(self.dest,destination_id='d2',cell=replace(self.dest.cell,location=SourceLocation(self.template,'Synthetic','D11')))
        self.assertEqual(len(self.catalog([self.matched(),self.matched(d)],[self.dest,d]).records),2)
    def test_repeatability(self):
        self.assertEqual(self.catalog([self.unmatched()]),self.catalog([self.unmatched()]))
