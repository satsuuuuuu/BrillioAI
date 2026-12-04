"""Read-only audit tests using accepted synthetic publication fixtures."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from app.skills.topline_generation.population_audit import audit_preview,audit_publication,audit_manifest_bytes,_assemble
from app.skills.topline_generation.population_plan import PlanAction
from app.skills.topline_generation.destination_contracts import ValueKind
import test_topline_generation_output_transaction as pub
import test_topline_generation_execution_authorization as auth

class AuditTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=pub.PublicationTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        for name in ('item','panels','execution','batch','keys','grant'):setattr(cls,name,getattr(f,name))
    def setUp(self):pub.PublicationTests.setUp(self)
    sign=pub.PublicationTests.sign
    publish=pub.PublicationTests.publish
    def preview(self,grant=True):
        return audit_preview(self.item,self.panels,self.execution,(self.batch,),auth.FILL,self.grant if grant else None,**self.kw)
    def audit(self,receipt,permit=None,plan=None,**kw):
        args=dict(ledger=self.ledger,trusted_reviewer_keys=self.keys,trusted_issuer_keys={'issuer':auth.ISSUER},trusted_publication_keys={'publisher':pub.KEY});args.update(kw)
        return audit_publication(self.item,self.panels,self.execution,self.plan if plan is None else plan,self.permit if permit is None else permit,receipt,**args)
    def test_preview_complete(self):
        p,a=self.preview();self.assertEqual(p,self.plan);self.assertEqual(len(a.entries),len(p.entries));self.assertEqual(a.plan_digest,p.digest)
        self.assertEqual({e.destination_id for e in a.entries},{e.destination_id for e in p.entries});self.assertEqual(a.modification_count,0)
        self.assertFalse(any(e.stored_observed or e.stored is not None for e in a.entries));self.assertFalse(a.write_authorized);self.assertFalse(a.reporting_ready)
    def test_selected_lineage(self):
        _,a=self.preview();chosen=[e for e in a.entries if e.approval is not None];self.assertEqual(len(chosen),3)
        for e in chosen:self.assertEqual(e.selected_source.reference,e.approval.selection.source);self.assertIsNotNone(e.selected_evidence);self.assertIsNotNone(e.operation_digest)
        self.assertEqual(len([e for e in chosen if e.destination.value_kind is ValueKind.SIGNIFICANCE]),1)
    def test_ungranted_approval(self):
        _,a=self.preview(False);self.assertIsNone(a.grant_digest);self.assertEqual(sum(e.action is PlanAction.SCOPE_REQUIRED for e in a.entries),3)
        self.assertFalse(any(e.changed or e.stored_observed for e in a.entries))
    def test_repeatable_manifest(self):
        _,a=self.preview();_,b=self.preview();self.assertEqual(a,b);self.assertEqual(audit_manifest_bytes(a),audit_manifest_bytes(b));self.assertEqual(json.loads(audit_manifest_bytes(a))[1][1],a.digest)
    def test_no_secret_keys(self):
        _,a=self.preview();data=audit_manifest_bytes(a);self.assertNotIn(auth.ISSUER,data);self.assertNotIn(pub.KEY,data);self.assertNotIn(self.grant.signature.encode(),data);self.assertNotIn(self.batch.signature.encode(),data)
    def test_preview_does_not_consume(self):
        old=self.ledger.path.read_bytes();self.preview();self.assertEqual(old,self.ledger.path.read_bytes());self.publish()
    def test_published_mixed_evidence(self):
        receipt=self.publish();before=self.ledger.path.read_bytes();a=self.audit(receipt);self.assertEqual(a.modification_count,3);self.assertTrue(all(e.stored_observed for e in a.entries));self.assertEqual(a.publication.output_sha256,sha256(self.target.read_bytes()).hexdigest())
        records={r.destination_id:r for r in (*self.stage.numerical_records,*self.stage.marker_records)}
        for e in a.entries:
            if e.changed:self.assertEqual(e.stored,records[e.destination_id].stored);self.assertEqual(e.destination.cell.raw,records[e.destination_id].before)
            else:self.assertEqual(e.stored,e.destination.cell.raw)
        self.assertEqual(self.ledger.path.read_bytes(),before);self.assertEqual(a,self.audit(receipt))
    def test_omissions_preserved(self):
        p,a=self.preview();self.assertEqual((a.response_omissions,a.absent_slots,a.ambiguous_slots),(p.response_omissions,p.absent_slots,p.ambiguous_slots))
    def test_tampered_output(self):
        r=self.publish();self.target.write_bytes(b'wrong');
        with self.assertRaisesRegex(ValueError,'OUTPUT_CONTENT_CONFLICT'):self.audit(r)
    def test_forged_receipt(self):
        r=self.publish();
        for change in ({'modifications':4},{'staged_sha256':'0'*64},{'job_id':'other'},{'plan_digest':'0'*64}):
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'RECEIPT_CONFLICT'):self.audit(replace(r,**change))
    def test_missing_reservation(self):
        from app.skills.topline_generation.output_transaction import PublicationReceipt
        self.target.write_bytes(self.stage.staged_bytes);r=PublicationReceipt(self.target,self.plan.digest,self.stage.staged_sha256,self.grant.grant_id,self.grant.job_id,3,False)
        with self.assertRaisesRegex(ValueError,'RESERVATION_CONFLICT'):self.audit(r)
    def test_wrong_publication_key(self):
        r=self.publish();
        with self.assertRaisesRegex(ValueError,'SIGNATURE_INVALID'):self.audit(r,trusted_publication_keys={'publisher':b'z'*32})
    def test_wrong_grant_key(self):
        r=self.publish();
        with self.assertRaisesRegex(ValueError,'GRANT_SIGNATURE_INVALID'):self.audit(r,trusted_issuer_keys={'issuer':b'z'*32})
    def test_ledger_tamper(self):
        r=self.publish()
        with closing(sqlite3.connect(self.ledger.path)) as db,db:db.execute('UPDATE consumed SET grant_digest=?',('0'*64,))
        with self.assertRaisesRegex(ValueError,'RESERVATION_CONFLICT'):self.audit(r)
    def test_reservation_expired(self):
        r=self.publish()
        with closing(sqlite3.connect(self.ledger.path)) as db,db:db.execute('UPDATE consumed SET reserved_at=?',(self.permit.expires_at,))
        with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.audit(r)
    def test_missing_destination(self):
        with self.assertRaisesRegex(ValueError,'DESTINATION_COVERAGE_CONFLICT'):_assemble(self.execution,replace(self.plan,entries=self.plan.entries[:-1]))
    def test_duplicate_destination(self):
        with self.assertRaisesRegex(ValueError,'DESTINATION_CONFLICT'):_assemble(self.execution,replace(self.plan,entries=(*self.plan.entries,self.plan.entries[0])))
    def test_missing_omission_evidence(self):
        with self.assertRaisesRegex(ValueError,'MAPPING_CONFLICT'):_assemble(self.execution,replace(self.plan,absent_slots=(None,)))
    def test_output_missing(self):
        r=self.publish();self.target.unlink()
        with self.assertRaises(FileNotFoundError):self.audit(r)
    def test_modified_plan(self):
        r=self.publish();p=replace(self.plan,diagnostics=('changed',))
        with self.assertRaisesRegex(ValueError,'RECEIPT_CONFLICT'):self.audit(r,plan=p)

class NumericalAuditTests(TestCase):
    def test_numeric_refresh_audit(self):
        from tempfile import TemporaryDirectory
        import hmac
        from app.skills.topline_generation.execution_authorization import ReplayLedger
        from app.skills.topline_generation.numerical_population import _stage_numeric_preview
        from app.skills.topline_generation.output_transaction import PublicationPermit,publication_message,_path_binding,_publish_synthetic_preview
        f=auth.ExecutionAuthorizationTests;f.setUpClass();self.addCleanup(f.doClassCleanups)
        t=TemporaryDirectory();self.addCleanup(t.cleanup);root=Path(t.name).resolve()/'outputs';root.mkdir();ledger=ReplayLedger.initialize(root.parent/'ledger.sqlite')
        kw=dict(trusted_reviewer_keys=f.reviewers,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='job-1',output_intent_id='output-intent-1',ledger=ledger,now=auth.NOW)
        plan,preview=audit_preview(f.item,f.panels,f.execution,(f.batch,),auth.REFRESH,f.refresh_grant,**kw)
        stage=_stage_numeric_preview(f.item.path.read_bytes(),f.execution,plan,plan.digest);target=root/'numeric-preview.xlsx'
        p=PublicationPermit('publisher',f.refresh_grant.grant_id,'actor','job-1',plan.digest,_path_binding(target),stage.staged_sha256,auth.NOW-1,auth.NOW+60,'0'*64)
        p=replace(p,signature=hmac.new(pub.KEY,publication_message(p),'sha256').hexdigest())
        r=_publish_synthetic_preview(f.item,f.panels,f.execution,plan,p,output_root=root,filename=target.name,trusted_publication_keys={'publisher':pub.KEY},**kw)
        a=audit_publication(f.item,f.panels,f.execution,plan,p,r,ledger=ledger,trusted_reviewer_keys=f.reviewers,trusted_issuer_keys={'issuer':auth.ISSUER},trusted_publication_keys={'publisher':pub.KEY})
        changed={e.destination.cell.location.coordinate:e for e in a.entries if e.changed};self.assertEqual(set(changed),{'C11','D11'})
        self.assertIsNone(changed['C11'].destination.cell.raw);self.assertEqual(changed['D11'].destination.cell.number,Decimal('0'))
        self.assertEqual(Decimal(changed['C11'].stored),Decimal('31.25'));self.assertEqual(Decimal(changed['D11'].stored),Decimal('41.25'));self.assertEqual(a.modification_count,2)
        self.assertEqual(preview.modification_count,0)
    def test_no_approval_preview(self):
        f=auth.ExecutionAuthorizationTests;f.setUpClass();self.addCleanup(f.doClassCleanups)
        p,a=audit_preview(f.item,f.panels,f.execution,mode=auth.FILL)
        self.assertEqual(a.plan_digest,p.digest);self.assertFalse(any(e.approval or e.selected_source or e.proposed is not None or e.stored_observed for e in a.entries))
