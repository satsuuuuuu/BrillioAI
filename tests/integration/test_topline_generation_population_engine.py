"""Integrated preview and compact evidence regression tests."""
from dataclasses import replace
import json
import gzip
from unittest import TestCase
from unittest.mock import patch
from app.skills.topline_generation.compact_audit import compact_audit_bytes,expand_audit_bytes,_pack_graph,_unpack_graph
from app.skills.topline_generation.population_audit import audit_manifest_bytes
from app.skills.topline_generation.population_engine import (preview_mapped,preview_workbooks,_publish_and_audit_synthetic,PublishedAuditError)
from app.skills.topline_generation.contracts import ValidationState
import test_topline_generation_output_transaction as pub
import test_topline_generation_execution_authorization as auth

class IntegratedTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=pub.PublicationTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        for name in ('item','panels','execution','batch','keys','grant'):setattr(cls,name,getattr(f,name))
    def setUp(self):pub.PublicationTests.setUp(self)
    sign=pub.PublicationTests.sign
    def preview(self):return preview_mapped(self.item,self.panels,self.execution,(self.batch,),auth.FILL,self.grant,**self.kw)
    def publish(self,p):return _publish_and_audit_synthetic(self.item,self.panels,p,self.permit,output_root=self.root,filename=self.filename,trusted_publication_keys={'publisher':pub.KEY},**self.kw)
    def test_roundtrip(self):
        p=self.preview();self.assertEqual(p.plan,self.plan);self.assertEqual(expand_audit_bytes(p.compact_manifest,expected_digest=p.audit.digest),audit_manifest_bytes(p.audit));self.assertFalse(p.write_authorized)
    def test_deterministic(self):
        p=self.preview();self.assertEqual(p.compact_manifest,compact_audit_bytes(p.audit));self.assertEqual(p.compact_manifest,self.preview().compact_manifest)
    def test_no_secret(self):
        p=self.preview();raw=gzip.decompress(p.compact_manifest);self.assertNotIn(auth.ISSUER,raw);self.assertNotIn(self.grant.signature.encode(),raw);self.assertNotIn(self.batch.signature.encode(),raw)
    def test_readonly(self):
        before=self.ledger.path.read_bytes();p=self.preview();self.assertEqual(self.ledger.path.read_bytes(),before);self.assertEqual(list(self.root.iterdir()),[]);self.assertFalse(p.reporting_ready)
    def test_no_grant(self):
        p=preview_mapped(self.item,self.panels,self.execution);self.assertEqual(p.plan.proposed_change_count,0);self.assertEqual(expand_audit_bytes(p.compact_manifest),audit_manifest_bytes(p.audit))
    def test_map_once(self):
        with patch('app.skills.topline_generation.population_engine.map_workbooks',return_value=self.execution) as m:
            p=preview_workbooks(self.item,self.panels);m.assert_called_once();self.assertIs(p.mapping,self.execution)
    def test_mapping_failure(self):
        with self.assertRaisesRegex(ValueError,'MAPPING_NOT_ACCEPTED'):preview_mapped(self.item,self.panels,replace(self.execution,execution_status=ValidationState.FAILED))
    def test_wrong_digest(self):
        p=self.preview();with_error=lambda:expand_audit_bytes(p.compact_manifest,expected_digest='0'*64)
        with self.assertRaisesRegex(ValueError,'DIGEST_CONFLICT'):with_error()
    def test_tampered(self):
        p=self.preview();x=_unpack_graph(p.compact_manifest);x[1]='0'*64
        with self.assertRaisesRegex(ValueError,'DIGEST_CONFLICT'):expand_audit_bytes(_pack_graph(x))
    def test_forward_ref(self):
        p=self.preview();x=_unpack_graph(p.compact_manifest);x[3][0].append([1])
        with self.assertRaisesRegex(ValueError,'REFERENCE_INVALID'):expand_audit_bytes(_pack_graph(x))
    def test_unreachable(self):
        p=self.preview();x=_unpack_graph(p.compact_manifest);x[3].append(x[3][-1]);x[2]+=1
        with self.assertRaisesRegex(ValueError,'UNREACHABLE_NODE'):expand_audit_bytes(_pack_graph(x))
    def test_invalid_scalar(self):
        p=self.preview();x=_unpack_graph(p.compact_manifest);x[3][0].append(1.5)
        with self.assertRaisesRegex(ValueError,'SCALAR_INVALID'):expand_audit_bytes(_pack_graph(x))
    def test_expansion_limit(self):
        nodes=[['x'*1024]]
        for i in range(20):nodes.append([[i],[i]])
        from app.skills.topline_generation.compact_audit import SCHEMA
        with self.assertRaisesRegex(ValueError,'EXPANSION_LIMIT'):expand_audit_bytes(_pack_graph([SCHEMA,'0'*64,len(nodes)-1,nodes]))
    def test_invalid_schema(self):
        with self.assertRaisesRegex(ValueError,'SCHEMA_INVALID'):expand_audit_bytes(_pack_graph([]))
    def test_publication(self):
        p=self.preview();r=self.publish(p);self.assertEqual(r.receipt.modifications,3);self.assertEqual(r.audit.modification_count,3);self.assertEqual(expand_audit_bytes(r.compact_manifest),audit_manifest_bytes(r.audit));self.assertFalse(r.reporting_ready)
    def test_postcommit_failure(self):
        p=self.preview()
        with patch('app.skills.topline_generation.population_engine.audit_publication',side_effect=ValueError('synthetic failure')):
            with self.assertRaises(PublishedAuditError) as err:self.publish(p)
        self.assertEqual(err.exception.receipt.path,self.target);self.assertTrue(self.target.exists())
    def test_replay(self):
        p=self.preview();self.publish(p);self.target.unlink()
        with self.assertRaisesRegex(ValueError,'GRANT_REPLAY'):self.publish(p)
    def test_bad_permit(self):
        p=self.preview();self.permit=replace(self.permit,signature='0'*64)
        with self.assertRaisesRegex(ValueError,'SIGNATURE_INVALID'):self.publish(p)
        self.assertEqual(list(self.root.iterdir()),[])
    def test_corrupted_compression(self):
        p=self.preview()
        with self.assertRaisesRegex(ValueError,'COMPRESSION_INVALID'):expand_audit_bytes(p.compact_manifest[:-10])
    def test_decompression_bound(self):
        payload=gzip.compress(b'x'*1024,mtime=0)
        with patch('app.skills.topline_generation.compact_audit.MAX_BYTES',128):
            with self.assertRaisesRegex(ValueError,'INPUT_LIMIT'):expand_audit_bytes(payload)
