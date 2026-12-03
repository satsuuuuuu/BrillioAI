"""Synthetic consolidation tests. No client research data."""
from dataclasses import replace
from decimal import Decimal
import unittest
from app.skills.topline_generation.contracts import (Metric, MarkerState, Unit, ValueState, ValidationState, SourceLocation)
from app.skills.topline_generation.statistical_extraction import extract_statistics
from app.skills.topline_generation.significance_extraction import extract_significance
from app.skills.topline_generation.record_deduplication import consolidate_records
import test_topline_generation_significance_extraction as fixture


class RecordDeduplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f=fixture.SignificanceExtractionTests(methodName='test_primary_marker_and_provenance')
        f.setUp();cls.addClassCleanup(f.doCleanups);f.mark()
        i,m,b,cls.bases=f.f.prepare()
        cls.stats=extract_statistics(i,m,b,cls.bases)
        cls.sig=extract_significance(i,m,b,cls.stats)
        assert all(c.extraction_status is ValidationState.PASS for c in (cls.bases,cls.stats,cls.sig))
        cls.stat=next(r for r in cls.stats.records if r.identity.metric is Metric.PERCENTAGE and r.identity.response_id=='like extremely' and r.identity.scope.subject_id=='001')
        cls.marker=next(r for r in cls.sig.records if r.statistical_record_id==cls.stat.record_id)

    def run_case(self,b=None,s=None,m=None):
        return consolidate_records(b or self.bases,s or self.stats,m or self.sig)

    def issue(self,r,code):self.assertIn(code,{i.code for i in r.issues})

    def add_stat(self,stat,marker=None):
        return self.run_case(s=replace(self.stats,records=(*self.stats.records,stat)),m=replace(self.sig,records=(*self.sig.records,marker)) if marker is not None else None)

    def test_valid_baseline(self):
        r=self.run_case();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        self.assertEqual((len(r.bases),len(r.statistics),len(r.significance)),(2,22,14))
        self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)

    def test_duplicate_statistic(self):
        r=self.add_stat(self.stat);self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        self.assertEqual(len(r.statistics),22)
        self.assertEqual(len(next(g.members for g in r.statistics if g.canonical.record_id==self.stat.record_id)),2)

    def test_alias_and_raw_precision_evidence(self):
        loc=SourceLocation(self.stats.workbook_id,'Percents','C999')
        d=replace(self.stat,record_id='zzz-alias',value=replace(self.stat.value,raw='30.000'),provenance=(loc,))
        marker=replace(self.marker,statistical_record_id=d.record_id)
        interps=tuple(replace(x,statistical_record_id=d.record_id) for x in self.sig.interpretations if x.statistical_record_id==self.stat.record_id)
        r=self.run_case(s=replace(self.stats,records=(*self.stats.records,d)),m=replace(self.sig,records=(*self.sig.records,marker),interpretations=(*self.sig.interpretations,*interps)))
        self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        g=next(g for g in r.statistics if g.canonical.identity==self.stat.identity)
        self.assertIn(loc,g.canonical.provenance);self.assertIn('30.000',{x.value.raw for x in g.members});self.assertEqual(len(g.members),2)
        self.assertEqual(len(next(g.members for g in r.significance if g.canonical.statistical_record_id==self.stat.record_id)),2)

    def test_duplicate_base(self):
        b=self.bases.records[0];r=self.run_case(b=replace(self.bases,records=(*self.bases.records,b)))
        self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues);self.assertEqual(len(r.bases),2)

    def test_duplicate_marker(self):
        r=self.run_case(m=replace(self.sig,records=(*self.sig.records,self.marker)))
        self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues);self.assertEqual(len(r.significance),14)

    def test_conflicting_values(self):
        r=self.add_stat(replace(self.stat,value=replace(self.stat.value,raw='31',normalized=Decimal(31))))
        self.issue(r,'STATISTIC_CONFLICT');self.assertFalse(any(g.canonical.identity==self.stat.identity for g in r.statistics))

    def test_conflicting_units(self):
        r=self.add_stat(replace(self.stat,value=replace(self.stat.value,unit=Unit.PROPORTION)))
        self.issue(r,'STATISTIC_CONFLICT')

    def test_conflicting_base_value(self):
        b=self.bases.records[0];d=replace(b,base=replace(b.base,value=replace(b.base.value,raw='99',normalized=Decimal(99))))
        r=self.run_case(b=replace(self.bases,records=(*self.bases.records,d)));self.issue(r,'BASE_CONFLICT');self.issue(r,'BASE_LINK_UNRESOLVED')

    def test_base_link_missing(self):
        r=self.run_case(s=replace(self.stats,records=tuple(replace(x,base=None) if x==self.stat else x for x in self.stats.records)))
        self.issue(r,'BASE_LINK_UNRESOLVED')

    def test_base_link_wrong_value(self):
        b=self.stat.base;d=replace(self.stat,base=replace(b,value=replace(b.value,raw='99',normalized=Decimal(99))))
        r=self.add_stat(d);self.issue(r,'BASE_LINK_UNRESOLVED')

    def test_base_subject_mismatch(self):
        other=next(b.base for b in self.bases.records if b.base.scope.subject_id!='001')
        r=self.run_case(s=replace(self.stats,records=tuple(replace(x,base=other) if x==self.stat else x for x in self.stats.records)))
        self.issue(r,'BASE_SUBJECT_MISMATCH')

    def test_primary_location_collision(self):
        d=replace(self.stat,record_id='different',identity=replace(self.stat.identity,scale_id='different'))
        r=self.add_stat(d);self.issue(r,'PRIMARY_LOCATION_COLLISION')

    def test_marker_case_conflict(self):
        r=self.run_case(m=replace(self.sig,records=(*self.sig.records,replace(self.marker,raw_marker='b'))));self.issue(r,'SIGNIFICANCE_CONFLICT')

    def test_marker_blank_conflict(self):
        d=replace(self.marker,state=MarkerState.VERIFIED_BLANK,raw_marker=None)
        r=self.run_case(m=replace(self.sig,records=(*self.sig.records,d)));self.issue(r,'SIGNIFICANCE_CONFLICT')

    def test_marker_absent_conflict(self):
        d=replace(self.marker,state=MarkerState.ABSENT,raw_marker=None,provenance=())
        r=self.run_case(m=replace(self.sig,records=(*self.sig.records,d)));self.issue(r,'SIGNIFICANCE_CONFLICT')

    def test_missing_marker(self):
        r=self.run_case(m=replace(self.sig,records=tuple(x for x in self.sig.records if x!=self.marker)));self.issue(r,'MISSING_SIGNIFICANCE')

    def test_orphan_marker(self):
        r=self.run_case(m=replace(self.sig,records=(*self.sig.records,replace(self.marker,statistical_record_id='unknown'))));self.issue(r,'ORPHAN_SIGNIFICANCE')

    def test_marker_subject(self):
        r=self.run_case(m=replace(self.sig,records=tuple(replace(x,receiving_subject_id='wrong') if x==self.marker else x for x in self.sig.records)));self.issue(r,'SIGNIFICANCE_SUBJECT_MISMATCH')

    def test_interpretation_conflict(self):
        d=replace(self.stat,record_id='zzz-alias');m=replace(self.marker,statistical_record_id=d.record_id)
        r=self.add_stat(d,m);self.issue(r,'SIGNIFICANCE_CONFLICT')

    def test_fingerprint_mismatch(self):
        with self.assertRaises(ValueError):self.run_case(m=replace(self.sig,workbook_id='foreign'))

    def test_foreign_provenance(self):
        r=self.add_stat(replace(self.stat,provenance=(SourceLocation('foreign','Percents','C9'),)));self.issue(r,'FOREIGN_PROVENANCE')

    def test_prerequisite_review(self):
        r=self.run_case(s=replace(self.stats,extraction_status=ValidationState.REVIEW_REQUIRED));self.issue(r,'PREREQUISITES_NOT_ACCEPTED');self.assertFalse(r.statistics)

    def test_exclusion_mismatch(self):
        r=self.run_case(m=replace(self.sig,excluded_tables=(99,)));self.issue(r,'EXCLUSION_MISMATCH')

    def test_distinct_response_and_product(self):
        r=self.run_case();self.assertEqual(len({g.canonical.identity for g in r.statistics}),22)
        self.assertEqual(len({g.canonical.identity.scope.subject_id for g in r.statistics}),2)

    def test_deterministic_order(self):
        a=self.run_case();b=self.run_case(b=replace(self.bases,records=self.bases.records[::-1]),s=replace(self.stats,records=self.stats.records[::-1]),m=replace(self.sig,records=self.sig.records[::-1]))
        self.assertEqual((a.bases,a.statistics,a.significance,a.issues),(b.bases,b.statistics,b.significance,b.issues))

    def test_repeatable(self):
        self.assertEqual(self.run_case(),self.run_case())

    def test_sources_retained(self):
        r=self.run_case();self.assertIs(r.source_bases,self.bases);self.assertIs(r.source_statistics,self.stats);self.assertIs(r.source_significance,self.sig)

    def test_stat_id_collision(self):
        d=replace(self.stat,identity=replace(self.stat.identity,scale_id='other-scale'))
        r=self.add_stat(d);self.issue(r,'STATISTIC_ID_COLLISION')

    def test_cross_table_candidates_not_merged(self):
        b=next(r for r in self.bases.records if r.base.base_id==self.stat.base.base_id)
        newbase=replace(b.base,base_id='other-base',scope=replace(b.base.scope,table_id='2'))
        newb=replace(b,base=newbase)
        d=replace(self.stat,record_id='other-stat',identity=replace(self.stat.identity,scope=replace(self.stat.identity.scope,table_id='2')),base=newbase,provenance=(SourceLocation(self.stats.workbook_id,'Percents','C999'),))
        r=self.run_case(b=replace(self.bases,records=(*self.bases.records,newb)),s=replace(self.stats,records=(*self.stats.records,d)),m=replace(self.sig,records=(*self.sig.records,replace(self.marker,statistical_record_id=d.record_id))))
        self.issue(r,'CROSS_TABLE_EQUIVALENCE_REQUIRED');self.assertEqual(len(r.statistics),23)

if __name__=='__main__':unittest.main()
