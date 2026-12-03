"""Synthetic marker tests, without client research data."""
from dataclasses import replace
import unittest
from app.skills.topline_generation.contracts import Metric, MarkerState, ValidationState
from app.skills.topline_generation.input_validation import InputRole, InputValidationError, verify_fingerprint
from app.skills.topline_generation.statistical_extraction import extract_statistics
from app.skills.topline_generation.significance_extraction import (extract_significance,
    ComparisonDefinition, ComparisonMetadata)
import test_topline_generation_statistical_extraction as fixture


class SignificanceExtractionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.StatisticalExtractionTests(methodName='test_primary_sources_and_counts')
        self.f.setUp();self.addCleanup(self.f.doCleanups)
        for name in ('Tables','Percents','Markers'):
            ws=self.f.wb[name];ws.cell(ws.max_row,2).value='90% lower case or +, 95% UPPER CASE or ++'

    def insert(self, sheet, label, a=None,b=None,tag='PV',marker_tag='MK'):
        ws=self.f.wb[sheet]
        r=(self.f.rows(sheet,'RW',label)[0]+1 if sheet=='Tables' and tag=='PV' else self.f.rows(sheet,tag,label)[0])
        ws.insert_rows(r+1);ws.cell(r+1,1,marker_tag)
        ws.cell(r+1,3,a);ws.cell(r+1,4,b)
        return r+1

    def mark(self,label='Like extremely',a='B',b=None,tag='PV'):
        for sheet in ('Tables','Markers'):self.insert(sheet,label,a,b,tag)

    def prepare(self):
        i,m,b,base=self.f.prepare();s=extract_statistics(i,m,b,base)
        self.assertEqual(s.extraction_status,ValidationState.PASS,s.issues)
        return i,m,b,s

    def run_sig(self,metadata=None):
        i,m,b,s=self.prepare();meta=metadata(m,b) if metadata else None
        r=extract_significance(i,m,b,s,meta);verify_fingerprint(i,m);return r,s

    def find(self,r,s,metric=Metric.PERCENTAGE,label='like extremely',product='001'):
        id=self.f.find(s,metric,label,product).record_id
        return next(x for x in r.records if x.statistical_record_id==id)

    def issue(self,r,code): self.assertIn(code,{x.code for x in r.issues})

    def defs(self,m,b,token='B'):
        cols=next(t.columns for t in b.tables if t.identity.boundary.worksheet=='Markers')
        return ComparisonMetadata(m.file_id,(ComparisonDefinition(1,cols[0].semantic_key,token,(cols[1].semantic_key,),'synthetic-group','synthetic-approved-evidence'),))

    def test_primary_marker_and_provenance(self):
        self.mark();r,s=self.run_sig();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        x=self.find(r,s);self.assertEqual(x.state,MarkerState.PRESENT);self.assertEqual(x.raw_marker,'B')
        self.assertEqual({p.worksheet for p in x.provenance},{'Tables','Markers'})
        self.assertEqual(len(r.observations),4);self.assertEqual(len(r.records),14)

    def test_blank_is_not_absence(self):
        self.mark();r,s=self.run_sig();x=self.find(r,s,product='002');y=self.find(r,s,label='like very much')
        self.assertEqual(x.state,MarkerState.VERIFIED_BLANK);self.assertTrue(x.provenance)
        self.assertEqual(y.state,MarkerState.ABSENT);self.assertEqual(y.provenance,())

    def test_no_rows_no_invented_markers(self):
        r,s=self.run_sig();self.assertTrue(all(x.state is MarkerState.ABSENT for x in r.records));self.assertEqual(r.observations,())

    def test_case_and_legend(self):
        self.mark(a='b',b='A');r,s=self.run_sig();self.assertEqual({(t.token,t.confidence_percent) for t in r.interpretations},{('b',90),('A',95)})
        self.assertEqual(self.find(r,s).raw_marker,'b')

    def test_plus_symbols(self):
        self.mark(a='+',b='++');r,s=self.run_sig();self.assertEqual({(t.token,t.confidence_percent) for t in r.interpretations},{('+',90),('++',95)})

    def test_missing_legend_does_not_infer(self):
        self.mark()
        for ws in [self.f.wb[n] for n in ('Tables','Markers','Percents')]:ws.cell(ws.max_row,2).value='Other footer'
        r,s=self.run_sig();self.assertIsNone(r.interpretations[0].confidence_percent);self.issue(r,'COMPARISON_INTERPRETATION_REQUIRED')

    def test_mean_association(self):
        self.mark('Mean score','b',tag='RS');r,s=self.run_sig();self.assertEqual(self.find(r,s,Metric.MEAN,None).raw_marker,'b')
        self.assertEqual(self.find(r,s,Metric.STANDARD_DEVIATION,None).state,MarkerState.ABSENT)

    def test_net_association(self):
        self.mark(' Top 2 Box (NET)');r,s=self.run_sig();self.assertEqual(self.find(r,s,label='top 2 box (net)').raw_marker,'B')
        self.assertEqual(self.find(r,s).state,MarkerState.ABSENT)

    def test_comparison_not_guessed(self):
        self.mark();r,s=self.run_sig();x=self.find(r,s);self.assertEqual(x.referenced_subject_ids,());self.assertIsNone(x.comparison_group_id)
        self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED);self.issue(r,'COMPARISON_INTERPRETATION_REQUIRED')

    def test_explicit_definition(self):
        self.mark();r,s=self.run_sig(self.defs);x=self.find(r,s)
        self.assertEqual(x.referenced_subject_ids,('002',));self.assertEqual(x.comparison_group_id,'synthetic-group');self.assertEqual(r.interpretations[0].evidence_id,'synthetic-approved-evidence')
        self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues);self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)

    def test_reordered_columns(self):
        self.mark();ws=self.f.wb['Markers']
        for row in range(7,ws.max_row+1):
            a,b=ws.cell(row,3).value,ws.cell(row,4).value;ws.cell(row,3).value=b;ws.cell(row,4).value=a
        r,s=self.run_sig();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues);self.assertEqual(self.find(r,s).raw_marker,'B')

    def test_case_conflict(self):
        self.insert('Tables','Like extremely','B');self.insert('Markers','Like extremely','b');r,s=self.run_sig()
        self.issue(r,'MARKER_COPY_CONFLICT');self.assertEqual(self.find(r,s).state,MarkerState.UNRESOLVED);self.assertEqual(r.extraction_status,ValidationState.REVIEW_REQUIRED)

    def test_missing_marker_copy(self):
        self.insert('Tables','Like extremely','B');r,s=self.run_sig();self.issue(r,'MARKER_COPY_CONFLICT')

    def test_marker_copy_missing_tables(self):
        self.insert('Markers','Like extremely','B');r,s=self.run_sig();self.issue(r,'MARKER_COPY_CONFLICT')

    def test_unsupported_notation(self):
        self.mark(a='AB');r,s=self.run_sig();self.issue(r,'UNSUPPORTED_MARKER');self.assertEqual(self.find(r,s).raw_marker,'AB');self.assertEqual(self.find(r,s).state,MarkerState.UNRESOLVED)

    def test_multiple_tokens_preserved(self):
        self.mark(a='B, c');r,s=self.run_sig();self.assertEqual(self.find(r,s).raw_marker,'B, c');self.assertEqual({t.token for t in r.interpretations},{'B','c'})

    def test_suppressed_and_unavailable(self):
        self.mark(a='suppressed',b='unavailable');r,s=self.run_sig();self.assertEqual(self.find(r,s).state,MarkerState.SUPPRESSED);self.assertEqual(self.find(r,s,product='002').state,MarkerState.UNAVAILABLE)

    def test_formula_marker_unresolved(self):
        self.mark(a='=1+1');r,s=self.run_sig();self.issue(r,'UNSUPPORTED_MARKER')

    def test_orphan_mk(self):
        # Add a marker after another marker, not after a numeric row.
        self.mark();ws=self.f.wb['Markers'];row=self.f.rows('Markers','MK')[0];ws.insert_rows(row+1);ws.cell(row+1,1,'MK');ws.cell(row+1,3,'B')
        r,s=self.run_sig();self.issue(r,'ORPHAN_MK')

    def test_unlabeled_column(self):
        self.mark();ws=self.f.wb['Markers'];ws.cell(self.f.rows('Markers','MK')[0],5,'B');r,s=self.run_sig();self.issue(r,'UNLABELED_MARKER_COLUMN')

    def test_flags_preserved_not_interpreted(self):
        for n in ('Tables','Percents','Markers'):
            ws=self.f.wb[n];ws.insert_rows(8);ws.cell(8,1,'CF');ws.cell(8,3,'***')
        self.mark();r,s=self.run_sig();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues);self.assertEqual(sum(f.raw=='***' for f in r.flags),3);self.issue(r,'CF_SEMANTICS_REQUIRED')

    def test_flags_conflict(self):
        for n in ('Tables','Percents','Markers'):
            ws=self.f.wb[n];ws.insert_rows(8);ws.cell(8,1,'CF');ws.cell(8,3,'***' if n=='Markers' else None)
        self.mark();r,s=self.run_sig();self.issue(r,'CF_COPY_CONFLICT')

    def test_legend_conflict(self):
        self.mark();ws=self.f.wb['Tables'];ws.cell(ws.max_row,2,'different legend');r,s=self.run_sig();self.issue(r,'LEGEND_COPY_CONFLICT')

    def test_unmatched_metadata(self):
        self.mark();r,s=self.run_sig(lambda m,b:replace(self.defs(m,b),definitions=(replace(self.defs(m,b).definitions[0],table_number=99),)));self.issue(r,'UNMATCHED_COMPARISON_METADATA')

    def test_unused_metadata(self):
        self.mark();r,s=self.run_sig(lambda m,b:self.defs(m,b,'b'));self.issue(r,'UNUSED_COMPARISON_METADATA')

    def test_metadata_fingerprint(self):
        self.mark();i,m,b,s=self.prepare()
        with self.assertRaises(InputValidationError):extract_significance(i,m,b,s,replace(self.defs(m,b),workbook_id='other'))

    def test_self_comparison_rejected(self):
        self.mark();i,m,b,s=self.prepare();d=self.defs(m,b).definitions[0]
        with self.assertRaises(ValueError):replace(d,referenced_keys=(d.receiving_key,))

    def test_duplicate_metadata_rejected(self):
        self.mark();i,m,b,s=self.prepare();d=self.defs(m,b).definitions[0]
        with self.assertRaises(ValueError):ComparisonMetadata(m.file_id,(d,d))

    def test_changed_snapshot(self):
        self.mark();i,m,b,s=self.prepare();self.f.wb['Markers'].cell(self.f.rows('Markers','MK')[0],3,'b');self.f.wb.save(self.f.path)
        with self.assertRaises(InputValidationError):extract_significance(i,m,b,s)

    def test_unaccepted_statistics(self):
        self.mark();i,m,b,s=self.prepare();r=extract_significance(i,m,b,replace(s,extraction_status=ValidationState.REVIEW_REQUIRED))
        self.issue(r,'PREREQUISITES_NOT_ACCEPTED');self.assertEqual(r.records,())

    def test_catalog_mismatch(self):
        self.mark();i,m,b,s=self.prepare()
        with self.assertRaises(InputValidationError):extract_significance(i,m,b,replace(s,workbook_id='other'))

    def test_template_role(self):
        self.mark();i,m,b,s=self.prepare()
        with self.assertRaises(InputValidationError):extract_significance(replace(i,role=InputRole.TEMPLATE),m,b,s)
