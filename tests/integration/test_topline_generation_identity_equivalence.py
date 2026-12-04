"""Synthetic identity tests: no real project data or alias approvals."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import Workbook, load_workbook
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, InputValidationError
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from app.skills.topline_generation.identity_equivalence import assess_identity_equivalence
from test_topline_generation_panel_parser import fixture
from test_topline_generation_template_parser import matrix

PASS, REVIEW, FAILED = ValidationState.PASS, ValidationState.REVIEW_REQUIRED, ValidationState.FAILED

class IdentityEquivalenceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup); cls.root=Path(tmp.name)
        cls.items=tuple(fixture(cls.root/f'p{i}.xlsx',panel=i) for i in (7,8))
        cls.batch=parse_panels(cls.items)
        if cls.batch.extraction_status is not PASS: raise AssertionError(cls.batch.issues)

    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.item=WorkbookInput(Path(tmp.name)/'template.xlsx',InputRole.TEMPLATE)
        self.wb=Workbook(); self.addCleanup(self.wb.close); self.ws=self.wb.active
        matrix(self.ws); self.ws['B1']='Synthetic integration'

    def parsed(self):
        self.wb.save(self.item.path); t=parse_template(self.item)
        self.assertEqual(t.extraction_status,PASS,t.issues)
        return t

    def assess(self):
        return assess_identity_equivalence(self.item,self.parsed(),self.items,self.batch)

    def change_product(self,name):
        for c in ('C6','E6','G6'): self.ws[c]=name

    def test_exact(self):
        r=self.assess(); self.assertEqual(len(r.columns),6); self.assertEqual(len(r.destinations),18)
        self.assertTrue(all(d.status is PASS for d in r.destinations))

    def test_no_promotion(self):
        r=self.assess(); self.assertEqual(r.status,REVIEW); self.assertFalse(r.write_authorized)
        self.assertTrue(all(not d.write_authorized for d in r.destinations))

    def test_project_normalization(self):
        self.ws['B1']='  PROJECT: SYNTHETIC   integration  '; self.assertEqual(self.assess().projects[0].status,PASS)

    def test_wrong_project(self):
        self.ws['B1']='Other project'; r=self.assess(); self.assertEqual(r.projects[0].status,FAILED)
        self.assertTrue(all(d.status is FAILED for d in r.destinations))

    def test_missing_title(self):
        self.ws['B1']=None; self.assertEqual(self.assess().projects[0].status,REVIEW)

    def test_two_visible_titles(self):
        self.ws['C1']='Other project'; r=self.assess(); self.assertEqual(r.projects[0].status,REVIEW)

    def test_hidden_stale_title(self):
        self.ws['A1']='Other project'; self.ws.column_dimensions['A'].hidden=True
        r=self.assess(); self.assertEqual(r.projects[0].status,REVIEW); self.assertEqual(len(r.projects[0].titles),2)
        self.assertIn('HIDDEN_OR_UNCERTAIN_PROJECT_TITLE_CONFLICT',r.projects[0].diagnostics)

    def test_hidden_only_title(self):
        self.ws['B1']=None; self.ws['A1']='Synthetic integration'; self.ws.column_dimensions['A'].hidden=True
        self.assertEqual(self.assess().projects[0].status,REVIEW)

    def test_jh_title(self):
        self.ws['A1']='JH'; self.assertEqual(self.assess().projects[0].status,PASS)

    def test_panel_missing(self):
        self.ws['C4']='PANEL 9: Synthetic group'; r=self.assess()
        self.assertTrue(all(c.panel_id_status is REVIEW and c.source_panel is None for c in r.columns))

    def test_panel_scoping(self):
        self.ws['C4']='PANEL 8: Synthetic group'; r=self.assess()
        self.assertTrue(all(c.source_product.panel_id=='8' for c in r.columns))

    def test_leading_zero_not_removed(self):
        self.change_product('Prototype (CODE 1)'); r=self.assess()
        self.assertEqual(Counter(c.product_code_status for c in r.columns),{PASS:3,REVIEW:3})

    def test_no_automatic_alias(self):
        self.change_product('Alternate (CODE 001)'); r=self.assess()
        self.assertTrue(all(c.product_code_status is PASS for c in r.columns))
        self.assertEqual(Counter(c.product_name_status for c in r.columns),{PASS:3,REVIEW:3})

    def test_name_normalization(self):
        self.change_product('  PROTOTYPE  (CODE 001)'); self.assertTrue(all(c.product_name_status is PASS for c in self.assess().columns))

    def test_missing_product(self):
        self.change_product('Prototype (CODE 999)'); r=self.assess(); self.assertTrue(all(c.source_product is None for c in r.columns if c.header.product_code=='999'))

    def test_evidence_locations(self):
        r=self.assess(); self.assertEqual(len(r.products),4)
        for p in r.products:
            self.assertTrue(p.observations); self.assertTrue(all(e.location.workbook_id==p.workbook_id for e in p.observations))

    def test_marker_parent(self):
        r=self.assess(); records=r.template.catalog.records; byid={d.destination_id:d for d in r.destinations}
        for rec in records:
            if rec.associated_destination_id is not None:
                self.assertEqual(byid[rec.destination_id].column,byid[rec.associated_destination_id].column)

    def test_exact_coverage(self):
        r=self.assess(); self.assertEqual({d.destination_id for d in r.destinations},{x.destination_id for x in r.template.catalog.records})

    def test_order_independence(self):
        t=self.parsed(); a=assess_identity_equivalence(self.item,t,self.items,self.batch)
        b=assess_identity_equivalence(self.item,t,self.items[::-1],replace(self.batch,panels=self.batch.panels[::-1]))
        self.assertEqual(a.destinations,b.destinations); self.assertEqual(a.products,b.products)

    def test_changed_template(self):
        t=self.parsed(); self.item.path.write_bytes(self.item.path.read_bytes()+b'changed')
        with self.assertRaises(InputValidationError): assess_identity_equivalence(self.item,t,self.items,self.batch)

    def test_rejected_template(self):
        t=self.parsed()
        with self.assertRaisesRegex(ValueError,'TEMPLATE_NOT_ACCEPTED'): assess_identity_equivalence(self.item,replace(t,extraction_status=FAILED),self.items,self.batch)

    def test_rejected_batch(self):
        t=self.parsed()
        with self.assertRaises(ValueError): assess_identity_equivalence(self.item,t,self.items,replace(self.batch,extraction_status=FAILED))

    def test_changed_inventory(self):
        t=self.parsed(); altered=replace(t.inventory,formatting=())
        with self.assertRaisesRegex(ValueError,'TEMPLATE_EVIDENCE_MISMATCH'): assess_identity_equivalence(self.item,replace(t,inventory=altered),self.items,self.batch)

    def test_source_name_conflict(self):
        with TemporaryDirectory() as tmp:
            item=fixture(Path(tmp)/'p.xlsx',panel=7)
            wb=load_workbook(item.path)
            for ws in (wb['Tables'],wb['Percents'],wb['Markers']):
                for row in ws.iter_rows():
                    if row[0].value=='CL' and row[2].value=='Prototype (Code 001)':
                        row[2].value='Different name (Code 001)'; break
            wb.save(item.path); wb.close()
            batch=parse_panels((item,)); self.assertIsNot(batch.extraction_status,PASS)
            with self.assertRaises(ValueError):
                assess_identity_equivalence(self.item,self.parsed(),(item,),batch)

    def test_preference_shared_subject(self):
        self.wb.remove(self.ws); w=self.wb.create_sheet('Preference')
        w['B1']='Synthetic integration'; w['B2']='P1. PRODUCT PREFERENCE'
        w['B3']='Table 2'; w['C3']='PRODUCT TRIED'; w.merge_cells('C3:D3')
        w['C4']='PANEL 7: Synthetic group'; w.merge_cells('C4:D4')
        w['C5']='Prototype (CODE 001)'; w['D5']='Control (002)'
        w['C6']='(a)'; w['D6']='(b)'; w['B8']='All respondents'
        for c in ('C','D'):
            w[c+'8']=10; w[c+'8'].number_format='0'; w[c+'9']='%'
        for row,label in ((10,'Preferred'),(12,'Not Preferred')):
            w.cell(row,2,label)
            for c in (3,4):
                w.cell(row,c,5).number_format='0'
                w.cell(row+1,c,50).number_format='0.0'
        w['B14']='90% lower case or +, 95% UPPER CASE or ++'
        r=self.assess(); self.assertTrue(all(c.product_code_status is PASS and c.product_name_status is PASS for c in r.columns))
        self.assertTrue(all(d.subject_status is REVIEW and 'SHARED_SUBJECT_DEFINITION_REQUIRED' in d.diagnostics for d in r.destinations))

    def test_changed_panel(self):
        with TemporaryDirectory() as tmp:
            item=fixture(Path(tmp)/'p.xlsx',panel=7); batch=parse_panels((item,))
            item.path.write_bytes(item.path.read_bytes()+b'changed')
            with self.assertRaises(InputValidationError):
                assess_identity_equivalence(self.item,self.parsed(),(item,),batch)
