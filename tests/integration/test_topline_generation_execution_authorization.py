"""TG-06.3 authorization scope and single-use reservation integration tests."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
import hmac
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from openpyxl import load_workbook
from app.skills.topline_generation.contracts import Metric, Unit, ValidationState
from app.skills.topline_generation.destination_contracts import CellState
from app.skills.topline_generation.destination_protection import ProcessingMode
from app.skills.topline_generation.execution_authorization import (AuthorizationState, ExecutionGrant,
    ReplayLedger, assess_execution_authorization, grant_message, prepare_execution_scope)
from app.skills.topline_generation.mapping_engine import MappingClaims, map_workbooks
from app.skills.topline_generation.numerical_resolution import UnitClaim
import test_topline_generation_equivalence_resolution as fixtures

# Public synthetic issuer key, distinct from public synthetic reviewer key.
ISSUER=b'synthetic execution authority fixture only'
NOW=fixtures.NOW
FILL=ProcessingMode.FILL_BLANKS
REFRESH=ProcessingMode.REFRESH_VALUES
PASS=ValidationState.PASS


def sign(grant,key=ISSUER):
    return replace(grant,signature=hmac.new(key,grant_message(grant),'sha256').hexdigest())


class ExecutionAuthorizationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup);root=Path(tmp.name)
        cls.item=fixtures.template(root/'t.xlsx');cls.panels=(fixtures.panel(root/'p.xlsx'),)
        w=load_workbook(cls.item.path);w.worksheets[0]['C11']=None;w.save(cls.item.path);w.close()
        initial=map_workbooks(cls.item,cls.panels);r=initial.result;assert r is not None
        units=tuple(UnitClaim(n.destination.workbook_sha256,n.destination.destination_id,n.source,Unit.PERCENT,Unit.PERCENT,('synthetic unit evidence',)) for n in r.numerical if n.destination.metric is Metric.PERCENTAGE)
        cls.execution=map_workbooks(cls.item,cls.panels,MappingClaims(units=units));r=cls.execution.result;assert r is not None
        ns=[n for n in r.numerical if n.destination.metric is Metric.PERCENTAGE and n.compatibility is PASS]
        # Canonical destination IDs include the workbook fingerprint; their sort
        # order can change when a fresh synthetic XLSX is saved. Select by
        # physical coordinates, not the first occupied candidate (which may
        # already equal the source, particularly zero-valued percentages).
        def exact_candidate(coordinate):
            matches=[n for n in ns if n.destination.cell.location.worksheet=='Report 1'
                and n.destination.cell.location.coordinate==coordinate]
            if len(matches)!=1:
                raise AssertionError(f'Expected one synthetic candidate for {coordinate}')
            return matches[0]
        blank=exact_candidate('C11'); occupied=exact_candidate('D11')
        if (blank.destination.cell.state is not CellState.BLANK or blank.preview!=Decimal('31.25')
                or occupied.destination.cell.state is not CellState.NUMBER
                or occupied.destination.cell.number!=Decimal('0') or occupied.preview!=Decimal('41.25')):
            raise AssertionError('Synthetic fill/replacement preconditions changed')
        cls.blank=fixtures.selection(cls.execution,blank.destination.destination_id,blank.source)
        cls.occupied=fixtures.selection(cls.execution,occupied.destination.destination_id,occupied.source)
        cls.batch=fixtures.make_batch(cls.execution,(cls.blank,cls.occupied));cls.reviewers={'synthetic-reviewer':fixtures.KEY}
        cls.fill_scope=prepare_execution_scope(cls.item,cls.panels,cls.execution,(cls.batch,),FILL,(cls.blank.destination_id,),trusted_reviewer_keys=cls.reviewers,now=NOW)
        cls.refresh_scope=prepare_execution_scope(cls.item,cls.panels,cls.execution,(cls.batch,),REFRESH,(cls.blank.destination_id,cls.occupied.destination_id),trusted_reviewer_keys=cls.reviewers,now=NOW)
        cls.fill_grant=sign(ExecutionGrant('grant-1','issuer','actor','job-1','output-intent-1',NOW-1,NOW+120,cls.fill_scope,'0'*64))
        cls.refresh_grant=sign(replace(cls.fill_grant,scope=cls.refresh_scope))

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.ledger=ReplayLedger.initialize(Path(tmp.name)/'ledger.sqlite')

    def assess(self,grant=None,mode=FILL,**kw):
        args=dict(trusted_reviewer_keys=self.reviewers,trusted_issuer_keys={'issuer':ISSUER},actor_id='actor',job_id='job-1',output_intent_id='output-intent-1',ledger=self.ledger,now=NOW)
        args.update(kw)
        batches=args.pop('batches',(self.batch,));item=args.pop('item',self.item);panels=args.pop('panels',self.panels)
        return assess_execution_authorization(item,panels,self.execution,batches,mode,grant,**args)

    def test_default_no_grant(self):
        out=assess_execution_authorization(self.item,self.panels,self.execution)
        self.assertIs(out.state,AuthorizationState.NO_GRANT);self.assertFalse(out.write_authorized);self.assertEqual(out.verified_scope_count,0)
        self.assertIs(out.policy.mode,ProcessingMode.VALIDATE_ONLY)
    def test_approved_statistic_is_not_grant(self):
        out=self.assess();self.assertEqual(len(out.resolution.approvals),2);self.assertEqual(out.verified_scope_count,0);self.assertFalse(out.write_authorized)
    def test_verified_scope_exact_subset(self):
        out=self.assess(self.fill_grant);self.assertIs(out.state,AuthorizationState.VERIFIED_SCOPE);self.assertEqual(out.verified_scope_count,1);self.assertFalse(out.write_authorized)
        self.assertEqual(out.grant.scope.operations[0].destination_id,self.blank.destination_id)
    def test_refresh_requires_explicit_replacement(self):
        out=self.assess(self.refresh_grant,REFRESH);self.assertEqual(out.verified_scope_count,2)
        self.assertEqual({o.destination_id:o.replace_existing for o in out.grant.scope.operations},{self.blank.destination_id:False,self.occupied.destination_id:True})
    def test_fill_blocks_occupied_even_approved(self):
        with self.assertRaisesRegex(ValueError,'EXECUTION_POLICY_BLOCKED'):
            prepare_execution_scope(self.item,self.panels,self.execution,(self.batch,),FILL,(self.occupied.destination_id,),trusted_reviewer_keys=self.reviewers,now=NOW)
    def test_no_statistical_approval(self):
        with self.assertRaisesRegex(ValueError,'STATISTICAL_APPROVAL_REQUIRED'):self.assess(self.fill_grant,batches=())
    def test_wrong_mode(self):
        with self.assertRaisesRegex(ValueError,'EXECUTION_MODE_CONFLICT'):self.assess(self.fill_grant,REFRESH)
    def test_validate_only_rejects_grant(self):
        with self.assertRaisesRegex(ValueError,'EXECUTION_MODE_CONFLICT'):self.assess(self.fill_grant,ProcessingMode.VALIDATE_ONLY)
    def test_invalid_mode(self):
        with self.assertRaisesRegex(ValueError,'EXPLICIT_PROCESSING_MODE_REQUIRED'):self.assess(mode='FILL_BLANKS')
    def test_signature_tamper(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.assess(replace(self.fill_grant,signature='0'*64))
    def test_unknown_issuer(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.assess(self.fill_grant,trusted_issuer_keys={})
    def test_same_reviewer_key_rejected(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.assess(sign(self.fill_grant,fixtures.KEY),trusted_issuer_keys={'issuer':fixtures.KEY})
    def test_expired(self):
        with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.assess(self.fill_grant,now=self.fill_grant.expires_at)
    def test_future(self):
        with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.assess(self.fill_grant,now=self.fill_grant.issued_at-1)
    def test_actor_job_output_binding(self):
        for key in ('actor_id','job_id','output_intent_id'):
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'EXECUTION_CONTEXT_CONFLICT'):self.assess(self.fill_grant,**{key:'other'})
    def test_signed_stale_input_binding(self):
        for key,val in (('template_sha256','0'*64),('panel_sha256',('0'*64,)),('mapping_digest','0'*64),('resolution_digest','0'*64)):
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'SCOPE_BINDING_CONFLICT'):self.assess(sign(replace(self.fill_grant,scope=replace(self.fill_scope,**{key:val}))))
    def test_signed_tampered_operation(self):
        for key in ('approval_digest','evidence_digest','snapshot_digest','proposed_value_digest'):
            op=replace(self.fill_scope.operations[0],**{key:'0'*64})
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'SCOPE_BINDING_CONFLICT'):self.assess(sign(replace(self.fill_grant,scope=replace(self.fill_scope,operations=(op,)))))
    def test_signed_replacement_flag_removed(self):
        ops=tuple(replace(o,replace_existing=False) for o in self.refresh_scope.operations)
        with self.assertRaisesRegex(ValueError,'SCOPE_BINDING_CONFLICT'):self.assess(sign(replace(self.refresh_grant,scope=replace(self.refresh_scope,operations=ops))),REFRESH)
    def test_changed_approval_batch(self):
        b=fixtures.make_batch(self.execution,(self.blank,self.occupied),'new-review-id')
        with self.assertRaisesRegex(ValueError,'SCOPE_BINDING_CONFLICT'):self.assess(self.fill_grant,batches=(b,))
    def test_expired_statistical_approval(self):
        b=fixtures.signed(replace(self.batch,issued_at=NOW-2,expires_at=NOW))
        with self.assertRaisesRegex(ValueError,'APPROVAL_NOT_CURRENT'):self.assess(self.fill_grant,batches=(b,))
    def test_scope_requires_unique_destinations(self):
        with self.assertRaisesRegex(ValueError,'EXPLICIT_SCOPE_REQUIRED'):
            prepare_execution_scope(self.item,self.panels,self.execution,(self.batch,),FILL,(self.blank.destination_id,)*2,trusted_reviewer_keys=self.reviewers,now=NOW)
    def test_ledger_required(self):
        with self.assertRaisesRegex(ValueError,'REPLAY_LEDGER_REQUIRED'):self.assess(self.fill_grant,ledger=None)
    def test_missing_ledger_not_recreated(self):
        self.ledger.path.unlink()
        with self.assertRaisesRegex(ValueError,'REPLAY_LEDGER_UNAVAILABLE'):self.assess(self.fill_grant)
        self.assertFalse(self.ledger.path.exists())
    def test_reservation_requires_grant(self):
        with self.assertRaisesRegex(ValueError,'EXECUTION_GRANT_REQUIRED'):self.assess(reserve=True)
    def test_read_only_verification_does_not_consume(self):
        self.assertEqual(self.assess(self.fill_grant),self.assess(self.fill_grant))
        out=self.assess(self.fill_grant,reserve=True);self.assertIs(out.state,AuthorizationState.RESERVED_SCOPE);self.assertFalse(out.write_authorized)
    def test_durable_replay_after_reopen(self):
        self.assess(self.fill_grant,reserve=True)
        with self.assertRaisesRegex(ValueError,'EXECUTION_GRANT_REPLAY'):self.assess(self.fill_grant,ledger=ReplayLedger(self.ledger.path),reserve=True)
    def test_new_grant_same_job_rejected(self):
        self.assess(self.fill_grant,reserve=True)
        with self.assertRaisesRegex(ValueError,'EXECUTION_GRANT_REPLAY'):self.assess(sign(replace(self.fill_grant,grant_id='new-grant')))
    def test_same_grant_new_job_rejected(self):
        self.assess(self.fill_grant,reserve=True)
        with self.assertRaisesRegex(ValueError,'EXECUTION_GRANT_REPLAY'):self.assess(sign(replace(self.fill_grant,job_id='other-job')),job_id='other-job')
    def test_concurrent_reservation_exactly_one(self):
        def reserve():
            try:return self.assess(self.fill_grant,reserve=True).state.value
            except ValueError as e:return str(e)
        with ThreadPoolExecutor(max_workers=2) as pool: outcomes=list(pool.map(lambda _:reserve(),range(2)))
        self.assertCountEqual(outcomes,['RESERVED_SCOPE','EXECUTION_GRANT_REPLAY'])
    def test_failed_verification_does_not_consume(self):
        with self.assertRaises(ValueError):self.assess(self.fill_grant,batches=(),reserve=True)
        self.assertIs(self.assess(self.fill_grant,reserve=True).state,AuthorizationState.RESERVED_SCOPE)
    def test_changed_workbook_rejected(self):
        with TemporaryDirectory() as tmp:
            other=fixtures.template(Path(tmp)/'changed.xlsx',False)
            with self.assertRaises(ValueError):self.assess(self.fill_grant,item=other)
    def test_no_workbook_writes(self):
        before=tuple(p.path.read_bytes() for p in (self.item,*self.panels));self.assess(self.fill_grant,reserve=True)
        self.assertEqual(before,tuple(p.path.read_bytes() for p in (self.item,*self.panels)))
    def test_ledger_initialization_not_overwrite(self):
        with self.assertRaises(FileExistsError):ReplayLedger.initialize(self.ledger.path)
    def test_corrupt_ledger_fails_closed(self):
        self.ledger.path.write_bytes(b'not a database')
        with self.assertRaisesRegex(ValueError,'REPLAY_LEDGER_UNAVAILABLE'):self.assess(self.fill_grant,reserve=True)
    def test_expiration_at_reservation_boundary(self):
        with patch('app.skills.topline_generation.execution_authorization._clock',side_effect=[NOW,NOW,NOW,self.fill_grant.expires_at]):
            with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.assess(self.fill_grant,reserve=True)
        self.assertIs(self.assess(self.fill_grant,reserve=True).state,AuthorizationState.RESERVED_SCOPE)
    def test_final_expiration_recheck(self):
        with patch('app.skills.topline_generation.execution_authorization._clock',side_effect=[NOW,NOW,self.fill_grant.expires_at]):
            with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.assess(self.fill_grant,reserve=True)
        self.assertIs(self.assess(self.fill_grant,reserve=True).state,AuthorizationState.RESERVED_SCOPE)


class MarkerScopeTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=fixtures.MarkerResolutionTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        cls.item=f.item;cls.panels=f.panels;cls.execution=f.execution;cls.numeric=f.numeric;cls.marker=f.marker
        cls.batch=fixtures.make_batch(cls.execution,(*cls.numeric,cls.marker));cls.keys={'synthetic-reviewer':fixtures.KEY}
    def scope(self,ids):
        return prepare_execution_scope(self.item,self.panels,self.execution,(self.batch,),FILL,ids,trusted_reviewer_keys=self.keys,now=NOW)
    def test_marker_needs_scope_of_both_parents(self):
        for ids in ((self.marker.destination_id,),(self.numeric[0].destination_id,self.marker.destination_id)):
            with self.assertRaisesRegex(ValueError,'MARKER_NUMERICAL_SCOPE_REQUIRED'):self.scope(ids)
    def test_marker_and_parents_verified(self):
        scope=self.scope(tuple(s.destination_id for s in (*self.numeric,self.marker)))
        self.assertEqual(len(scope.operations),3)
        grant=sign(ExecutionGrant('marker-grant','issuer','actor','marker-job','output',NOW-1,NOW+60,scope,'0'*64))
        with TemporaryDirectory() as tmp:
            ledger=ReplayLedger.initialize(Path(tmp)/'ledger.sqlite')
            out=assess_execution_authorization(self.item,self.panels,self.execution,(self.batch,),FILL,grant,
                trusted_reviewer_keys=self.keys,trusted_issuer_keys={'issuer':ISSUER},actor_id='actor',job_id='marker-job',output_intent_id='output',ledger=ledger,now=NOW)
            self.assertEqual(out.verified_scope_count,3);self.assertFalse(out.write_authorized)
