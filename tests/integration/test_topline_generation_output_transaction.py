"""Synthetic-only publication tests; no research approvals or production routing."""
from dataclasses import replace
from hashlib import sha256
import hmac
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from openpyxl import load_workbook
from app.skills.topline_generation.execution_authorization import ReplayLedger
from app.skills.topline_generation.output_transaction import (PublicationPermit, publication_message,
    _publish_synthetic_preview, _path_binding, _output_target)
from app.skills.topline_generation.population_plan import build_population_plan
from app.skills.topline_generation.significance_population import _stage_mixed_preview
import test_topline_generation_significance_population as mixed
import test_topline_generation_execution_authorization as auth

KEY=b'synthetic publication key only!!'*2

class PublicationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=mixed.MixedTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        for name in ('item','panels','execution','batch','keys','grant'):setattr(cls,name,getattr(f,name))
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup);r=Path(t.name).resolve()
        self.root=r/'outputs';self.root.mkdir();self.ledger=ReplayLedger.initialize(r/'ledger.sqlite')
        self.filename='synthetic-preview.xlsx';self.target=self.root/self.filename
        self.kw=dict(trusted_reviewer_keys=self.keys,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='marker-job',output_intent_id='output',ledger=self.ledger,now=auth.NOW)
        self.plan=build_population_plan(self.item,self.panels,self.execution,(self.batch,),auth.FILL,self.grant,**self.kw)
        self.stage=_stage_mixed_preview(self.item.path.read_bytes(),self.execution,self.plan,self.plan.digest)
        self.permit=self.sign(PublicationPermit('publisher',self.grant.grant_id,'actor','marker-job',self.plan.digest,_path_binding(self.target),self.stage.staged_sha256,auth.NOW-1,auth.NOW+60,'0'*64))
    def sign(self,p,key=KEY):return replace(p,signature=hmac.new(key,publication_message(p),'sha256').hexdigest())
    def publish(self,permit=None,plan=None,**kw):
        args=dict(self.kw,output_root=self.root,filename=self.filename,trusted_publication_keys={'publisher':KEY});args.update(kw)
        return _publish_synthetic_preview(self.item,self.panels,self.execution,self.plan if plan is None else plan,self.permit if permit is None else permit,**args)
    def empty(self):self.assertEqual(list(self.root.iterdir()),[])
    def test_mixed_publication(self):
        before=tuple(i.path.read_bytes() for i in (self.item,*self.panels));receipt=self.publish()
        self.assertEqual(receipt.path,self.target);self.assertEqual(receipt.modifications,3);self.assertFalse(receipt.reporting_ready);self.assertFalse(receipt.cleanup_pending)
        self.assertEqual(self.target.read_bytes(),self.stage.staged_bytes);self.assertEqual(sha256(self.target.read_bytes()).hexdigest(),receipt.staged_sha256)
        self.assertEqual(before,tuple(i.path.read_bytes() for i in (self.item,*self.panels)))
        w=load_workbook(BytesIO(self.target.read_bytes()));self.addCleanup(w.close)
        for r in self.stage.marker_records:self.assertEqual(w[r.worksheet][r.coordinate].value,r.stored)
    def test_no_grant(self):
        with self.assertRaisesRegex(ValueError,'VERIFIED_SCOPE_REQUIRED'):self.publish(plan=replace(self.plan,grant=None))
        self.empty()
    def test_signature(self):
        with self.assertRaisesRegex(ValueError,'SIGNATURE_INVALID'):self.publish(replace(self.permit,signature='0'*64))
        self.empty()
    def test_wrong_path(self):
        with self.assertRaisesRegex(ValueError,'BINDING_CONFLICT'):self.publish(filename='other.xlsx')
        self.empty()
    def test_wrong_plan(self):
        with self.assertRaisesRegex(ValueError,'BINDING_CONFLICT'):self.publish(self.sign(replace(self.permit,plan_digest='0'*64)))
        self.empty()
    def test_wrong_stage(self):
        with self.assertRaisesRegex(ValueError,'STAGE_CONFLICT'):self.publish(self.sign(replace(self.permit,staged_sha256='0'*64)))
        self.empty()
    def test_wrong_actor(self):
        with self.assertRaisesRegex(ValueError,'CONTEXT_CONFLICT'):self.publish(actor_id='other')
        self.empty()
    def test_expiry(self):
        with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.publish(self.sign(replace(self.permit,issued_at=auth.NOW-2,expires_at=auth.NOW)))
        self.empty()
    def test_key_separation(self):
        with self.assertRaisesRegex(ValueError,'SIGNATURE_INVALID'):self.publish(self.sign(self.permit,auth.ISSUER),trusted_publication_keys={'publisher':auth.ISSUER})
        self.empty()
    def test_existing_output(self):
        self.target.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):self.publish()
        self.assertEqual(self.target.read_bytes(),b'keep')
    def test_case_alias(self):
        (self.root/self.filename.upper()).write_bytes(b'keep')
        with self.assertRaises(FileExistsError):self.publish()
    def test_traversal_and_reserved_names(self):
        for name in ('../x.xlsx','x/y.xlsx','CON.xlsx','LPT1.xlsx','x.xlsx:stream','x.xlsx.','x.xlsm','a b.xlsx'):
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'FILENAME_INVALID'):self.publish(filename=name)
        self.empty()
    def test_input_root(self):
        with self.assertRaisesRegex(ValueError,'ISOLATION_REQUIRED'):self.publish(output_root=self.item.path.parent.resolve())
    def test_missing_directory(self):
        with self.assertRaises(FileNotFoundError):self.publish(output_root=self.root/'missing')
        self.empty()
    def test_replay_after_success(self):
        self.publish();self.target.unlink()
        with self.assertRaisesRegex(ValueError,'GRANT_REPLAY'):self.publish(ledger=ReplayLedger(self.ledger.path))
        self.empty()
    def test_failure_before_reservation(self):
        with patch('app.skills.topline_generation.output_transaction.os.fsync',side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):self.publish()
        self.empty();self.publish()
    def test_failure_after_reservation(self):
        with patch('app.skills.topline_generation.output_transaction.os.link',side_effect=OSError('link unavailable')):
            with self.assertRaises(OSError):self.publish()
        self.empty()
        with self.assertRaisesRegex(ValueError,'GRANT_REPLAY'):self.publish()
    def test_racing_collision(self):
        def collide(a,b):b.write_bytes(b'other publisher');raise FileExistsError('race')
        with patch('app.skills.topline_generation.output_transaction.os.link',side_effect=collide):
            with self.assertRaises(FileExistsError):self.publish()
        self.assertEqual(self.target.read_bytes(),b'other publisher');self.assertEqual(list(self.root.iterdir()),[self.target])
    def test_concurrent_reservation(self):
        def attempt():
            try:self.publish();return True
            except (ValueError,FileExistsError):return False
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:attempt(),range(2)))
        self.assertEqual(sum(results),1);self.assertEqual(list(self.root.iterdir()),[self.target]);self.assertEqual(self.target.read_bytes(),self.stage.staged_bytes)
    def test_reparse_root(self):
        alias=self.root.parent/'alias'
        try:alias.symlink_to(self.root,target_is_directory=True)
        except (OSError,NotImplementedError):self.skipTest('Symlink creation not permitted')
        with self.assertRaisesRegex(ValueError,'REPARSE_POINT'):self.publish(output_root=alias)
        self.empty()

class NumericalPublicationTests(TestCase):
    def test_numeric_refresh_publication(self):
        f=auth.ExecutionAuthorizationTests;f.setUpClass();self.addCleanup(f.doClassCleanups)
        t=TemporaryDirectory();self.addCleanup(t.cleanup);r=Path(t.name).resolve();root=r/'outputs';root.mkdir()
        ledger=ReplayLedger.initialize(r/'ledger.sqlite');target=root/'numeric-preview.xlsx'
        kw=dict(trusted_reviewer_keys=f.reviewers,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='job-1',output_intent_id='output-intent-1',ledger=ledger,now=auth.NOW)
        p=build_population_plan(f.item,f.panels,f.execution,(f.batch,),auth.REFRESH,f.refresh_grant,**kw)
        from app.skills.topline_generation.numerical_population import _stage_numeric_preview
        stage=_stage_numeric_preview(f.item.path.read_bytes(),f.execution,p,p.digest)
        permit=PublicationPermit('publisher',f.refresh_grant.grant_id,'actor','job-1',p.digest,_path_binding(target),stage.staged_sha256,auth.NOW-1,auth.NOW+60,'0'*64)
        permit=replace(permit,signature=hmac.new(KEY,publication_message(permit),'sha256').hexdigest())
        receipt=_publish_synthetic_preview(f.item,f.panels,f.execution,p,permit,output_root=root,filename=target.name,trusted_publication_keys={'publisher':KEY},**kw)
        self.assertEqual(receipt.modifications,2);self.assertEqual(target.read_bytes(),stage.staged_bytes)
        w=load_workbook(BytesIO(target.read_bytes()));self.addCleanup(w.close);self.assertEqual(w['Report 1']['C11'].value,31.25);self.assertEqual(w['Report 1']['D11'].value,41.25)
