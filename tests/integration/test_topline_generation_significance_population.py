"""Synthetic mixed staging, no production data or permissions."""
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from openpyxl import load_workbook
from app.skills.topline_generation.contracts import Metric,Unit,MarkerState
from app.skills.topline_generation.destination_contracts import ValueKind
from app.skills.topline_generation.execution_authorization import ExecutionGrant,ReplayLedger,prepare_execution_scope
from app.skills.topline_generation.mapping_engine import MappingClaims,map_workbooks
from app.skills.topline_generation.numerical_resolution import UnitClaim
from app.skills.topline_generation.population_plan import build_population_plan,PlanAction
from app.skills.topline_generation.significance_population import (_stage_mixed_preview,_replace_marker,_safe_marker,_audit_mixed,MarkerStageRecord)
from app.skills.topline_generation.numerical_population import _stage_numeric_preview,_parts,_sheet_paths,_cell,Q
import test_topline_generation_execution_authorization as auth


class MixedTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=auth.MarkerScopeTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        for name in ('item','panels','execution','numeric','marker','batch','keys'):setattr(cls,name,getattr(f,name))
        cls.ids=tuple(s.destination_id for s in (*cls.numeric,cls.marker))
        scope=prepare_execution_scope(cls.item,cls.panels,cls.execution,(cls.batch,),auth.FILL,cls.ids,trusted_reviewer_keys=cls.keys,now=auth.NOW)
        cls.grant=auth.sign(ExecutionGrant('marker-grant','issuer','actor','marker-job','output',auth.NOW-1,auth.NOW+60,scope,'0'*64))
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.ledger=ReplayLedger.initialize(Path(tmp.name)/'ledger.sqlite')
    def plan(self,grant=True):
        return build_population_plan(self.item,self.panels,self.execution,(self.batch,),auth.FILL,self.grant if grant else None,
            trusted_reviewer_keys=self.keys,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='marker-job',output_intent_id='output',ledger=self.ledger,now=auth.NOW)
    def stage(self,p,source=None,digest=None):return _stage_mixed_preview(self.item.path.read_bytes() if source is None else source,self.execution,p,p.digest if digest is None else digest)
    def edit(self,p,did=None,**kw):
        did=did or self.marker.destination_id
        return replace(p,entries=tuple(replace(e,**kw) if e.destination_id==did else e for e in p.entries))
    def test_mixed_exact(self):
        p=self.plan();s=self.stage(p);self.assertEqual(len(s.numerical_records),2);self.assertEqual(len(s.marker_records),1);self.assertFalse(s.write_authorized)
        r=s.marker_records[0];self.assertEqual(r.stored,'b');self.assertIsNone(r.before)
        w=load_workbook(BytesIO(s.staged_bytes));self.addCleanup(w.close)
        for n in s.numerical_records:self.assertEqual(Decimal(str(w[n.worksheet][n.coordinate].value)),n.value)
        self.assertEqual(w[r.worksheet][r.coordinate].value,'b')
    def test_originals_and_ledger(self):
        before=tuple(p.path.read_bytes() for p in (self.item,*self.panels));ledger=self.ledger.path.read_bytes();self.stage(self.plan());self.assertEqual(before,tuple(p.path.read_bytes() for p in (self.item,*self.panels)));self.assertEqual(ledger,self.ledger.path.read_bytes())
    def test_repeatability(self):p=self.plan();self.assertEqual(self.stage(p),self.stage(p))
    def test_no_grant(self):
        with self.assertRaisesRegex(ValueError,'VERIFIED_PREVIEW_REQUIRED'):self.stage(self.plan(False))
    def test_old_numeric_only_gate(self):
        p=self.plan()
        with self.assertRaisesRegex(ValueError,'NUMERIC_ONLY_SCOPE_REQUIRED'):_stage_numeric_preview(self.item.path.read_bytes(),self.execution,p,p.digest)
    def test_digest_conflict(self):
        with self.assertRaisesRegex(ValueError,'PLAN_DIGEST_CONFLICT'):self.stage(self.plan(),digest='0'*64)
    def test_source_conflict(self):
        with self.assertRaisesRegex(ValueError,'TEMPLATE_FINGERPRINT_CONFLICT'):self.stage(self.plan(),source=b'changed')
    def test_case_change_rejected(self):
        with self.assertRaisesRegex(ValueError,'MARKER_PROPOSAL_CONFLICT'):self.stage(self.edit(self.plan(),proposed_value='B'))
    def test_blank_not_delete(self):
        for value in (None,'',' '):
            with self.subTest(value=value),self.assertRaises(ValueError):self.stage(self.edit(self.plan(),proposed_value=value))
    def test_wrong_marker_action(self):
        with self.assertRaisesRegex(ValueError,'MARKER_ACTION_CONFLICT'):self.stage(self.edit(self.plan(),action=PlanAction.PROPOSED_REPLACEMENT))
    def test_peer_missing_scope(self):
        p=self.plan();did=self.numeric[1].destination_id;ops=tuple(o for o in p.grant.scope.operations if o.destination_id!=did)
        p=replace(p,grant=replace(p.grant,scope=replace(p.grant.scope,operations=ops)))
        p=self.edit(p,did,operation=None,action=PlanAction.SCOPE_REQUIRED)
        with self.assertRaisesRegex(ValueError,'MARKER_NUMERICAL_SCOPE_REQUIRED'):self.stage(p)
    def test_peer_proposal_changed(self):
        with self.assertRaisesRegex(ValueError,'NUMERIC_PROPOSAL_CONFLICT'):self.stage(self.edit(self.plan(),self.numeric[0].destination_id,proposed_value=Decimal('99')))
    def test_removed_omissions(self):
        p=self.plan()
        # Change an evidence collection even if synthetic fixture has none.
        with self.assertRaisesRegex(ValueError,'PLAN_EVIDENCE_CONFLICT'):self.stage(replace(p,absent_slots=(None,)))
    def test_injected_marker_writer_damage(self):
        p=self.plan()
        def damage(xml,coord,style,old,token,shared=()):return _replace_marker(xml,coord,style,old,token).replace(b'</sheetData>',b'<!--damage--></sheetData>')
        with patch('app.skills.topline_generation.significance_population._replace_marker',side_effect=damage),self.assertRaises(ValueError):self.stage(p)
    def test_injected_wrong_marker(self):
        p=self.plan()
        def damage(xml,coord,style,old,token,shared=()):return _replace_marker(xml,coord,style,old,'B')
        with patch('app.skills.topline_generation.significance_population._replace_marker',side_effect=damage),self.assertRaisesRegex(ValueError,'MARKER_AUDIT_PAYLOAD_CONFLICT'):self.stage(p)


class MarkerXmlTests(TestCase):
    def xml(self,cell):return b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1">'+cell+b'<c r="B1"><f>1+1</f><v>2</v></c></row></sheetData></worksheet>'
    def blank(self):return self.xml(b'<c r="A1" s="1" t="n"></c>')
    def test_notation_tokens(self):
        for v in ('b','B','+','++','a B','a, B',' a;B '):
            with self.subTest(v=v):self.assertEqual(_cell(_replace_marker(self.blank(),'A1',1,None,v),'A1')[0][0].text,v)
    def test_unsupported_tokens(self):
        for v in ('',' ','=1','***','+++','aa','a a','<b>','é',None,'a\tb'):
            with self.subTest(v=v),self.assertRaises(ValueError):_safe_marker(v)
    def test_inline_replacement(self):
        old=_replace_marker(self.blank(),'A1',1,None,'b');new=_replace_marker(old,'A1',1,'b','B');self.assertEqual(_cell(new,'A1')[0][0].text,'B');self.assertEqual(_cell(new,'B1')[1].text,'2')
    def test_missing_shared_table_rejected(self):
        with self.assertRaisesRegex(ValueError,'SHARED_ORIGINAL_CONFLICT'):_replace_marker(self.xml(b'<c r="A1" s="1" t="s"><v>2</v></c>'),'A1',1,'a','B')
    def test_shared_string_exact_index_reuse(self):
        a=self.xml(b'<c r="A1" s="1" t="s"><v>0</v></c>');sst=b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2" uniqueCount="2"><si><t>a</t></si><si><t>B</t></si></sst>'
        b=_replace_marker(a,'A1',1,'a','B',('a','B'));self.assertEqual(_cell(b,'A1')[0].text,'1')
        r=MarkerStageRecord('id','Sheet','A1','a','B');_audit_mixed({'s':a,'xl/sharedStrings.xml':sst},{'s':b,'xl/sharedStrings.xml':sst},{'Sheet':'s'},(),(r,))
    def test_shared_new_entry_rejected(self):
        a=self.xml(b'<c r="A1" s="1" t="s"><v>0</v></c>')
        for shared in (('a',),('a','B','B')):
            with self.subTest(shared=shared),self.assertRaisesRegex(ValueError,'SHARED_REPLACEMENT_REVIEW_REQUIRED'):_replace_marker(a,'A1',1,'a','B',shared)
    def test_shared_noop_index_preserved(self):
        a=self.xml(b'<c r="A1" s="1" t="s"><v>1</v></c>');self.assertEqual(_replace_marker(a,'A1',1,'a','a',('a','a')),a)
    def test_rich_text_rejected(self):
        with self.assertRaises(ValueError):_replace_marker(self.xml(b'<c r="A1" s="1" t="inlineStr"><is><r><t>a</t></r></is></c>'),'A1',1,'a','B')
    def test_numeric_rejected(self):
        with self.assertRaises(ValueError):_replace_marker(self.xml(b'<c r="A1" s="1" t="n"><v>0</v></c>'),'A1',1,None,'B')
    def test_formula_rejected(self):
        with self.assertRaises(ValueError):_replace_marker(self.xml(b'<c r="A1" s="1"><f>1+1</f><v>2</v></c>'),'A1',1,None,'B')
    def test_missing_physical_rejected(self):
        with self.assertRaises(ValueError):_replace_marker(self.xml(b''),'A1',1,None,'B')
    def test_wrong_style_rejected(self):
        with self.assertRaises(ValueError):_replace_marker(self.blank(),'A1',2,None,'B')
    def test_target_comment_rejected(self):
        with self.assertRaises(ValueError):_replace_marker(self.xml(b'<c r="A1" s="1"><!--retain--></c>'),'A1',1,None,'B')
    def test_audit_preserves_formula_and_cache(self):
        a=self.blank();b=_replace_marker(a,'A1',1,None,'B');r=MarkerStageRecord('id','Sheet','A1',None,'B');_audit_mixed({'s':a,'other':b'abc'},{'s':b,'other':b'abc'},{'Sheet':'s'},(),(r,))
    def test_audit_rejects_changed_cache(self):
        a=self.blank();b=_replace_marker(a,'A1',1,None,'B').replace(b'<v>2</v>',b'<v>3</v>');r=MarkerStageRecord('id','Sheet','A1',None,'B')
        with self.assertRaises(ValueError):_audit_mixed({'s':a},{'s':b},{'Sheet':'s'},(),(r,))
    def test_audit_rejects_marker_formula_range(self):
        a=self.blank().replace(b'<f>1+1</f>',b'<f t="array" ref="A1:B1">1+1</f>');b=_replace_marker(a,'A1',1,None,'B');r=MarkerStageRecord('id','Sheet','A1',None,'B')
        with self.assertRaises(ValueError):_audit_mixed({'s':a},{'s':b},{'Sheet':'s'},(),(r,))


class ExistingMarkerTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from app.skills.topline_generation.input_validation import WorkbookInput,InputRole
        from app.skills.topline_generation.hedonics_mapping import HedonicScaleClaim,ScalePoint
        from app.skills.topline_generation.significance_mapping import ComparisonClaim,ComparisonTarget
        f=auth.MarkerScopeTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        cls.panels=f.panels;cls.keys=f.keys;cls.cases={}
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup)
        for existing in ('B','b'):
            path=Path(tmp.name)/f'{ord(existing)}.xlsx';w=load_workbook(f.item.path);ws=w.active;ws['C11']=50;ws['D11']=50;ws['C12']=existing;w.save(path);w.close()
            item=WorkbookInput(path,InputRole.TEMPLATE);first=map_workbooks(item,cls.panels);r=first.result;assert r is not None,first.stages
            wid=r.catalog.destination_catalog.workbook_sha256;pid=r.catalog.panel_sha256[0]
            scale=HedonicScaleClaim(wid,pid,'Q33.1',(ScalePoint('Selected',Decimal(5)),ScalePoint('Not selected',Decimal(1))),'Top 2 Box (NET)',('synthetic scale evidence',))
            first=map_workbooks(item,cls.panels,MappingClaims(hedonics=(scale,)));r=first.result;assert r is not None
            parents=sorted((n for n in r.numerical if n.destination.cell.location.coordinate in ('C11','D11')),key=lambda n:n.destination.cell.location.coordinate);assert len(parents)==2
            units=tuple(UnitClaim(wid,n.destination.destination_id,n.source,Unit.PERCENT,Unit.PERCENT,('synthetic unit evidence',)) for n in parents)
            a=next(a for a in r.significance.assessments if a.numerical.destination_id==parents[0].destination.destination_id);assert a.slot.record is not None
            c=next(c for c in a.candidates if c.statistic==parents[0].source);assert c.reference is not None and c.marker.state is MarkerState.PRESENT
            comp=ComparisonClaim(wid,a.slot.record.destination_id,c.reference,'synthetic group',(ComparisonTarget('b',parents[1].destination.destination_id,parents[1].source),),('synthetic comparison evidence',))
            exe=map_workbooks(item,cls.panels,MappingClaims(hedonics=(scale,),units=units,comparisons=(comp,)));assert exe.result is not None,exe.stages
            sels=tuple(auth.fixtures.selection(exe,n.destination.destination_id,n.source) for n in parents)+(auth.fixtures.selection(exe,comp.marker_destination_id,comp.marker),)
            batch=auth.fixtures.make_batch(exe,sels);ids=tuple(s.destination_id for s in sels)
            scope=prepare_execution_scope(item,cls.panels,exe,(batch,),auth.REFRESH,ids,trusted_reviewer_keys=cls.keys,now=auth.NOW)
            grant=auth.sign(ExecutionGrant('marker-refresh','issuer','actor','refresh-job','output',auth.NOW-1,auth.NOW+60,scope,'0'*64))
            cls.cases[existing]=(item,exe,batch,grant,ids)
    def make(self,existing):
        item,exe,batch,grant,ids=self.cases[existing];tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);ledger=ReplayLedger.initialize(Path(tmp.name)/'ledger.sqlite')
        plan=build_population_plan(item,self.panels,exe,(batch,),auth.REFRESH,grant,trusted_reviewer_keys=self.keys,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='refresh-job',output_intent_id='output',ledger=ledger,now=auth.NOW)
        return item,exe,plan,ids
    def test_signed_marker_replacement(self):
        item,exe,p,ids=self.make('B');e=next(e for e in p.entries if e.destination_id==ids[-1]);self.assertIs(e.action,PlanAction.PROPOSED_REPLACEMENT)
        s=_stage_mixed_preview(item.path.read_bytes(),exe,p,p.digest);self.assertEqual(len(s.marker_records),1);self.assertEqual((s.marker_records[0].before,s.marker_records[0].stored),('B','b'))
    def test_signed_marker_noop(self):
        item,exe,p,ids=self.make('b');e=next(e for e in p.entries if e.destination_id==ids[-1]);self.assertIs(e.action,PlanAction.NO_CHANGE)
        s=_stage_mixed_preview(item.path.read_bytes(),exe,p,p.digest);self.assertEqual(s.marker_records,());r=_parts(s.staged_bytes);orig=_parts(item.path.read_bytes());paths=_sheet_paths(r)
        from app.skills.topline_generation.formula_protection import _spans
        path=paths[e.destination.cell.location.worksheet];coord=e.destination.cell.location.coordinate;a,b=_spans(orig[path],{coord})[coord];c,d=_spans(r[path],{coord})[coord];self.assertEqual(orig[path][a:b],r[path][c:d])
    def test_fill_blocks_existing_marker(self):
        item,exe,batch,grant,ids=self.cases['B']
        with self.assertRaisesRegex(ValueError,'EXECUTION_POLICY_BLOCKED'):prepare_execution_scope(item,self.panels,exe,(batch,),auth.FILL,ids,trusted_reviewer_keys=self.keys,now=auth.NOW)
