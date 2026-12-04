"""Integrated no-write mapping, shared population and fail-closed boundaries."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from app.skills.topline_generation import mapping_engine as engine
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole
from app.skills.topline_generation.distribution_mapping import assess_distributions
from app.skills.topline_generation.hedonics_mapping import assess_hedonics
from app.skills.topline_generation.jar_mapping import assess_jar
from app.skills.topline_generation.mapping_reconciliation import reconcile_mapping
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from test_topline_generation_distribution_mapping import panel, template

class MappingEngineTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup); root=Path(tmp.name)
        cls.panels=(panel(root/'p.xlsx'),); cls.item=template(root/'t.xlsx')
        cls.t=parse_template(cls.item); cls.b=parse_panels(cls.panels)
        cls.result=engine.map_parsed(cls.item,cls.panels,cls.t,cls.b)
        if cls.result.result is None: raise AssertionError(cls.result.stages)

    def run_parsed(self): return engine.map_parsed(self.item,self.panels,self.t,self.b)
    def assert_failed(self,r,stage):
        self.assertIs(r.execution_status,ValidationState.FAILED)
        self.assertIsNone(r.result); self.assertIsNone(r.decision_digest)
        self.assertFalse(r.fingerprint_verified); self.assertFalse(r.write_authorized)
        self.assertEqual(r.stages[-1].name,stage)
        self.assertIs(r.stages[-1].status,ValidationState.FAILED)

    def test_success(self):
        self.assertIs(self.result.execution_status,ValidationState.PASS)
        self.assertIs(self.result.reporting_status,ValidationState.REVIEW_REQUIRED)
        self.assertTrue(self.result.fingerprint_verified)
        self.assertFalse(self.result.write_authorized)
        self.assertEqual(len(self.result.stages),10)
    def test_legacy_equivalence(self):
        args=(self.item,self.t,self.panels,self.b)
        baseline=reconcile_mapping(self.t,assess_hedonics(*args),assess_jar(*args),assess_distributions(*args))
        self.assertEqual(self.result.result,baseline)
    def test_shared_population(self):
        r=self.result.result
        assert r is not None
        self.assertIs(r.hedonics.population,r.jar.population)
        self.assertIs(r.jar.population,r.distributions.population)
    def test_population_invoked_once(self):
        with patch.object(engine,'assess_population_equivalence',wraps=engine.assess_population_equivalence) as fn:
            r=self.run_parsed()
            self.assertIs(r.execution_status,ValidationState.PASS); fn.assert_called_once()
    def test_full_entry(self):
        with patch.object(engine,'parse_template',wraps=engine.parse_template) as t, patch.object(engine,'parse_panels',wraps=engine.parse_panels) as b:
            r=engine.map_workbooks(self.item,self.panels)
            self.assertEqual(r.decision_digest,self.result.decision_digest); t.assert_called_once(); b.assert_called_once()
    def test_parsed_entry_does_not_reparse(self):
        with patch.object(engine,'parse_template',side_effect=AssertionError),patch.object(engine,'parse_panels',side_effect=AssertionError):
            self.assertIs(self.run_parsed().execution_status,ValidationState.PASS)
    def test_empty_inputs(self): self.assert_failed(engine.map_workbooks(self.item,()),'input_validation')
    def test_duplicate_paths(self): self.assert_failed(engine.map_workbooks(self.item,self.panels*2),'input_validation')
    def test_wrong_role(self): self.assert_failed(engine.map_workbooks(self.panels[0],self.panels),'input_validation')
    def test_wrong_panel_role(self): self.assert_failed(engine.map_workbooks(self.item,(self.item,)),'input_validation')
    def test_missing_template(self): self.assert_failed(engine.map_workbooks(WorkbookInput(self.item.path.with_name('missing.xlsx'),InputRole.TEMPLATE),self.panels),'template_extraction')
    def test_failed_batch(self): self.assert_failed(engine.map_parsed(self.item,self.panels,self.t,replace(self.b,extraction_status=ValidationState.FAILED)),'panel_extraction')
    def test_failed_template(self): self.assert_failed(engine.map_parsed(self.item,self.panels,replace(self.t,fingerprint_verified=False),self.b),'template_extraction')
    def test_population_failure_redacted(self):
        with patch.object(engine,'assess_population_equivalence',side_effect=ValueError('private data')):
            r=self.run_parsed();self.assert_failed(r,'shared_population');self.assertNotIn('private data',repr(r))
    def test_reconciliation_failure(self):
        with patch.object(engine,'reconcile_mapping',side_effect=ValueError): self.assert_failed(self.run_parsed(),'reconciliation')
    def test_final_fingerprint_failure(self):
        with patch.object(engine,'verify_fingerprint',side_effect=ValueError): self.assert_failed(self.run_parsed(),'fingerprint_verification')
    def test_repeatability(self): self.assertEqual(self.run_parsed().decision_digest,self.result.decision_digest)
    def test_original_files_unchanged(self):
        before=tuple(p.path.read_bytes() for p in (self.item,*self.panels))
        self.run_parsed()
        self.assertEqual(before,tuple(p.path.read_bytes() for p in (self.item,*self.panels)))
