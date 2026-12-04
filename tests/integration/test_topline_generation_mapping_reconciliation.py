"""Reconciliation coverage and conservative decisions on synthetic workbooks."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from app.skills.topline_generation.contracts import Metric, Unit, ValidationState
from app.skills.topline_generation.destination_contracts import ValueKind
from app.skills.topline_generation.distribution_mapping import assess_distributions
from app.skills.topline_generation.hedonics_mapping import HedonicMapping
from app.skills.topline_generation.jar_mapping import JarMapping
from app.skills.topline_generation.mapping_contracts import MappingStatus, SourceKind
from app.skills.topline_generation.mapping_reconciliation import reconcile_mapping, _decision
from app.skills.topline_generation.numerical_resolution import UnitClaim
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from test_topline_generation_distribution_mapping import panel, template

class MappingReconciliationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup); root=Path(tmp.name)
        cls.items=(panel(root/'p.xlsx'),); cls.batch=parse_panels(cls.items)
        cls.item=template(root/'t.xlsx'); cls.t=parse_template(cls.item)
        cls.d=assess_distributions(cls.item,cls.t,cls.items,cls.batch)
        cls.h=HedonicMapping(cls.d.population,()); cls.j=JarMapping(cls.d.population,())
        cls.r=reconcile_mapping(cls.t,cls.h,cls.j,cls.d)
        cls.index=cls.d.population.identity.source_index

    def run_reconcile(self,d=None,**kwargs):
        return reconcile_mapping(self.t,self.h,self.j,self.d if d is None else d,**kwargs)

    def numeric(self): return next(r for r in self.r.catalog.records if r.destination.metric is Metric.PERCENTAGE and r.destination.value_kind is ValueKind.NUMERIC and r.sources)

    def test_complete_coverage(self):
        self.assertEqual(self.r.catalog.destination_catalog,self.t.catalog)
        self.assertEqual(tuple(r.destination for r in self.r.catalog.records),self.t.catalog.records)
    def test_unapproved_unique(self):
        r=self.numeric(); self.assertEqual(r.status,MappingStatus.UNMATCHED);self.assertIn('UNIQUE_CANDIDATE_NOT_APPROVED',r.diagnostics)
    def test_ambiguity(self):
        r=self.numeric(); other=next(s for s in self.index.entries.values() if s.reference and s.key!=r.sources[0].key and s.key[1] is SourceKind.STATISTIC)
        self.assertEqual(_decision(r.destination,(r.sources[0],other.reference),()).status,MappingStatus.AMBIGUOUS)
    def test_no_physical_source(self):
        r=_decision(self.numeric().destination,(),());self.assertEqual(r.status,MappingStatus.UNMATCHED);self.assertIn('NO_PHYSICAL_SOURCE_CANDIDATE',r.diagnostics)
    def test_conflict_precedence(self):
        r=self.numeric();self.assertEqual(_decision(r.destination,r.sources,('JAR_TEMPLATE_HEADER_CONFLICT',)).status,MappingStatus.CONFLICT)
    def test_uncertain_title_not_confirmed_conflict(self):
        r=self.numeric();self.assertEqual(_decision(r.destination,r.sources,('HIDDEN_OR_UNCERTAIN_PROJECT_TITLE_CONFLICT',)).status,MappingStatus.UNMATCHED)
    def test_duplicate_rejected(self):
        r=self.numeric();
        with self.assertRaisesRegex(ValueError,'DUPLICATE_RECONCILIATION_SOURCE'): _decision(r.destination,r.sources*2,())
    def test_no_write_or_match(self):
        self.assertFalse(self.r.write_authorized); self.assertEqual(self.r.status,ValidationState.REVIEW_REQUIRED)
        self.assertTrue(all(not r.write_authorized and r.status is not MappingStatus.MATCHED for r in self.r.catalog.records))
    def test_exact_references(self):
        for r in self.r.catalog.records:
            for ref in r.sources: self.assertEqual(self.index.resolve(ref).reference,ref)
    def test_preserve_existing(self):
        self.assertTrue(all('EXISTING_VALUE_REPLACEMENT_APPROVAL_REQUIRED' in r.diagnostics for r in self.r.catalog.records if r.destination.value_kind is ValueKind.NUMERIC and r.destination.requires_replacement_approval))
    def test_omissions_preserved(self): self.assertEqual(self.r.response_omissions,self.d.omissions)
    def test_omission_tampering(self):
        with self.assertRaisesRegex(ValueError,'OMISSION_INVENTORY_CONFLICT'): self.run_reconcile(replace(self.d,omissions=()))
    def test_absent_slots_not_destinations(self):
        self.assertTrue(self.r.absent_slots); self.assertTrue(all(a.slot.record is None for a in self.r.absent_slots))
        self.assertEqual(len(self.r.significance.assessments),len(self.t.inventory.slots))
    def test_missing_stage_record(self):
        with self.assertRaisesRegex(ValueError,'STAGE_COVERAGE'): self.run_reconcile(replace(self.d,assessments=self.d.assessments[:-1]))
    def test_duplicate_stage_record(self):
        with self.assertRaisesRegex(ValueError,'STAGE_COVERAGE'): self.run_reconcile(replace(self.d,assessments=(*self.d.assessments,self.d.assessments[0])))
    def test_missing_group(self):
        a=self.d.assessments[0]
        with self.assertRaisesRegex(ValueError,'BASE_GROUP_COVERAGE'):self.run_reconcile(replace(self.d,assessments=(replace(a,groups=()),*self.d.assessments[1:])))
    def test_wrong_candidate(self):
        a=self.d.assessments[0];other=next(b for b in self.d.assessments if b.request.metric is not a.request.metric)
        with self.assertRaisesRegex(ValueError,'CANDIDATE_BINDING_CONFLICT'): self.run_reconcile(replace(self.d,assessments=(replace(a,groups=(replace(a.groups[0],candidates=other.groups[0].candidates),)),*self.d.assessments[1:])))
    def test_failed_unit_claim(self):
        r=self.numeric();ref=r.sources[0];claim=UnitClaim(self.t.manifest.sha256,r.destination.destination_id,ref,Unit.COUNT,Unit.COUNT,('synthetic contradiction',))
        result=self.run_reconcile(unit_claims=(claim,)); outcome=next(a for a in result.catalog.records if a.destination==r.destination)
        self.assertEqual(outcome.status,MappingStatus.CONFLICT)
    def test_repeatable_outcomes(self):
        result=self.run_reconcile(replace(self.d,assessments=tuple(reversed(self.d.assessments)),omissions=tuple(reversed(self.d.omissions))))
        self.assertEqual(result.catalog,self.r.catalog);self.assertEqual(result.response_omissions,self.r.response_omissions)
    def test_wrong_response_same_scope(self):
        a=next(a for a in self.d.assessments if a.request.metric is Metric.PERCENTAGE and a.request.response_label=='Preferred')
        other=next(b for b in self.d.assessments if b.request.metric is Metric.PERCENTAGE and b.request.response_label=='Not Preferred' and b.request.product_code==a.request.product_code)
        wrong=replace(a,groups=(replace(a.groups[0],candidates=other.groups[0].candidates),))
        with self.assertRaisesRegex(ValueError,'CANDIDATE_BINDING_CONFLICT'):
            self.run_reconcile(replace(self.d,assessments=tuple(wrong if b==a else b for b in self.d.assessments)))
    def test_removed_candidate_in_group(self):
        a=self.d.assessments[0];wrong=replace(a,groups=(replace(a.groups[0],candidates=()),))
        with self.assertRaisesRegex(ValueError,'CANDIDATE_BINDING_CONFLICT'):
            self.run_reconcile(replace(self.d,assessments=(wrong,*self.d.assessments[1:])))
