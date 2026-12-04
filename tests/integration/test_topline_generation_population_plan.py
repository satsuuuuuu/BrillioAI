"""Synthetic read-only population plan integration tests."""
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.destination_contracts import CellState
from app.skills.topline_generation.destination_protection import ProcessingMode
from app.skills.topline_generation.equivalence_resolution import _digest
from app.skills.topline_generation.execution_authorization import (AuthorizationState, ExecutionGrant, ReplayLedger,
    assess_execution_authorization, prepare_execution_scope)
from app.skills.topline_generation.population_plan import PlanAction, build_population_plan
import test_topline_generation_execution_authorization as auth


class PlanTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=auth.ExecutionAuthorizationTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        for name in ('item','panels','execution','blank','occupied','batch','reviewers','fill_grant','refresh_grant'):
            setattr(cls,name,getattr(f,name))

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.ledger=ReplayLedger.initialize(Path(tmp.name)/'ledger.sqlite')

    def plan(self,mode=auth.FILL,grant=None,**kw):
        args=dict(trusted_reviewer_keys=self.reviewers,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='job-1',output_intent_id='output-intent-1',ledger=self.ledger,now=auth.NOW)
        args.update(kw);batches=args.pop('batches',(self.batch,));item=args.pop('item',self.item)
        return build_population_plan(item,self.panels,self.execution,batches,mode,grant,**args)

    def entry(self,p,s):return next(e for e in p.entries if e.destination_id==s.destination_id)
    def test_default_inspect(self):
        p=build_population_plan(self.item,self.panels,self.execution)
        self.assertEqual({e.action for e in p.entries},{PlanAction.INSPECT_ONLY});self.assertTrue(all(e.proposed_value is None for e in p.entries));self.assertFalse(p.write_authorized)
    def test_exact_coverage(self):
        p=self.plan();r=self.execution.result
        self.assertEqual({e.destination_id for e in p.entries},{m.destination.destination_id for m in r.catalog.records})
        self.assertEqual(len(p.entries),len(r.catalog.records));self.assertEqual(tuple(e.destination_id for e in p.entries),tuple(sorted(e.destination_id for e in p.entries)))
    def test_no_grant_approved_preview(self):
        e=self.entry(self.plan(),self.blank);self.assertIs(e.action,PlanAction.SCOPE_REQUIRED);self.assertIsInstance(e.proposed_value,Decimal);self.assertIsNone(e.operation)
    def test_no_approval_no_value(self):
        p=self.plan(batches=());self.assertTrue(all(e.proposed_value is None and e.approval is None for e in p.entries));self.assertEqual(p.proposed_change_count,0)
    def test_preserve_occupied_fill(self):
        e=self.entry(self.plan(grant=self.fill_grant),self.occupied);self.assertIs(e.action,PlanAction.PRESERVE);self.assertIsNone(e.operation)
    def test_exact_grant_fill(self):
        p=self.plan(grant=self.fill_grant);e=self.entry(p,self.blank);self.assertIs(e.action,PlanAction.PROPOSED_FILL);self.assertEqual(p.proposed_change_count,1);self.assertEqual(e.operation,self.fill_grant.scope.operations[0]);self.assertIs(e.destination.cell.state,CellState.BLANK)
        self.assertEqual(e.approval.selection.source,e.operation.source);self.assertIn(e.operation.source,e.candidates);self.assertFalse(e.write_authorized)
    def test_refresh_plan(self):
        p=self.plan(auth.REFRESH,self.refresh_grant);e=self.entry(p,self.occupied)
        expected=PlanAction.NO_CHANGE if e.destination.cell.number==e.proposed_value else PlanAction.PROPOSED_REPLACEMENT
        self.assertIs(e.action,expected);self.assertTrue(e.operation.replace_existing);self.assertIs(p.authorization_state,AuthorizationState.VERIFIED_SCOPE);self.assertFalse(p.write_authorized)
    def test_unscoped_refresh_approval(self):
        p=self.plan(auth.REFRESH);self.assertIs(self.entry(p,self.occupied).action,PlanAction.SCOPE_REQUIRED)
    def test_retained_omissions(self):
        p=self.plan(grant=self.fill_grant);r=self.execution.result
        self.assertEqual(p.response_omissions,r.response_omissions);self.assertEqual(p.absent_slots,r.absent_slots);self.assertEqual(p.ambiguous_slots,r.ambiguous_slots);self.assertIn('RESPONSE_OMISSION_APPROVAL_REQUIRED',p.diagnostics)
    def test_original_content(self):
        p=self.plan(grant=self.fill_grant);r=self.execution.result
        self.assertEqual({e.destination_id:e.destination for e in p.entries},{m.destination.destination_id:m.destination for m in r.catalog.records})
    def test_repeatability(self):
        a=self.plan(grant=self.fill_grant);b=self.plan(grant=self.fill_grant);self.assertEqual(a,b);self.assertEqual(a.digest,b.digest);self.assertEqual(len(a.digest),64)
    def test_digest_mode_binding(self):self.assertNotEqual(self.plan().digest,self.plan(auth.REFRESH).digest)
    def test_digest_scope_binding(self):self.assertNotEqual(self.plan().digest,self.plan(grant=self.fill_grant).digest)
    def test_digest_value_binding(self):
        p=self.plan(grant=self.fill_grant);entries=tuple(replace(e,proposed_value=Decimal('99')) if e.destination_id==self.blank.destination_id else e for e in p.entries)
        self.assertNotEqual(p.digest,replace(p,entries=entries).digest)
    def test_digest_original_token_binding(self):
        p=self.plan(grant=self.fill_grant);entries=tuple(replace(e,destination=replace(e.destination,cell=replace(e.destination.cell,number_format='0.000'))) if e.destination_id==self.blank.destination_id else e for e in p.entries)
        self.assertNotEqual(p.digest,replace(p,entries=entries).digest)
    def test_digest_omission_binding(self):
        p=self.plan();self.assertTrue(p.response_omissions);self.assertNotEqual(p.digest,replace(p,response_omissions=()).digest)
    def test_digest_output_intent_binding(self):
        a=self.plan(grant=self.fill_grant);g=auth.sign(replace(self.fill_grant,output_intent_id='new-output'))
        self.assertNotEqual(a.digest,self.plan(grant=g,output_intent_id='new-output').digest)
    def test_preview_does_not_consume(self):
        before=self.ledger.path.read_bytes();self.plan(grant=self.fill_grant);self.plan(grant=self.fill_grant);self.assertEqual(before,self.ledger.path.read_bytes())
        a=assess_execution_authorization(self.item,self.panels,self.execution,(self.batch,),auth.FILL,self.fill_grant,trusted_reviewer_keys=self.reviewers,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='job-1',output_intent_id='output-intent-1',ledger=self.ledger,now=auth.NOW,reserve=True)
        self.assertIs(a.state,AuthorizationState.RESERVED_SCOPE)
        with self.assertRaisesRegex(ValueError,'REPLAY'):self.plan(grant=self.fill_grant)
    def test_no_workbook_writes(self):
        before=tuple(p.path.read_bytes() for p in (self.item,*self.panels));self.plan(grant=self.fill_grant);self.assertEqual(before,tuple(p.path.read_bytes() for p in (self.item,*self.panels)))
    def test_tampered_grant(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.plan(grant=replace(self.fill_grant,signature='0'*64))
    def test_expired_grant(self):
        with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.plan(grant=self.fill_grant,now=self.fill_grant.expires_at)
    def test_expiry_during_preview(self):
        with patch('app.skills.topline_generation.population_plan._clock',return_value=self.fill_grant.expires_at):
            with self.assertRaisesRegex(ValueError,'PLAN_APPROVAL_NOT_CURRENT'):self.plan(grant=self.fill_grant)
    def test_mode_conflict(self):
        with self.assertRaisesRegex(ValueError,'EXECUTION_MODE_CONFLICT'):self.plan(auth.REFRESH,self.fill_grant)
    def test_no_ledger_without_grant(self):
        p=self.plan(ledger=None);self.assertIs(p.authorization_state,AuthorizationState.NO_GRANT)
    def test_no_permit_even_with_grant(self):
        p=self.plan(grant=self.fill_grant);self.assertIn('FINAL_PLAN_AUTHORIZATION_REQUIRED',p.diagnostics);self.assertIn('OUTPUT_PATH_BINDING_REQUIRED',p.diagnostics);self.assertIn('PRESERVATION_GATE_REQUIRED',p.diagnostics);self.assertIs(p.status,ValidationState.REVIEW_REQUIRED);self.assertFalse(p.write_authorized)

    def test_final_fingerprint_failure(self):
        with patch('app.skills.topline_generation.population_plan.verify_fingerprint',side_effect=ValueError('STALE_PREVIEW_INPUT')):
            with self.assertRaisesRegex(ValueError,'STALE_PREVIEW_INPUT'):self.plan(grant=self.fill_grant)

    def test_formula_destination_blocked(self):
        from openpyxl import load_workbook
        from app.skills.topline_generation.mapping_engine import map_workbooks
        with TemporaryDirectory() as tmp:
            item=auth.fixtures.template(Path(tmp)/'formula.xlsx')
            w=load_workbook(item.path);w.worksheets[0]['C11']='=1+2';w.save(item.path);w.close()
            exe=map_workbooks(item,self.panels)
            p=build_population_plan(item,self.panels,exe,mode=auth.REFRESH)
            e=next(e for e in p.entries if e.destination.cell.location.worksheet=='Report 1' and e.destination.cell.location.coordinate=='C11')
            self.assertIs(e.action,PlanAction.BLOCKED);self.assertIs(e.destination.cell.state,CellState.FORMULA);self.assertEqual(e.destination.cell.raw,'=1+2');self.assertIsNone(e.proposed_value)

    def test_numeric_noop_preserves_existing_token(self):
        from openpyxl import load_workbook
        from app.skills.topline_generation.mapping_engine import MappingClaims, map_workbooks
        from app.skills.topline_generation.numerical_resolution import UnitClaim
        from app.skills.topline_generation.contracts import Metric, Unit
        with TemporaryDirectory() as tmp:
            item=auth.fixtures.template(Path(tmp)/'same.xlsx')
            r=self.execution.result;assert r is not None
            n=next(n for n in r.numerical if n.destination.destination_id==self.blank.destination_id and n.source==self.blank.source)
            self.assertIsNotNone(n.preview)
            w=load_workbook(item.path);w[n.destination.cell.location.worksheet][n.destination.cell.location.coordinate]=n.preview;w.save(item.path);w.close()
            first=map_workbooks(item,self.panels);r=first.result;assert r is not None
            units=tuple(UnitClaim(n.destination.workbook_sha256,n.destination.destination_id,n.source,Unit.PERCENT,Unit.PERCENT,('synthetic unit evidence',)) for n in r.numerical if n.destination.metric is Metric.PERCENTAGE)
            exe=map_workbooks(item,self.panels,MappingClaims(units=units));r=exe.result;assert r is not None
            target=next(v for v in r.numerical if v.destination.cell.location.worksheet==n.destination.cell.location.worksheet and v.destination.cell.location.coordinate==n.destination.cell.location.coordinate and v.compatibility is auth.PASS)
            sel=auth.fixtures.selection(exe,target.destination.destination_id,target.source)
            batch=auth.fixtures.make_batch(exe,(sel,))
            scope=prepare_execution_scope(item,self.panels,exe,(batch,),auth.REFRESH,(sel.destination_id,),trusted_reviewer_keys=self.reviewers,now=auth.NOW)
            grant=auth.sign(replace(self.refresh_grant,scope=scope))
            p=build_population_plan(item,self.panels,exe,(batch,),auth.REFRESH,grant,trusted_reviewer_keys=self.reviewers,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='job-1',output_intent_id='output-intent-1',ledger=self.ledger,now=auth.NOW)
            e=self.entry(p,sel);self.assertIs(e.action,PlanAction.NO_CHANGE);self.assertEqual(e.destination.cell.number,e.proposed_value);self.assertEqual(p.proposed_change_count,0);self.assertIsNotNone(e.destination.cell.raw)


class MarkerPlanTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=auth.MarkerScopeTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        for name in ('item','panels','execution','numeric','marker','batch','keys'):setattr(cls,name,getattr(f,name))
    def test_marker_and_peer_previews(self):
        ids=tuple(s.destination_id for s in (*self.numeric,self.marker))
        scope=prepare_execution_scope(self.item,self.panels,self.execution,(self.batch,),auth.FILL,ids,trusted_reviewer_keys=self.keys,now=auth.NOW)
        grant=auth.sign(ExecutionGrant('marker-grant','issuer','actor','marker-job','output',auth.NOW-1,auth.NOW+60,scope,'0'*64))
        with TemporaryDirectory() as tmp:
            ledger=ReplayLedger.initialize(Path(tmp)/'ledger.sqlite')
            p=build_population_plan(self.item,self.panels,self.execution,(self.batch,),auth.FILL,grant,trusted_reviewer_keys=self.keys,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='marker-job',output_intent_id='output',ledger=ledger,now=auth.NOW)
        e=next(e for e in p.entries if e.destination_id==self.marker.destination_id)
        self.assertIs(e.action,PlanAction.PROPOSED_FILL);self.assertIsInstance(e.proposed_value,str);self.assertEqual(p.proposed_change_count,3);self.assertFalse(p.write_authorized)
        self.assertEqual({e.destination_id for e in p.entries if e.operation is not None},set(ids))
    def test_unapproved_marker_no_preview(self):
        p=build_population_plan(self.item,self.panels,self.execution,mode=auth.FILL)
        e=next(e for e in p.entries if e.destination_id==self.marker.destination_id);self.assertIsNone(e.proposed_value);self.assertIsNone(e.operation)
