"""TG-06.6 synthetic formula and independent lexical preservation checks."""
from decimal import Decimal
from unittest import TestCase
from app.skills.topline_generation.formula_protection import _inventory,_guard_targets,_audit_exact_preservation,_spans
from app.skills.topline_generation.numerical_population import NumericalStageRecord,_replace_cell

NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
PATH='xl/worksheets/sheet1.xml'
PATHS={'Report':PATH}


def xml(body,extra=''):
    return (f'<worksheet xmlns="{NS}"><sheetData><row r="1">{body}</row></sheetData>{extra}</worksheet>').encode()


def parts(body,extra=''):
    return {PATH:xml(body,extra),'xl/styles.xml':b'style content'}


class FormulaProtectionTests(TestCase):
    def guard(self,body,coord='B1',extra=''):
        _guard_targets(parts(body,extra),PATHS,(('Report',coord),))
    def fixture(self):
        b=parts('<c r="A1"/><c r="B1"><f>A1+2</f><v>3</v></c><!--keep--><?keep token?><c r="C1"><v>0</v></c>')
        a=dict(b);a[PATH]=_replace_cell(b[PATH],'A1',0,None,'4');r=NumericalStageRecord('d','Report','A1',None,'4',Decimal(4));return b,a,(r,)
    def audit_change(self,old,new):
        b,a,r=self.fixture();a[PATH]=a[PATH].replace(old,new)
        with self.assertRaises(ValueError):_audit_exact_preservation(b,a,PATHS,r)
    def test_normal_formula_protected(self):
        with self.assertRaisesRegex(ValueError,'RANGE_PROTECTED'):self.guard('<c r="B1"><f>1+2</f><v>3</v></c>')
    def test_normal_formula_neighbor_allowed(self):self.guard('<c r="A1"><f>B1+2</f><v>3</v></c><c r="B1"/>')
    def test_array_follower_without_formula_protected(self):
        with self.assertRaisesRegex(ValueError,'RANGE_PROTECTED'):self.guard('<c r="A1"><f t="array" ref="A1:B2">1</f><v>1</v></c><c r="B1"><v>1</v></c>')
    def test_data_table_range_protected(self):
        with self.assertRaisesRegex(ValueError,'RANGE_PROTECTED'):self.guard('<c r="A1"><f t="dataTable" ref="A1:B2" r1="D1"/><v>1</v></c><c r="B1"/>')
    def test_shared_range_protected(self):
        with self.assertRaisesRegex(ValueError,'RANGE_PROTECTED'):self.guard('<c r="A1"><f t="shared" si="1" ref="A1:C1">D1+1</f><v>2</v></c><c r="B1"><v>3</v></c><c r="C1"><f t="shared" si="1"/><v>4</v></c>')
    def test_shared_outside_allowed(self):self.guard('<c r="A1"><f t="shared" si="1" ref="A1:B1">D1+1</f></c><c r="B1"><f t="shared" si="1"/></c><c r="C1"/>','C1')
    def test_orphan_shared_blocks_sheet(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="A1"><f t="shared" si="1"/></c><c r="B1"/>')
    def test_duplicate_shared_anchor_blocks(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="A1"><f t="shared" si="1" ref="A1:A2">1</f></c><c r="C1"><f t="shared" si="1" ref="C1:C2">2</f></c>')
    def test_shared_out_of_range_blocks(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="A1"><f t="shared" si="1" ref="A1:A2">1</f></c><c r="C1"><f t="shared" si="1"/></c>')
    def test_missing_array_range_blocks(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="A1"><f t="array">1</f></c>')
    def test_invalid_range_blocks(self):
        for ref in ('A0:B2','A1:XFE2','A1:B1048577','B1:A1','A1 B2','C1:C2'):
            with self.subTest(ref=ref),self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard(f'<c r="A1"><f t="array" ref="{ref}">1</f></c>')
    def test_unknown_formula_type_blocks(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="A1"><f t="future">1</f></c>')
    def test_unknown_formula_attr_blocks(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="A1"><f future="1">1</f></c>')
    def test_cell_metadata_blocks(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="A1" cm="1"><v>1</v></c>')
    def test_sheet_extension_blocks(self):
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):self.guard('<c r="B1"/>',extra='<extLst/>')
    def test_package_metadata_blocks(self):
        b=parts('<c r="B1"/>');b['xl/metadata.xml']=b'<metadata/>'
        with self.assertRaisesRegex(ValueError,'METADATA_REVIEW_REQUIRED'):_guard_targets(b,PATHS,(('Report','B1'),))
    def test_merge_anchor_blocks(self):
        with self.assertRaisesRegex(ValueError,'MERGED_RANGE_PROTECTED'):self.guard('<c r="B1"/>',extra='<mergeCells><mergeCell ref="B1:C2"/></mergeCells>')
    def test_sheet_protection_blocks(self):
        with self.assertRaisesRegex(ValueError,'SHEET_PROTECTED'):self.guard('<c r="B1"/>',extra='<sheetProtection sheet="1"/>')
    def test_cache_absent_empty_zero_distinguished(self):
        inv=_inventory('Report',xml('<c r="A1"><f>1</f></c><c r="B1"><f>2</f><v/></c><c r="C1"><f>0</f><v>0</v></c>'))
        self.assertEqual(tuple((f.cache_present,f.cache_token) for f in inv.formulas),((False,None),(True,None),(True,'0')))
    def test_exact_preservation(self):
        b,a,r=self.fixture();_audit_exact_preservation(b,a,PATHS,r)
    def test_expression_change_rejected(self):self.audit_change(b'A1+2',b'A1+3')
    def test_cache_change_rejected(self):self.audit_change(b'<v>3</v>',b'<v>4</v>')
    def test_formula_attr_change_rejected(self):self.audit_change(b'<f>A1+2',b'<f ca="1">A1+2')
    def test_unrelated_zero_change_rejected(self):self.audit_change(b'<v>0</v>',b'<v>1</v>')
    def test_comment_change_rejected(self):self.audit_change(b'<!--keep-->',b'<!--lost-->')
    def test_pi_change_rejected(self):self.audit_change(b'<?keep token?>',b'<?keep altered?>')
    def test_cell_attr_change_rejected(self):self.audit_change(b'<c r="A1">',b'<c r="A1" s="1">')
    def test_target_injected_comment_rejected(self):self.audit_change(b'<v>4</v>',b'<!--extra--><v>4</v>')
    def test_non_sheet_part_change_rejected(self):
        b,a,r=self.fixture();a['xl/styles.xml']=b'altered'
        with self.assertRaisesRegex(ValueError,'UNINTENDED_PART_CHANGE'):_audit_exact_preservation(b,a,PATHS,r)
    def test_duplicate_target_rejected(self):
        b,a,r=self.fixture()
        with self.assertRaisesRegex(ValueError,'DUPLICATE_TARGET'):_audit_exact_preservation(b,a,PATHS,r+r)
    def test_replacement_existing_zero(self):
        b=parts('<c r="A1"><v>0</v></c><c r="B1"><f>A1+2</f><v>2</v></c>');a=dict(b);a[PATH]=_replace_cell(b[PATH],'A1',0,'0','4');r=NumericalStageRecord('d','Report','A1','0','4',Decimal(4));_audit_exact_preservation(b,a,PATHS,(r,))
    def test_noop_preservation(self):
        b,_,_=self.fixture();_audit_exact_preservation(b,b,PATHS,())
    def test_spans_ignore_comment_fake_cell(self):
        data=xml('<!-- <c r="A1"/> --><c r="A1"/><c r="B1"><v>2</v></c>');s=_spans(data,{'A1','B1'});self.assertEqual(data[s['A1'][0]:s['A1'][1]],b'<c r="A1"/>');self.assertEqual(data[s['B1'][0]:s['B1'][1]],b'<c r="B1"><v>2</v></c>')

    def test_real_synthetic_package_formula_cache_and_range(self):
        from io import BytesIO
        from zipfile import ZipFile
        from openpyxl import Workbook,load_workbook
        from app.skills.topline_generation.numerical_population import _parts,_sheet_paths
        from app.skills.topline_generation.formula_protection import inspect_formula_protection
        w=Workbook();ws=w.active;ws.title='Report';ws['A1'].number_format='0.0';ws['B1']='=A1+2';ws['C1']=2;ws['D1']=0;buf=BytesIO();w.save(buf);w.close()
        p=_parts(buf.getvalue());paths=_sheet_paths(p);path=paths['Report'];raw=p[path]
        self.assertIn(b'<f>A1+2</f><v></v>',raw)
        p[path]=raw.replace(b'<f>A1+2</f><v></v>',b'<f t="array" ref="B1:C1">A1+2</f><v>2</v>')
        def pack(parts):
            out=BytesIO()
            with ZipFile(out,'w') as z:
                for k,v in parts.items():z.writestr(k,v)
            return out.getvalue()
        original=pack(p);inv=inspect_formula_protection(original)[0];self.assertEqual(inv.formulas[0].cache_token,'2')
        with self.assertRaisesRegex(ValueError,'RANGE_PROTECTED'):_guard_targets(p,paths,(('Report','C1'),))
        _guard_targets(p,paths,(('Report','A1'),));new=dict(p);new[path]=_replace_cell(p[path],'A1',1,None,'4')
        r=NumericalStageRecord('d','Report','A1',None,'4',Decimal(4));_audit_exact_preservation(p,new,paths,(r,))
        staged=pack(new);self.assertEqual(inspect_formula_protection(staged),inspect_formula_protection(original))
        reader=load_workbook(BytesIO(staged),data_only=True);self.addCleanup(reader.close)
        self.assertEqual(reader['Report']['A1'].value,4);self.assertEqual(reader['Report']['B1'].value,2);self.assertEqual(reader['Report']['D1'].value,0)
