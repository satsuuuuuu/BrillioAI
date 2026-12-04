"""Synthetic JAR membership, net preservation and no-write boundaries."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink
from app.skills.topline_generation.contracts import Metric, ResponseKind, SourceStatisticalRecord, ValidationState
from app.skills.topline_generation.jar_mapping import JarGroupClaim, assess_jar, _group
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, InputValidationError
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template
from test_topline_generation_template_parser import matrix

PASS, REVIEW = ValidationState.PASS, ValidationState.REVIEW_REQUIRED
LABELS=('Extremely easy','Very easy','Slightly easy','Not quite easy','Not easy at all')
HEADERS=('Much/Somewhat too strong (4-5)','Just Right (3)','Much/Somewhat too weak (1-2)')


def fixture(path, missing_net=False):
    wb=Workbook(); idx=wb.active; idx.title='Contents'
    idx.append(['Table name','Percents','Markers','Rows'])
    idx.append([None,'(Tables) Project: Synthetic integration - Panel 7'])
    idx.append(['Table 1','Percents','Markers','Q7 DISSOLVING'])
    for sidx,name in enumerate(('Tables','Percents','Markers'),1):
        ws=wb.create_sheet(name);ws.append(['JH','Project: Synthetic integration - Panel 7']);ws.append(['BL']);ws.append(['TB','Return to contents sheet'])
        cell=idx.cell(3,sidx);cell.hyperlink=Hyperlink(ref=cell.coordinate,location=f'{name}!B3')
        ws.append(['VT','Q7 DISSOLVING']);ws.append(['CT','Table 1',None,'Synthetic banner']);ws.append(['CH',None,'Total Product Tried']);ws.merge_cells('C6:D6')
        ws.append(['CL','Eligible subset','Prototype (Code 001)','Control (Code 002)']);ws.append(['RT','Eligible subset',10,10]);ws.append(['CP',None,'%','%'])
        data=[('Top 2 Box (NET)',(7,4)),*zip(LABELS,[(3,2),(4,2),(0,4),(1,1),(2,1)]),('Bottom 2 Box (NET)',(3,2))]
        for label,counts in data:
            if missing_net and label.startswith('Bottom'): continue
            if name=='Tables': ws.append(['RW',label,*counts])
            ws.append(['PV',None if name=='Tables' else label,*(n*10 for n in counts)])
        ws.append(['FT','90% lower case or +, 95% UPPER CASE or ++'])
    wb.save(path);wb.close();return WorkbookInput(path,InputRole.PANEL)


class JarTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory();cls.addClassCleanup(tmp.cleanup)
        cls.items=(fixture(Path(tmp.name)/'p.xlsx'),);cls.batch=parse_panels(cls.items)
        if cls.batch.extraction_status is not PASS: raise AssertionError(cls.batch.issues)

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.item=WorkbookInput(self.root/'t.xlsx',InputRole.TEMPLATE)
        wb=Workbook();matrix(wb.active,'jar');wb.active['B1']='Synthetic integration';wb.save(self.item.path);wb.close()
        self.template=parse_template(self.item);self.assertEqual(self.template.extraction_status,PASS)

    def claim(self,batch=None):
        t=self.template.manifest;p=(batch or self.batch).panels[0].manifest
        if t is None or p is None: raise AssertionError('Missing manifest')
        return JarGroupClaim(t.sha256,p.sha256,'Q7',LABELS[:2],LABELS[2],LABELS[3:],
            'Top 2 Box (NET)','Bottom 2 Box (NET)',HEADERS,('High ease','Slight ease','Low ease'),('synthetic unapproved definition',))

    def assess(self,claims=()): return assess_jar(self.item,self.template,self.items,self.batch,claims)

    def test_all_roles_and_review(self):
        r=self.assess((self.claim(),));self.assertEqual(len(r.assessments),6);self.assertEqual(len(r.population.assessments),18)
        self.assertTrue(all(a.status is REVIEW and not a.write_authorized for a in r.assessments));self.assertFalse(r.write_authorized)

    def test_no_implicit_midpoint(self):
        for a in self.assess().assessments:
            self.assertEqual(len(a.groups[0].candidates),5 if a.role=='JAR_MIDPOINT' else 2)
            self.assertIn('JAR_QUESTION_SPECIFIC_GROUP_DEFINITION_REQUIRED',a.diagnostics)

    def test_explicit_roles(self):
        expected={'JAR_UPPER':'Top 2 Box (NET)','JAR_MIDPOINT':'Slightly easy','JAR_LOWER':'Bottom 2 Box (NET)'}
        for a in self.assess((self.claim(),)).assessments:
            g=a.groups[0];self.assertTrue(g.category_inventory_consistent and g.template_header_consistent)
            self.assertEqual(len(g.candidates),1);r=g.candidates[0].record;self.assertIsInstance(r,SourceStatisticalRecord)
            self.assertEqual(r.response_label,expected[a.role]);self.assertIn('JAR_GROUP_CLAIM_APPROVAL_REQUIRED',a.diagnostics)
            self.assertEqual(r.identity.response_kind,ResponseKind.CATEGORY if a.role=='JAR_MIDPOINT' else ResponseKind.NET)

    def test_zero_preserved(self):
        a=next(a for a in self.assess((self.claim(),)).assessments if a.role=='JAR_MIDPOINT' and a.population.identity.column.header.product_code=='001')
        r=a.groups[0].candidates[0].record;self.assertIsInstance(r,SourceStatisticalRecord);self.assertEqual(r.value.normalized,Decimal(0))

    def test_printed_codes_preserved(self):
        for a in self.assess((self.claim(),)).assessments:
            self.assertEqual(a.printed_code_tokens,{'JAR_UPPER':('4','5'),'JAR_MIDPOINT':('3',),'JAR_LOWER':('1','2')}[a.role])

    def test_missing_export_no_arithmetic(self):
        items=(fixture(self.root/'missing.xlsx',True),);batch=parse_panels(items)
        r=assess_jar(self.item,self.template,items,batch,(self.claim(batch),))
        for a in r.assessments:
            if a.role=='JAR_LOWER': self.assertFalse(a.groups[0].candidates);self.assertIn('JAR_NO_EXPORTED_CANDIDATE',a.diagnostics)

    def test_inventory_mismatch(self):
        c=replace(self.claim(),upper_members=('Other','Very easy'))
        self.assertTrue(all('JAR_CATEGORY_INVENTORY_CONFLICT' in a.diagnostics for a in self.assess((c,)).assessments))

    def test_header_mismatch(self):
        c=replace(self.claim(),template_headers=('Other',*HEADERS[1:]))
        self.assertTrue(all('JAR_TEMPLATE_HEADER_CONFLICT' in a.diagnostics for a in self.assess((c,)).assessments if a.role=='JAR_UPPER'))

    def test_overlap_rejected(self):
        with self.assertRaisesRegex(ValueError,'JAR_OVERLAPPING_GROUPS'): replace(self.claim(),midpoint=LABELS[0].upper())

    def test_net_category_conflict(self):
        with self.assertRaisesRegex(ValueError,'JAR_NET_LABEL_CONFLICT'): replace(self.claim(),upper_export_label=LABELS[0])

    def test_missing_meaning(self):
        with self.assertRaises(ValueError): replace(self.claim(),meanings=('','Middle','Low'))

    def test_missing_evidence(self):
        with self.assertRaises(ValueError): replace(self.claim(),evidence_ids=())

    def test_stale_template(self):
        with self.assertRaisesRegex(ValueError,'JAR_FOREIGN_OR_DUPLICATE'): self.assess((replace(self.claim(),template_sha256='f'*64),))

    def test_foreign_panel(self):
        with self.assertRaisesRegex(ValueError,'JAR_FOREIGN_OR_DUPLICATE'): self.assess((replace(self.claim(),panel_sha256='f'*64),))

    def test_duplicate_claim(self):
        c=self.claim()
        with self.assertRaisesRegex(ValueError,'JAR_FOREIGN_OR_DUPLICATE'): self.assess((c,c))

    def test_exact_question(self):
        with self.assertRaisesRegex(ValueError,'JAR_FOREIGN_OR_DUPLICATE'): self.assess((replace(self.claim(),question_id='Q7.1'),))

    def test_source_linkage(self):
        r=self.assess((self.claim(),));idx=r.population.identity.source_index
        for a in r.assessments:
            for g in a.groups:
                for e in g.candidates:
                    ref=e.reference
                    if ref is None: raise AssertionError('Missing reference')
                    self.assertEqual(idx.resolve(ref),e);self.assertEqual(e.scope,g.base.base.scope);self.assertEqual(e.scope.question_id,'Q7')
                    self.assertEqual(e.metric,Metric.PERCENTAGE)

    def test_reordered_categories_do_not_change_choice(self):
        a=next(a for a in self.assess((self.claim(),)).assessments if a.role=='JAR_MIDPOINT');g=a.groups[0]
        other=_group(g.base,tuple(reversed(g.categories+g.nets)),a.role,a.raw_template_header,self.claim())
        self.assertEqual(other.candidates,g.candidates)

    def test_repeatability(self):
        c=self.claim();self.assertEqual(self.assess((c,)).assessments,self.assess((c,)).assessments)

    def test_changed_input(self):
        self.item.path.write_bytes(self.item.path.read_bytes()+b'changed')
        with self.assertRaises(InputValidationError): self.assess()
