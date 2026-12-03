from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from openpyxl import Workbook
from openpyxl.styles import Protection
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.destination_contracts import CellState
from app.skills.topline_generation.input_validation import (InputRole, WorkbookInput, InputValidationError, inspect_workbook)
from app.skills.topline_generation.template_inspection import inspect_template, M


class TemplateInspectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'synthetic.xlsx'
        self.wb = Workbook()
        self.ws = self.wb.active
        self.ws.title = 'Synthetic'
        self.item = WorkbookInput(self.path, InputRole.TEMPLATE)

    def save(self):
        self.wb.save(self.path)

    def inspect(self):
        self.save()
        return inspect_template(self.item)

    def change_xml(self, part, modify):
        with ZipFile(self.path) as z:
            entries = {name:z.read(name) for name in z.namelist()}
        root = ET.fromstring(entries[part]); modify(root)
        entries[part] = ET.tostring(root,encoding='utf-8')
        with ZipFile(self.path,'w',ZIP_DEFLATED) as z:
            for name,data in entries.items(): z.writestr(name,data)

    def test_fingerprint_read_only(self):
        self.save(); before=sha256(self.path.read_bytes()).hexdigest()
        a=inspect_template(self.item)
        self.assertEqual(a.manifest.sha256,before)
        self.assertTrue(a.fingerprint_verified)
        self.assertEqual(sha256(self.path.read_bytes()).hexdigest(),before)

    def test_role(self):
        self.save()
        with self.assertRaises(InputValidationError):
            inspect_template(WorkbookInput(self.path,InputRole.PANEL))

    def test_changed_manifest(self):
        self.save(); old=inspect_workbook(self.item)
        self.ws['A1']='changed'; self.save()
        with self.assertRaises(InputValidationError): inspect_template(self.item,old)

    def test_final_fingerprint_failure(self):
        self.save()
        with patch('app.skills.topline_generation.template_inspection.verify_fingerprint',side_effect=InputValidationError('INPUT_CHANGED','changed')):
            with self.assertRaises(InputValidationError): inspect_template(self.item)

    def test_sheet_visibility(self):
        self.wb.create_sheet('hidden').sheet_state='hidden'
        self.wb.create_sheet('very hidden').sheet_state='veryHidden'
        a=self.inspect(); self.assertEqual([s.visibility for s in a.sheets],['visible','hidden','veryHidden'])
        self.assertTrue(a.sheets[2].cell_at('B2').snapshot.hidden)

    def test_empty_sheet(self):
        s=self.inspect().sheets[0]; self.assertIsNone(s.explicit_range)
        self.assertIsNone(s.occupied_range)
        self.assertFalse(s.cell_at('A1').explicit)

    def test_sparse_bounds(self):
        self.ws['C4']=1; self.ws['H10'].number_format='0.00'
        s=self.inspect().sheets[0]; self.assertEqual(s.explicit_range.reference,'C4:H10')
        self.assertEqual(len(s.cells),2)
        self.assertFalse(s.cell_at('D5').explicit)

    def test_declared_range_not_authority(self):
        self.ws['D5']=3; self.save()
        self.change_xml('xl/worksheets/sheet1.xml',lambda r:r.find(M+'dimension').set('ref','A1'))
        a=inspect_template(self.item); self.assertEqual(a.status,ValidationState.REVIEW_REQUIRED)
        self.assertEqual(a.sheets[0].explicit_range.reference,'D5')

    def test_merge_anchor_child(self):
        self.ws.merge_cells('B2:D3'); self.ws['B2']='header'
        s=self.inspect().sheets[0]
        self.assertEqual(s.merges[0].reference,'B2:D3')
        self.assertEqual(s.cell_at('B2').merge_role,'ANCHOR')
        self.assertEqual(s.cell_at('D3').merge_role,'CHILD')
        self.assertTrue(s.cell_at('C3').snapshot.merged)
        self.assertFalse(s.cell_at('C3').snapshot.protection_clear)

    def test_overlapping_merge_rejected(self):
        self.ws.merge_cells('A1:C2'); self.save()
        self.change_xml('xl/worksheets/sheet1.xml',lambda r:ET.SubElement(r.find(M+'mergeCells'),M+'mergeCell',{'ref':'B2:D4'}))
        with self.assertRaises(InputValidationError): inspect_template(self.item)

    def test_nonblank_merge_child(self):
        self.ws.merge_cells('A1:B1'); self.save()
        def change(r):
            row=r.find(f'{M}sheetData/{M}row'); c=ET.SubElement(row,M+'c',{'r':'B1','t':'n'}); ET.SubElement(c,M+'v').text='1'
        self.change_xml('xl/worksheets/sheet1.xml',change)
        a=inspect_template(self.item); self.assertEqual(a.status,ValidationState.REVIEW_REQUIRED)
        self.assertEqual(a.sheets[0].cell_at('B1').snapshot.number,Decimal(1))

    def test_zero_and_blank(self):
        self.ws['A1']=0; self.ws['B1'].number_format='0.0'
        s=self.inspect().sheets[0]; self.assertEqual(s.cell_at('A1').snapshot.number,Decimal(0))
        self.assertTrue(s.cell_at('B1').explicit); self.assertEqual(s.cell_at('B1').snapshot.state,CellState.BLANK)
        self.assertFalse(s.cell_at('C1').explicit)

    def test_exact_numeric_token(self):
        self.ws['A1']=1; self.save()
        token='1.1234567890123456789'
        self.change_xml('xl/worksheets/sheet1.xml',lambda r:setattr(r.find(f'.//{M}c/{M}v'),'text',token))
        c=inspect_template(self.item).sheets[0].cell_at('A1')
        self.assertEqual(c.snapshot.number,Decimal(token)); self.assertEqual(c.serialized_value,token)

    def test_formula_cache_not_value(self):
        self.ws['A1']='=1+2'; self.save()
        self.change_xml('xl/worksheets/sheet1.xml',lambda r:setattr(r.find(f'.//{M}c/{M}v'),'text','3'))
        c=inspect_template(self.item).sheets[0].cell_at('A1')
        self.assertEqual(c.snapshot.state,CellState.FORMULA); self.assertEqual(c.snapshot.raw,'=1+2')
        self.assertIsNone(c.snapshot.number); self.assertEqual(c.serialized_value,'3')

    def test_shared_formula_attributes(self):
        self.ws['A1']='=1'; self.save()
        def change(r):
            f=r.find(f'.//{M}f'); f.attrib.update({'t':'shared','si':'1','ref':'A1:A2'})
        self.change_xml('xl/worksheets/sheet1.xml',change)
        c=inspect_template(self.item).sheets[0].cell_at('A1'); self.assertIn(('t','shared'),c.formula_attributes)

    def test_text_boolean_error(self):
        for addr,val in [('A1','b'),('B1',False),('C1','#N/A'),('D1','')]: self.ws[addr]=val
        s=self.inspect().sheets[0]
        self.assertEqual(s.cell_at('A1').snapshot.raw,'b'); self.assertEqual(s.cell_at('B1').snapshot.state,CellState.BOOLEAN)
        self.assertIs(s.cell_at('B1').snapshot.raw,False); self.assertEqual(s.cell_at('C1').snapshot.state,CellState.ERROR)
        self.assertEqual(s.cell_at('D1').snapshot.state,CellState.TEXT)

    def test_custom_number_format(self):
        self.ws['A1']=0.25; self.ws['A1'].number_format='0.000%'
        s=self.inspect().sheets[0]; c=s.cell_at('A1').snapshot
        self.assertEqual(c.number,Decimal('0.25')); self.assertEqual(c.number_format,'0.000%')
        self.assertFalse(c.formatting_inventory_complete)

    def test_hidden_row_and_column(self):
        self.ws.row_dimensions[2].hidden=True; self.ws.column_dimensions['C'].hidden=True
        s=self.inspect().sheets[0]
        for addr in ('A2','C1','C2'): self.assertTrue(s.cell_at(addr).snapshot.hidden)
        self.assertFalse(s.cell_at('A1').snapshot.hidden)

    def test_full_width_column_inventory(self):
        self.ws.column_dimensions['A'].min=1; self.ws.column_dimensions['A'].max=16384
        self.ws.column_dimensions['A'].hidden=True
        s=self.inspect().sheets[0]; self.assertEqual(s.columns[0].end,16384)
        self.assertTrue(s.cell_at('Z1').snapshot.hidden)

    def test_sheet_protection(self):
        self.ws.protection.sheet=True; self.ws['A1'].protection=Protection(locked=False)
        s=self.inspect().sheets[0]; self.assertTrue(s.protected)
        self.assertFalse(s.cell_at('A1').snapshot.locked); self.assertTrue(s.cell_at('A1').snapshot.sheet_protected)
        self.assertFalse(s.cell_at('A1').snapshot.protection_clear)

    def test_workbook_protection(self):
        self.wb.security.lockStructure=True
        self.assertIn(('lockStructure','1'),self.inspect().workbook_protection)

    def test_preservation_not_approved(self):
        a=self.inspect(); self.assertEqual(a.status,ValidationState.PASS)
        self.assertEqual(a.preservation_status,ValidationState.REVIEW_REQUIRED)
        self.assertFalse(a.sheets[0].cell_at('A1').snapshot.protection_clear)

    def test_duplicate_cell_rejected(self):
        self.ws['A1']=1; self.save()
        def change(r):
            row=r.find(f'{M}sheetData/{M}row'); row.append(ET.fromstring(ET.tostring(row[0])))
        self.change_xml('xl/worksheets/sheet1.xml',change)
        with self.assertRaises(InputValidationError): inspect_template(self.item)

    def test_package_inventory(self):
        a=self.inspect()
        with ZipFile(self.path) as z:
            self.assertEqual(dict(a.package_parts),{p.filename:sha256(z.read(p)).hexdigest() for p in z.infolist() if not p.is_dir()})

    def test_cell_inventory_immutable(self):
        self.ws['A1']=1; s=self.inspect().sheets[0]
        with self.assertRaises(TypeError): s.cells['B1']=s.cell_at('A1')

    def test_conflicting_inherited_styles_unresolved(self):
        self.ws.row_dimensions[2].number_format='0.0'; self.ws.column_dimensions['B'].number_format='0.00'
        s=self.inspect().sheets[0]; self.assertIsNone(s.cell_at('B2').snapshot.style_id)


if __name__=='__main__': unittest.main()
