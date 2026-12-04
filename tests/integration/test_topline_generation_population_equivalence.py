"""Population evidence tests using synthetic reporting templates and panels."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import Workbook, load_workbook
from app.skills.topline_generation import panel_parser as pp
from app.skills.topline_generation.base_extraction import BaseDefinition, BaseMetadata
from app.skills.topline_generation.contracts import BaseKind, Unit, ValidationState, ValueState
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, InputValidationError
from app.skills.topline_generation.template_parser import parse_template
from app.skills.topline_generation.population_equivalence import assess_population_equivalence, PopulationDefinition
from test_topline_generation_panel_parser import fixture
from test_topline_generation_template_parser import matrix

PASS, REVIEW, FAILED = ValidationState.PASS, ValidationState.REVIEW_REQUIRED, ValidationState.FAILED

class PopulationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup); cls.root=Path(tmp.name)
        cls.items=(fixture(cls.root/'panel.xlsx',panel=7),)
        cls.batch=pp.parse_panels(cls.items)
        if cls.batch.extraction_status is not PASS: raise AssertionError(cls.batch.issues)

    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.item=WorkbookInput(Path(tmp.name)/'template.xlsx',InputRole.TEMPLATE)
        self.wb=Workbook(); self.addCleanup(self.wb.close); self.ws=self.wb.active
        matrix(self.ws); self.ws['B1']='Synthetic integration'

    def parsed(self):
        self.wb.save(self.item.path); t=parse_template(self.item)
        self.assertEqual(t.extraction_status,PASS,t.issues); return t

    def assess(self,t=None,defs=(),batch=None,items=None):
        return assess_population_equivalence(self.item,t or self.parsed(),items or self.items,batch or self.batch,defs)

    def target(self,r):
        return next(a for a in r.assessments if a.numerical_destination_id==a.destination_id and a.question_id=='Q33.1' and a.candidates and a.identity.column.header.product_code=='001')

    def claim(self,r):
        a=self.target(r); c=a.candidates[0]; b=c.base
        return PopulationDefinition(r.identity.template.manifest.sha256,a.destination_id,a.context_destination_ids[0],c.reference,b.scope,b.kind,b.value.unit,b.weighting_id,('synthetic methodology',))

    def test_coverage(self):
        r=self.assess(); self.assertEqual(len(r.assessments),18); self.assertEqual(len(r.bases),6)
        self.assertEqual({a.destination_id for a in r.assessments},{d.destination_id for d in r.identity.template.catalog.records})

    def test_no_question_in_matrix_base(self):
        r=self.assess(); a=[a for a in r.assessments if a.question_id is None]; self.assertEqual(len(a),6)
        self.assertTrue(all(not x.candidates and 'QUESTION_BASE_CONTEXT_ASSOCIATION_REQUIRED' in x.diagnostics for x in a))

    def test_conditional_question(self):
        a=self.target(self.assess()); self.assertEqual(len(a.candidates),1)
        self.assertEqual(a.candidates[0].base.scope.condition_id,'exported-rt:eligible subset')
        self.assertEqual(a.candidates[0].base.value.normalized,5)
        self.assertTrue(a.candidates[0].total_product_tried)

    def test_banner_not_defaulted(self):
        a=self.target(self.assess()); self.assertFalse(a.template_banner); self.assertIn('TEMPLATE_BANNER_DEFINITION_REQUIRED',a.diagnostics)
        self.assertEqual(a.candidates[0].base.scope.banner_path,('CT:synthetic banner','CH:total product tried'))

    def test_equal_counts_not_shared(self):
        r=self.assess(); bases=[b for b in r.bases if b.base.scope.question_id=='Q15']; self.assertEqual(len(bases),2)
        self.assertEqual(bases[0].base.value.normalized,bases[1].base.value.normalized)
        self.assertNotEqual(bases[0].reference,bases[1].reference)
        self.assertTrue(all(a.status is REVIEW and not a.write_authorized for a in r.assessments))

    def test_no_question_fallback(self):
        self.ws['B11']='Q33 LIKING'; r=self.assess(); self.assertTrue(all(not a.candidates for a in r.assessments))

    def test_exact_panel_product(self):
        r=self.assess()
        for a in r.assessments:
            for c in a.candidates:
                self.assertEqual(c.base.scope.panel_id,a.identity.column.header.panel_id)
                self.assertIn(a.identity.column.header.product_code,c.product_codes)
                self.assertEqual(c.base.scope.question_id,a.question_id)

    def test_marker_inherits_parent(self):
        r=self.assess(); by={a.destination_id:a for a in r.assessments}
        for a in r.assessments:
            parent=by[a.numerical_destination_id]; self.assertEqual(a.candidates,parent.candidates); self.assertEqual(a.context_destination_ids,parent.context_destination_ids)

    def test_missing_metadata(self):
        t=self.parsed(); r=self.assess(t); a=self.target(r); d=self.claim(r); out=self.assess(t,(d,))
        found=next(x for x in out.assessments if x.destination_id==a.destination_id)
        self.assertFalse(found.definition_consistent); self.assertIn('SOURCE_POPULATION_METADATA_UNRESOLVED',found.diagnostics)

    def test_foreign_template_claim(self):
        t=self.parsed(); d=self.claim(self.assess(t))
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE'): self.assess(t,(replace(d,template_sha256='f'*64),))

    def test_duplicate_definition(self):
        t=self.parsed(); d=self.claim(self.assess(t))
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE'): self.assess(t,(d,d))

    def test_wrong_condition(self):
        t=self.parsed(); d=self.claim(self.assess(t))
        with self.assertRaisesRegex(ValueError,'POPULATION_DEFINITION_CONFLICT'): self.assess(t,(replace(d,scope=replace(d.scope,condition_id='different')),))

    def test_wrong_banner(self):
        t=self.parsed(); d=self.claim(self.assess(t))
        with self.assertRaisesRegex(ValueError,'POPULATION_DEFINITION_CONFLICT'): self.assess(t,(replace(d,scope=replace(d.scope,banner_path=('CH:other',))),))

    def test_wrong_weighting(self):
        t=self.parsed(); d=self.claim(self.assess(t))
        with self.assertRaisesRegex(ValueError,'POPULATION_DEFINITION_CONFLICT'): self.assess(t,(replace(d,weighting_id='other'),))

    def test_wrong_base_kind(self):
        t=self.parsed(); d=self.claim(self.assess(t))
        with self.assertRaisesRegex(ValueError,'POPULATION_DEFINITION_CONFLICT'): self.assess(t,(replace(d,kind=BaseKind.UNWEIGHTED_RESPONDENTS),))

    def test_wrong_context(self):
        t=self.parsed(); d=self.claim(self.assess(t))
        with self.assertRaisesRegex(ValueError,'POPULATION_DEFINITION_CONFLICT'): self.assess(t,(replace(d,context_destination_id=d.destination_id),))

    def test_cross_question_base(self):
        t=self.parsed(); r=self.assess(t); d=self.claim(r); b=next(b for b in r.bases if b.base.scope.question_id=='Q15')
        with self.assertRaisesRegex(ValueError,'POPULATION_DEFINITION_CONFLICT'): self.assess(t,(replace(d,source=b.reference,scope=b.base.scope),))

    def test_metadata_consistency_not_approval(self):
        item=self.items[0]; manifest=pp.inspect_workbook(item); discovery=pp.discover_panel_tables(item,manifest)
        banners=pp.extract_banners(item,manifest,pp.extract_panel_identities(item,manifest,discovery))
        table=next(t for t in banners.tables if t.identity.boundary.table_number==2 and t.identity.boundary.worksheet=='Tables')
        defs=tuple(BaseDefinition(2,c.semantic_key,'Eligible subset','synthetic eligible',BaseKind.UNWEIGHTED_RESPONDENTS,Unit.COUNT,'synthetic evidence') for c in table.columns)
        p=pp.parse_panel(item,base_metadata=BaseMetadata(manifest.file_id,defs)); self.assertEqual(p.extraction_status,PASS,p.issues)
        batch=replace(self.batch,panels=(p,)); t=self.parsed(); d=self.claim(self.assess(t,batch=batch)); r=self.assess(t,(d,),batch=batch)
        a=next(a for a in r.assessments if a.destination_id==d.destination_id)
        self.assertTrue(a.definition_consistent); self.assertEqual(a.status,REVIEW); self.assertFalse(a.write_authorized)

    def test_wrong_project_never_promoted(self):
        self.ws['B1']='Other project'; r=self.assess(); self.assertTrue(all(a.status is FAILED for a in r.assessments))

    def test_changed_template(self):
        t=self.parsed(); self.item.path.write_bytes(self.item.path.read_bytes()+b'changed')
        with self.assertRaises(InputValidationError): self.assess(t)

    def test_repeatability(self):
        t=self.parsed(); a=self.assess(t); b=self.assess(t); self.assertEqual(a.assessments,b.assessments); self.assertEqual(a.bases,b.bases)

    def test_alternative_banner_not_collapsed(self):
        with TemporaryDirectory() as tmp:
            item=fixture(Path(tmp)/'p.xlsx',panel=7); wb=load_workbook(item.path)
            for ws in (wb['Tables'],wb['Percents'],wb['Markers']):
                for row in range(1,ws.max_row+1):
                    tag=ws.cell(row,1).value
                    if tag=='CH':
                        ws.cell(row,5,'BUMO synthetic group'); ws.merge_cells(start_row=row,start_column=5,end_row=row,end_column=6)
                    elif tag in ('CL','RT','CP','RW','PV','RS','MK'):
                        for c in (3,4): ws.cell(row,c+2,ws.cell(row,c).value)
            wb.save(item.path); wb.close(); batch=pp.parse_panels((item,)); self.assertEqual(batch.extraction_status,PASS,batch.issues)
            a=self.target(self.assess(batch=batch,items=(item,)))
            self.assertEqual(len(a.candidates),2); self.assertEqual(sum(c.total_product_tried for c in a.candidates),1)
            self.assertEqual(len({c.base.value.normalized for c in a.candidates}),1)
            self.assertEqual(len({c.base.scope.banner_path for c in a.candidates}),2)
            self.assertIsNone(a.definition); self.assertEqual(a.status,REVIEW)
