"""Synthetic numerical staging; no real research workbook is written."""
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from openpyxl import load_workbook
from app.skills.topline_generation.contracts import Metric,Unit,ValidationState
from app.skills.topline_generation.destination_contracts import CellState
from app.skills.topline_generation.execution_authorization import ExecutionGrant,ReplayLedger,prepare_execution_scope
from app.skills.topline_generation.mapping_engine import MappingClaims,map_workbooks
from app.skills.topline_generation.numerical_resolution import UnitClaim
from app.skills.topline_generation.population_plan import build_population_plan,PlanAction
from app.skills.topline_generation.numerical_population import _stage_numeric_preview,_number_token,_replace_cell,_parts,_sheet_paths,_cell
import test_topline_generation_execution_authorization as auth


class NumericalPopulationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        f=auth.ExecutionAuthorizationTests;f.setUpClass();cls.addClassCleanup(f.doClassCleanups)
        for name in ('item','panels','execution','blank','occupied','batch','reviewers','fill_grant','refresh_grant'):
            setattr(cls,name,getattr(f,name))
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup);root=Path(tmp.name)
        cls.item2=auth.fixtures.template(root/'proportions.xlsx')
        w=load_workbook(cls.item2.path);ws=w['Report 1'];ws['C11']=None;ws['C11'].number_format='0.00%';ws['C13']=None;ws['C13'].number_format='0.00%';ws['D11']=41.25;w.save(cls.item2.path);w.close()
        e=map_workbooks(cls.item2,cls.panels);assert e.result is not None, e.stages
        units=tuple(UnitClaim(n.destination.workbook_sha256,n.destination.destination_id,n.source,Unit.PERCENT,
            Unit.PROPORTION if n.destination.cell.number_format.endswith('%') else Unit.PERCENT,('synthetic unit evidence',)) for n in e.result.numerical if n.destination.metric is Metric.PERCENTAGE)
        cls.exe2=map_workbooks(cls.item2,cls.panels,MappingClaims(units=units));assert cls.exe2.result is not None
        ns=[n for n in cls.exe2.result.numerical if n.destination.cell.location.worksheet=='Report 1' and n.destination.cell.location.coordinate in ('C11','C13','D11') and n.compatibility is ValidationState.PASS]
        assert len(ns)==3
        cls.selections=tuple(auth.fixtures.selection(cls.exe2,n.destination.destination_id,n.source) for n in ns)
        cls.batch2=auth.fixtures.make_batch(cls.exe2,cls.selections)
        scope=prepare_execution_scope(cls.item2,cls.panels,cls.exe2,(cls.batch2,),auth.REFRESH,tuple(s.destination_id for s in cls.selections),trusted_reviewer_keys=cls.reviewers,now=auth.NOW)
        cls.grant2=auth.sign(replace(cls.refresh_grant,scope=scope))

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.ledger=ReplayLedger.initialize(Path(tmp.name)/'ledger.sqlite')

    def plan(self,grant=None,mode=auth.FILL,*,second=False):
        item,exe,batch=(self.item2,self.exe2,self.batch2) if second else (self.item,self.execution,self.batch)
        return build_population_plan(item,self.panels,exe,(batch,),mode,grant,
            trusted_reviewer_keys=self.reviewers,trusted_issuer_keys={'issuer':auth.ISSUER},actor_id='actor',job_id='job-1',output_intent_id='output-intent-1',ledger=self.ledger,now=auth.NOW)

    def stage(self,p,*,second=False,source=None,digest=None):
        item,exe=(self.item2,self.exe2) if second else (self.item,self.execution)
        return _stage_numeric_preview(item.path.read_bytes() if source is None else source,exe,p,p.digest if digest is None else digest)

    def edit(self,p,**kw):
        return replace(p,entries=tuple(replace(e,**kw) if e.destination_id==self.blank.destination_id else e for e in p.entries))

    def test_fill_exact(self):
        p=self.plan(self.fill_grant);s=self.stage(p);self.assertEqual(len(s.records),1);e=next(e for e in p.entries if e.destination_id==self.blank.destination_id)
        self.assertEqual(s.records[0].value,e.proposed_value);self.assertIsNone(s.records[0].before);self.assertEqual(s.plan_digest,p.digest);self.assertFalse(s.write_authorized)
    def test_refresh_exact(self):
        p=self.plan(self.refresh_grant,auth.REFRESH)
        scoped={e.destination.cell.location.coordinate:e for e in p.entries if e.operation is not None}
        self.assertEqual(set(scoped),{'C11','D11'})
        self.assertIs(scoped['C11'].action,PlanAction.PROPOSED_FILL)
        self.assertIs(scoped['D11'].action,PlanAction.PROPOSED_REPLACEMENT)
        self.assertEqual(scoped['D11'].destination.cell.number,Decimal('0'))
        self.assertEqual(scoped['D11'].proposed_value,Decimal('41.25'))
        s=self.stage(p);self.assertEqual(p.proposed_change_count,2);self.assertEqual(len(s.records),2)
        records={r.coordinate:r for r in s.records}
        self.assertEqual(set(records),{'C11','D11'})
        self.assertIsNone(records['C11'].before);self.assertEqual(records['C11'].value,Decimal('31.25'))
        self.assertEqual(Decimal(records['D11'].before),Decimal('0'))
        self.assertEqual(records['D11'].value,Decimal('41.25'))
        self.assertTrue(all(r.worksheet=='Report 1' for r in s.records))
        w=load_workbook(BytesIO(s.staged_bytes));self.addCleanup(w.close)
        self.assertEqual(w['Report 1']['C11'].value,31.25)
        self.assertEqual(w['Report 1']['D11'].value,41.25)
        self.assertFalse(s.write_authorized)
    def test_roundtrip_percentage_proportion_zero_and_noop(self):
        p=self.plan(self.grant2,auth.REFRESH,second=True);s=self.stage(p,second=True)
        self.assertEqual({r.coordinate:r.value for r in s.records},{'C11':Decimal('0.3125'),'C13':Decimal('0')})
        w=load_workbook(BytesIO(s.staged_bytes));self.addCleanup(w.close);ws=w['Report 1'];self.assertEqual(ws['C11'].number_format,'0.00%');self.assertEqual(ws['C13'].value,0);self.assertEqual(ws['D11'].value,41.25)
    def test_unchanged_parts(self):
        s=self.stage(self.plan(self.fill_grant));a=_parts(self.item.path.read_bytes());b=_parts(s.staged_bytes);path=_sheet_paths(a)[s.records[0].worksheet]
        self.assertEqual(set(a),set(b));self.assertEqual([k for k in a if a[k]!=b[k]],[path]);self.assertEqual(s.unchanged_parts,len(a)-1)
        # Inspect the written token from the reopened XML.
        rec=s.records[0];self.assertEqual(_cell(b[path],rec.coordinate)[0].text,rec.stored)
    def test_original_and_ledger_unchanged(self):
        inputs=tuple(p.path.read_bytes() for p in (self.item,*self.panels));ledger=self.ledger.path.read_bytes();self.stage(self.plan(self.fill_grant));self.assertEqual(inputs,tuple(p.path.read_bytes() for p in (self.item,*self.panels)));self.assertEqual(ledger,self.ledger.path.read_bytes())
    def test_repeatability(self):
        p=self.plan(self.fill_grant);self.assertEqual(self.stage(p),self.stage(p))
    def test_digest_mismatch(self):
        with self.assertRaisesRegex(ValueError,'PLAN_DIGEST_CONFLICT'):self.stage(self.plan(self.fill_grant),digest='0'*64)
    def test_template_mismatch(self):
        with self.assertRaisesRegex(ValueError,'TEMPLATE_FINGERPRINT_CONFLICT'):self.stage(self.plan(self.fill_grant),source=b'altered')
    def test_no_grant(self):
        with self.assertRaisesRegex(ValueError,'VERIFIED_PREVIEW_REQUIRED'):self.stage(self.plan())
    def test_validate_only(self):
        with self.assertRaisesRegex(ValueError,'VERIFIED_PREVIEW_REQUIRED'):self.stage(self.plan(mode=auth.ProcessingMode.VALIDATE_ONLY))
    def test_changed_value(self):
        with self.assertRaisesRegex(ValueError,'PROPOSAL_CONFLICT'):self.stage(self.edit(self.plan(self.fill_grant),proposed_value=Decimal('99')))
    def test_float_instead_of_decimal(self):
        with self.assertRaises(ValueError):self.stage(self.edit(self.plan(self.fill_grant),proposed_value=31.25))
    def test_removed_scope(self):
        with self.assertRaisesRegex(ValueError,'SCOPE_COVERAGE_CONFLICT'):self.stage(self.edit(self.plan(self.fill_grant),operation=None))
    def test_wrong_action(self):
        with self.assertRaisesRegex(ValueError,'ACTION_CONFLICT'):self.stage(self.edit(self.plan(self.fill_grant),action=PlanAction.PROPOSED_REPLACEMENT))
    def test_missing_entry(self):
        p=self.plan(self.fill_grant)
        with self.assertRaisesRegex(ValueError,'SCOPE_COVERAGE_CONFLICT'):self.stage(replace(p,entries=p.entries[1:]))
    def test_omission_removed(self):
        p=self.plan(self.fill_grant);self.assertTrue(p.response_omissions)
        with self.assertRaisesRegex(ValueError,'PLAN_EVIDENCE_CONFLICT'):self.stage(replace(p,response_omissions=()))
    def test_failure_returns_no_partial_result(self):
        p=self.plan(self.refresh_grant,auth.REFRESH);before=self.item.path.read_bytes()
        with patch('app.skills.topline_generation.numerical_population._replace_cell',side_effect=ValueError('synthetic failure')):
            with self.assertRaisesRegex(ValueError,'synthetic failure'):self.stage(p)
        self.assertEqual(before,self.item.path.read_bytes())
    def test_postwrite_failure(self):
        p=self.plan(self.fill_grant)
        from app.skills.topline_generation.numerical_population import _verify_cell
        def verify(*args,**kwargs):
            if kwargs.get('after'):raise ValueError('synthetic postwrite failure')
            return _verify_cell(*args,**kwargs)
        with patch('app.skills.topline_generation.numerical_population._verify_cell',side_effect=verify):
            with self.assertRaisesRegex(ValueError,'postwrite failure'):self.stage(p)

    def test_noop_only_returns_original_bytes(self):
        sel=next(s for s in self.selections if next(n for n in self.exe2.result.numerical if n.destination.destination_id==s.destination_id).destination.cell.location.coordinate=='D11')
        scope=prepare_execution_scope(self.item2,self.panels,self.exe2,(self.batch2,),auth.REFRESH,(sel.destination_id,),trusted_reviewer_keys=self.reviewers,now=auth.NOW)
        p=self.plan(auth.sign(replace(self.grant2,scope=scope)),auth.REFRESH,second=True)
        s=self.stage(p,second=True);self.assertEqual(s.records,());self.assertEqual(s.staged_bytes,self.item2.path.read_bytes())
    def test_unintended_cell_change_detected(self):
        p=self.plan(self.fill_grant)
        def wrong(xml,coord,style,old,token):
            return _replace_cell(xml,coord,style,old,token).replace(b'<v>10</v>',b'<v>11</v>',1)
        with patch('app.skills.topline_generation.numerical_population._replace_cell',side_effect=wrong):
            with self.assertRaisesRegex(ValueError,'UNINTENDED_SHEET_CHANGE'):self.stage(p)


class NumericPrimitiveTests(TestCase):
    def test_valid_values(self):
        for v in ('0','31.25','0.3125','-1.25','123456789012345','1E-307','1E+307'):
            with self.subTest(v=v):self.assertEqual(Decimal(_number_token(Decimal(v))),Decimal(v))
    def test_precision_rejected(self):
        for v in ('1.234567890123456','1E-308','1E+308','NaN','Infinity','-0'):
            with self.subTest(v=v),self.assertRaisesRegex(ValueError,'PRECISION_UNSUPPORTED'):_number_token(Decimal(v))
    def test_not_decimal(self):
        for v in (True,1,1.2,'1',None):
            with self.subTest(v=v),self.assertRaises(ValueError):_number_token(v)
    def xml(self,body):return ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1">'+body+'</row></sheetData></worksheet>').encode()
    def test_formula_rejected(self):
        with self.assertRaisesRegex(ValueError,'XML_PROTECTED'):_replace_cell(self.xml('<c r="A1"><f>1+2</f><v>3</v></c>'),'A1',0,'3','4')
    def test_missing_physical_cell(self):
        with self.assertRaisesRegex(ValueError,'PHYSICAL_CELL_REQUIRED'):_replace_cell(self.xml(''),'A1',0,None,'4')
    def test_duplicate_physical_cell(self):
        with self.assertRaisesRegex(ValueError,'PHYSICAL_CELL_REQUIRED'):_replace_cell(self.xml('<c r="A1"/><c r="A1"/>'),'A1',0,None,'4')
    def test_original_token_not_rounded(self):
        with self.assertRaisesRegex(ValueError,'TOKEN_CONFLICT'):_replace_cell(self.xml('<c r="A1"><v>1.00</v></c>'),'A1',0,'1','4')
    def test_style_mismatch(self):
        with self.assertRaisesRegex(ValueError,'XML_PROTECTED'):_replace_cell(self.xml('<c r="A1" s="1"/>'),'A1',0,None,'4')
    def test_string_or_boolean_rejected(self):
        for t in ('inlineStr','b','s','e'):
            with self.subTest(t=t),self.assertRaisesRegex(ValueError,'XML_PROTECTED'):_replace_cell(self.xml(f'<c r="A1" t="{t}"/>'),'A1',0,None,'4')
    def test_untouched_xml_bytes(self):
        body='<c r="A1" s="1" t="n"/><c r="B1"><v>7.00</v></c>'
        before=self.xml(body);after=_replace_cell(before,'A1',1,None,'0.3125')
        self.assertEqual(after,before.replace(b'<c r="A1" s="1" t="n"/>',b'<c r="A1" s="1" t="n"><v>0.3125</v></c>'))

    def test_neighbor_formula_exact_bytes(self):
        before=self.xml('<c r="A1"/><c r="B1"><f>A1+2</f><v>3</v></c>')
        self.assertEqual(_replace_cell(before,'A1',0,None,'4'),before.replace(b'<c r="A1"/>',b'<c r="A1"><v>4</v></c>'))
    def test_invalid_xml_payload_rejected(self):
        with self.assertRaisesRegex(ValueError,'TOKEN_UNSUPPORTED'):_replace_cell(self.xml('<c r="A1"/>'),'A1',0,None,'<f>1</f>')
