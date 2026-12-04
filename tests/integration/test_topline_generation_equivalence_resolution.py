"""TG-06.2 synthetic authenticated review and fail-closed boundary tests."""
from dataclasses import replace
from decimal import Decimal
import hmac
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import Workbook
from app.skills.topline_generation.contracts import BaseKind, Metric, Unit, ValidationState, MarkerState
from app.skills.topline_generation.mapping_contracts import MatchCheck, MappingStatus, required_dimensions
from app.skills.topline_generation.mapping_engine import MappingClaims, map_workbooks, decision_digest
from app.skills.topline_generation.numerical_resolution import UnitClaim
from app.skills.topline_generation.equivalence_resolution import (ApprovalBatch, PopulationAttestation, ReviewSelection,
    approval_message, review_evidence_digest, resolve_equivalence, _Evidence)
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole
from app.skills.topline_generation.hedonics_mapping import HedonicScaleClaim, ScalePoint
from app.skills.topline_generation.significance_mapping import ComparisonClaim, ComparisonTarget
from test_topline_generation_distribution_mapping import panel, template
from test_topline_generation_panel_parser import fixture
from test_topline_generation_template_parser import matrix

# Deliberately public synthetic test key. Never use as a real reviewer key.
KEY=b'synthetic fixture key only - never deploy'
NOW=10000
PASS=ValidationState.PASS


def signed(batch):
    return replace(batch,signature=hmac.new(KEY,approval_message(batch),'sha256').hexdigest())


def make_batch(execution,selections,approval_id='synthetic-review'):
    r=execution.result;assert r is not None and execution.decision_digest is not None
    return signed(ApprovalBatch(approval_id,'synthetic-reviewer',r.catalog.destination_catalog.workbook_sha256,
        tuple(sorted(r.catalog.panel_sha256)),execution.decision_digest,NOW-1,NOW+600,tuple(selections),'0'*64))


def selection(execution,did,ref,population=None):
    e=_Evidence(execution);m=e.records[did]
    if population is None and did in e.groups:
        a=e.groups[did];g=next(g for g in a.groups if any(c.reference==ref for c in g.candidates))
        population=PopulationAttestation(a.population.context_destination_ids[0],g.base.reference,
            BaseKind.UNWEIGHTED_RESPONDENTS,Unit.COUNT,None,'synthetic eligibility',('synthetic denominator evidence',))
    return ReviewSelection(did,ref,review_evidence_digest(execution,did,ref,population),population,
        tuple(MatchCheck(d,PASS,('synthetic reviewer evidence '+d.value,)) for d in sorted(required_dimensions(m.destination))))


class EquivalenceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup);root=Path(tmp.name)
        cls.item=template(root/'t.xlsx');cls.panels=(panel(root/'p.xlsx'),)
        cls.initial=map_workbooks(cls.item,cls.panels);r=cls.initial.result;assert r is not None
        units=tuple(UnitClaim(n.destination.workbook_sha256,n.destination.destination_id,n.source,
            Unit.PERCENT,Unit.PERCENT,('synthetic unit evidence',)) for n in r.numerical if n.destination.metric is Metric.PERCENTAGE)
        cls.execution=map_workbooks(cls.item,cls.panels,MappingClaims(units=units));r=cls.execution.result;assert r is not None
        ns=[n for n in r.numerical if n.destination.metric is Metric.PERCENTAGE and n.compatibility is PASS]
        cls.first=selection(cls.execution,ns[0].destination.destination_id,ns[0].source)
        cls.second=next(selection(cls.execution,n.destination.destination_id,n.source) for n in ns[1:] if n.destination.destination_id!=cls.first.destination_id)
        cls.batch=make_batch(cls.execution,(cls.first,cls.second))
        cls.keys={'synthetic-reviewer':KEY}
    def resolve(self,*batches,**kw):
        return resolve_equivalence(self.item,self.panels,self.execution,tuple(batches),trusted_reviewer_keys=kw.pop('keys',self.keys),now=kw.pop('now',NOW),**kw)
    def test_no_approval_preserves_original(self):
        r=self.resolve();self.assertEqual(r.catalog,r.original);self.assertFalse(r.approvals);self.assertFalse(r.write_authorized)
    def test_authenticated_batch_resolves_two(self):
        r=self.resolve(self.batch);self.assertEqual(len(r.approvals),2);self.assertEqual(sum(m.status is MappingStatus.MATCHED for m in r.catalog.records),2)
        self.assertEqual(r.batches,(self.batch,));self.assertFalse(r.write_authorized);self.assertIs(r.status,ValidationState.REVIEW_REQUIRED)
    def test_retains_original_and_omissions(self):
        r=self.resolve(self.batch);self.assertEqual(r.original,self.execution.result.catalog);self.assertEqual(r.response_omission_count,4);self.assertTrue(r.absent_marker_count)
    def test_repeated_review_deterministic(self): self.assertEqual(self.resolve(self.batch),self.resolve(self.batch))
    def test_unknown_reviewer(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.resolve(self.batch,keys={})
    def test_wrong_key(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.resolve(self.batch,keys={'synthetic-reviewer':b'x'*32})
    def test_short_key(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.resolve(self.batch,keys={'synthetic-reviewer':b'x'})
    def test_tampered_signature(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.resolve(replace(self.batch,signature='0'*64))
    def test_tampered_evidence(self):
        with self.assertRaisesRegex(ValueError,'AUTHENTICATION_FAILED'):self.resolve(replace(self.batch,selections=(replace(self.first,evidence_digest='0'*64),)))
    def test_expired(self):
        with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.resolve(self.batch,now=self.batch.expires_at)
    def test_future(self):
        with self.assertRaisesRegex(ValueError,'NOT_CURRENT'):self.resolve(self.batch,now=self.batch.issued_at-1)
    def test_stale_template_even_signed(self):
        with self.assertRaisesRegex(ValueError,'INPUT_BINDING_CONFLICT'):self.resolve(signed(replace(self.batch,template_sha256='0'*64)))
    def test_stale_panel_even_signed(self):
        with self.assertRaisesRegex(ValueError,'INPUT_BINDING_CONFLICT'):self.resolve(signed(replace(self.batch,panel_sha256=('0'*64,))))
    def test_stale_mapping_even_signed(self):
        with self.assertRaisesRegex(ValueError,'INPUT_BINDING_CONFLICT'):self.resolve(signed(replace(self.batch,mapping_digest='0'*64)))
    def test_stale_evidence_even_signed(self):
        with self.assertRaisesRegex(ValueError,'EVIDENCE_DIGEST_CONFLICT'):self.resolve(make_batch(self.execution,(replace(self.first,evidence_digest='0'*64),)))
    def test_missing_dimension_even_signed(self):
        with self.assertRaisesRegex(ValueError,'DIMENSION_COVERAGE_CONFLICT'):self.resolve(make_batch(self.execution,(replace(self.first,checks=self.first.checks[:-1]),)))
    def test_duplicate_batch(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE_APPROVAL_ID'):self.resolve(self.batch,self.batch)
    def test_duplicate_destination_across_batches(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE_DESTINATION_APPROVAL'):self.resolve(self.batch,make_batch(self.execution,(self.first,),'other'))
    def test_foreign_source_even_signed(self):
        with self.assertRaisesRegex(ValueError,'REVIEW_SOURCE_NOT_ELIGIBLE'):self.resolve(make_batch(self.execution,(replace(self.first,source=replace(self.first.source,record_id='wrong')),)))
    def test_missing_population(self):
        with self.assertRaisesRegex(ValueError,'POPULATION_ATTESTATION_BINDING'):self.resolve(make_batch(self.execution,(replace(self.first,population=None),)))
    def test_wrong_context(self):
        s=replace(self.first,population=replace(self.first.population,context_destination_id='other'))
        with self.assertRaisesRegex(ValueError,'POPULATION_ATTESTATION_BINDING'):self.resolve(make_batch(self.execution,(s,)))
    def test_unit_claim_required(self):
        with self.assertRaisesRegex(ValueError,'NUMERICAL_REVIEW_NOT_READY'):review_evidence_digest(self.initial,self.first.destination_id,self.first.source,self.first.population)
    def test_weighted_definition_requires_identifier(self):
        with self.assertRaisesRegex(ValueError,'INVALID_POPULATION_ATTESTATION'):replace(self.first.population,kind=BaseKind.WEIGHTED_RESPONDENTS,unit=Unit.WEIGHTED_COUNT)
    def test_changed_input(self):
        with TemporaryDirectory() as tmp:
            other=template(Path(tmp)/'different.xlsx',False)
            with self.assertRaises(ValueError):resolve_equivalence(other,self.panels,self.execution,(self.batch,),trusted_reviewer_keys=self.keys,now=NOW)
    def test_no_original_writes(self):
        before=tuple(p.path.read_bytes() for p in (self.item,*self.panels));self.resolve(self.batch)
        self.assertEqual(before,tuple(p.path.read_bytes() for p in (self.item,*self.panels)))
    def test_conflict_cannot_be_approved(self):
        r=self.execution.result;old=next(m for m in r.catalog.records if m.destination.destination_id==self.first.destination_id)
        bad=replace(old,status=MappingStatus.CONFLICT,diagnostics=('test conflict',));cat=replace(r.catalog,records=tuple(bad if m==old else m for m in r.catalog.records));rr=replace(r,catalog=cat)
        e=replace(self.execution,result=rr,decision_digest=decision_digest(rr))
        with self.assertRaisesRegex(ValueError,'REVIEW_SOURCE_NOT_ELIGIBLE'):review_evidence_digest(e,self.first.destination_id,self.first.source,self.first.population)


class MarkerResolutionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup);root=Path(tmp.name)
        cls.panels=(fixture(root/'p.xlsx',panel=7),);p=root/'t.xlsx';w=Workbook();matrix(w.active);w.active['B1']='Synthetic integration';w.save(p);w.close();cls.item=WorkbookInput(p,InputRole.TEMPLATE)
        initial=map_workbooks(cls.item,cls.panels);r=initial.result;assert r is not None
        wid=r.catalog.destination_catalog.workbook_sha256;panel_id=r.catalog.panel_sha256[0]
        claim=HedonicScaleClaim(wid,panel_id,'Q33.1',(ScalePoint('Selected',Decimal(5)),ScalePoint('Not selected',Decimal(1))),'Top 2 Box (NET)',('synthetic scale evidence',))
        e=map_workbooks(cls.item,cls.panels,MappingClaims(hedonics=(claim,)));r=e.result;assert r is not None
        parents=sorted((n for n in r.numerical if n.destination.cell.location.coordinate in ('C11','D11')),key=lambda n:n.destination.cell.location.coordinate)
        assert len(parents)==2
        units=tuple(UnitClaim(wid,n.destination.destination_id,n.source,Unit.PERCENT,Unit.PERCENT,('synthetic unit evidence',)) for n in parents)
        a=next(a for a in r.significance.assessments if a.numerical.destination_id==parents[0].destination.destination_id);assert a.slot.record is not None
        c=next(c for c in a.candidates if c.statistic==parents[0].source);assert c.reference is not None and c.marker.state is MarkerState.PRESENT
        comp=ComparisonClaim(wid,a.slot.record.destination_id,c.reference,'synthetic group',(ComparisonTarget('b',parents[1].destination.destination_id,parents[1].source),),('synthetic comparison evidence',))
        cls.execution=map_workbooks(cls.item,cls.panels,MappingClaims(hedonics=(claim,),units=units,comparisons=(comp,)));assert cls.execution.result is not None,cls.execution.stages
        cls.numeric=tuple(selection(cls.execution,n.destination.destination_id,n.source) for n in parents)
        cls.marker=selection(cls.execution,comp.marker_destination_id,comp.marker)
    def run_resolution(self,selections):return resolve_equivalence(self.item,self.panels,self.execution,(make_batch(self.execution,selections),),trusted_reviewer_keys={'synthetic-reviewer':KEY},now=NOW)
    def test_marker_requires_both_approved_parents(self):
        with self.assertRaisesRegex(ValueError,'MARKER_APPROVED_NUMERICAL_PEER_REQUIRED'):self.run_resolution((self.numeric[0],self.marker))
    def test_marker_resolved_with_both_parents(self):
        r=self.run_resolution((*self.numeric,self.marker));m=next(m for m in r.catalog.records if m.destination.destination_id==self.marker.destination_id);self.assertIs(m.status,MappingStatus.MATCHED);self.assertFalse(r.write_authorized)
    def test_marker_without_parent(self):
        with self.assertRaisesRegex(ValueError,'MARKER_APPROVED_NUMERICAL_PEER_REQUIRED'):self.run_resolution((self.marker,))
    def test_verified_blank_not_approvable(self):
        a=next(a for a in self.execution.result.significance.assessments if a.numerical.destination_id==self.numeric[1].destination_id)
        c=next(c for c in a.candidates if c.marker.state is MarkerState.VERIFIED_BLANK);assert a.slot.record is not None and c.reference is not None
        with self.assertRaisesRegex(ValueError,'PRESENT_COMPARISON_DEFINITION_REQUIRED'):review_evidence_digest(self.execution,a.slot.record.destination_id,c.reference,None)


class AmbiguousPopulationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from openpyxl import load_workbook
        from openpyxl.worksheet.hyperlink import Hyperlink
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup);root=Path(tmp.name)
        cls.item=template(root/'t.xlsx');cls.panels=(panel(root/'p.xlsx'),)
        w=load_workbook(cls.panels[0].path);idx=w['Contents'];idx.append(['Table 4','Percents','Markers','Q15. OVERALL LIKING'])
        # Copy a real synthetic Q15 table into a distinct alternate banner.
        # Equal values are intentional: they cannot determine the population.
        for j,name in enumerate(('Tables','Percents','Markers'),1):
            ws=w[name];rows=list(ws.values);start=next(i for i,row in enumerate(rows) if row[0]=='VT' and row[1]=='Q15. OVERALL LIKING')-2
            end=next(i for i,row in enumerate(rows[start+3:],start+3) if row[0]=='BL')
            for row in rows[start:end]:
                row=list(row)
                if row[0]=='CT':row[1]='Table 4';row[3]='Alternate banner'
                ws.append(row)
                if row[0]=='TB':
                    c=idx.cell(idx.max_row,j);c.hyperlink=Hyperlink(ref=c.coordinate,location=f'{name}!B{ws.max_row}')
                if row[0]=='CH':ws.merge_cells(start_row=ws.max_row,start_column=3,end_row=ws.max_row,end_column=4)
        w.save(cls.panels[0].path);w.close()
        initial=map_workbooks(cls.item,cls.panels);r=initial.result;assert r is not None,initial.stages
        units=tuple(UnitClaim(n.destination.workbook_sha256,n.destination.destination_id,n.source,Unit.PERCENT,Unit.PERCENT,('synthetic unit evidence',)) for n in r.numerical if n.destination.metric is Metric.PERCENTAGE)
        cls.execution=map_workbooks(cls.item,cls.panels,MappingClaims(units=units));r=cls.execution.result;assert r is not None,cls.execution.stages
        ev=_Evidence(cls.execution)
        m=next(m for m in r.catalog.records if m.status is MappingStatus.AMBIGUOUS and m.destination.metric is Metric.PERCENTAGE and m.destination.destination_id in ev.groups)
        cls.choices=tuple(selection(cls.execution,m.destination.destination_id,ref) for ref in m.sources)
        assert len(cls.choices)==2
        a=ev.groups[m.destination.destination_id];context=a.population.context_destination_ids
        peer=next(x for x in r.catalog.records if x.status is MappingStatus.AMBIGUOUS and x.destination.metric is Metric.PERCENTAGE and x.destination.destination_id!=m.destination.destination_id and x.destination.destination_id in ev.groups and ev.groups[x.destination.destination_id].population.context_destination_ids==context)
        cls.peer=next(selection(cls.execution,peer.destination.destination_id,ref) for ref in peer.sources if ev.index.resolve(ref).scope!=ev.index.resolve(cls.choices[0].source).scope)
    def resolve(self,*selections):
        return resolve_equivalence(self.item,self.panels,self.execution,(make_batch(self.execution,selections),),trusted_reviewer_keys={'synthetic-reviewer':KEY},now=NOW)
    def test_signed_choice_resolves_actual_ambiguity(self):
        for s in self.choices:
            out=self.resolve(s);m=next(m for m in out.catalog.records if m.destination.destination_id==s.destination_id)
            self.assertIs(m.status,MappingStatus.MATCHED);self.assertEqual(m.sources,(s.source,));self.assertFalse(out.write_authorized)
    def test_equal_values_do_not_select_without_approval(self):
        out=resolve_equivalence(self.item,self.panels,self.execution);m=next(m for m in out.catalog.records if m.destination.destination_id==self.choices[0].destination_id)
        self.assertIs(m.status,MappingStatus.AMBIGUOUS);self.assertEqual(len(m.sources),2)
    def test_inconsistent_shared_context_rejected(self):
        with self.assertRaisesRegex(ValueError,'APPROVED_POPULATION_CONTEXT_CONFLICT'):self.resolve(self.choices[0],self.peer)
