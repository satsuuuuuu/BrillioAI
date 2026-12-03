"""Integrated synthetic fixture. Expected results are specified independently."""
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink
from app.skills.topline_generation import panel_parser as pp
from app.skills.topline_generation.contracts import Metric, MarkerState, ValidationState, ValueState
from app.skills.topline_generation.input_validation import InputRole, InputLimits, WorkbookInput

PASS = ValidationState.PASS
REVIEW = ValidationState.REVIEW_REQUIRED
FAILED = ValidationState.FAILED


def fixture(path, panel=1, project='Synthetic integration', fault=None, reverse=False):
    wb = Workbook()
    index = wb.active
    index.title = 'Contents'
    index.append(['Table name','Percents','Markers','Rows'])
    index.append([None,f'(Tables) Project: {project} - Panel {panel}'])
    # Distinct conditional and unconditional questions with deliberately
    # different denominators. No confidential data or real product codes.
    definitions = [
        ('Q15', 'Total Interviews', (10,10), (8,4), (80,40), (6.2,4.8), 'B'),
        ('Q33.1', 'Eligible subset', (5,8), (0,4), (0,50), (2.5,4.5), 'b'),
        ('P1', 'Total Interviews', (10,10), (6,4), (60,40), None, None),
    ]
    for n, (q,*_) in enumerate(definitions, 1):
        index.append([f'Table {n}','Percents','Markers',q+' Synthetic'])
    for sidx, name in enumerate(('Tables','Percents','Markers'), 1):
        ws = wb.create_sheet(name)
        ws.append(['JH', f'Project: {project} - Panel {panel}'])
        for n,(q, label,bases,counts,pcts,means,mark) in enumerate(definitions, 1):
            flip = reverse and name == 'Markers'
            def pair(values): return list(reversed(values)) if flip else list(values)
            ws.append(['BL'])
            ws.append(['TB','Return to contents sheet'])
            index.cell(n+2,sidx).hyperlink=Hyperlink(ref=index.cell(n+2,sidx).coordinate,location=f'{name}!B{ws.max_row}')
            ws.append(['VT',q+' Synthetic'])
            ws.append(['CT',f'Table {n}',None,'Synthetic banner'])
            ws.append(['CH',None,'Total Product Tried'])
            ws.merge_cells(start_row=ws.max_row,start_column=3,end_row=ws.max_row,end_column=4)
            ws.append(['CL',label,*pair(('Prototype (Code 001)','Control (Code 002)'))])
            ws.append(['RT',label,*pair(bases)])
            if fault=='base' and name=='Percents' and n==2: ws.cell(ws.max_row,3,7)
            ws.append(['CP',None,'%','%'])
            for response, nums, perc in [('Selected',counts,pcts),('Not selected',tuple(b-c for b,c in zip(bases,counts)),tuple(100-p for p in pcts))]:
                if name=='Tables': ws.append(['RW',response,*pair(nums)])
                ws.append(['PV',None if name=='Tables' else response,*pair(perc)])
                if fault=='stat' and name=='Percents' and n==1 and response=='Selected': ws.cell(ws.max_row,3,79)
                if mark and response=='Selected' and name in ('Tables','Markers'):
                    ws.append(['MK',None,*pair((mark,None))])
                    if fault=='marker' and name=='Markers' and n==1: ws.cell(ws.max_row,3,'b')
            if means is not None:
                for stat,values in [('Mean score',means),('Standard deviation',(1.0,1.1)),('Standard error',(.3,.4))]:
                    ws.append(['RS',stat,*pair(values)])
            ws.append(['FT','90% lower case or +, 95% UPPER CASE or ++'])
    if fault=='structure': wb['Tables'].cell(wb['Tables'].max_row,1,'BL')
    wb.save(path)
    wb.close()
    return WorkbookInput(path,InputRole.PANEL)


class PanelParserIntegrationTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)

    def make(self,name='panel.xlsx',**kwargs): return fixture(self.root/name,**kwargs)

    def run_panel(self,**kwargs): return pp.parse_panel(self.make(**kwargs))

    def find(self, result, q, metric, product='001', label=None):
        return next(w.canonical for w in result.catalog.statistics if w.canonical.identity.scope.question_id==q
                    and w.canonical.identity.metric is metric and w.canonical.identity.scope.subject_id==product
                    and (label is None or w.canonical.identity.response_id==label))

    def test_full_pipeline_expected_values(self):
        item=self.make();before=sha256(item.path.read_bytes()).hexdigest()
        r=pp.parse_panel(item)
        self.assertEqual(r.extraction_status,PASS,r.issues)
        self.assertEqual(r.status,REVIEW)
        self.assertEqual((len(r.catalog.bases),len(r.catalog.statistics),len(r.catalog.significance)),(6,36,24))
        self.assertEqual(len(r.stages),9)
        self.assertTrue(r.fingerprint_verified)
        self.assertEqual(before,sha256(item.path.read_bytes()).hexdigest())
        self.assertEqual(self.find(r,'Q15',Metric.FREQUENCY,label='selected').value.normalized,Decimal(8))
        self.assertEqual(self.find(r,'Q15',Metric.PERCENTAGE,label='selected').value.normalized,Decimal(80))
        self.assertEqual(self.find(r,'Q15',Metric.MEAN).value.normalized,Decimal('6.2'))
        self.assertEqual(self.find(r,'P1',Metric.PERCENTAGE,label='selected').value.normalized,Decimal(60))

    def test_conditional_zero_and_base(self):
        r=self.run_panel();s=self.find(r,'Q33.1',Metric.PERCENTAGE,label='selected')
        self.assertEqual(s.value.state,ValueState.PRESENT)
        self.assertEqual(s.value.normalized,Decimal(0));self.assertEqual(s.base.value.normalized,Decimal(5))
        self.assertNotEqual(s.base.scope.condition_id,self.find(r,'Q15',Metric.PERCENTAGE,label='selected').base.scope.condition_id)

    def test_marker_states_and_reorder(self):
        r=self.run_panel(reverse=True);self.assertEqual(r.extraction_status,PASS,r.issues)
        markers={x.canonical.statistical_record_id:x.canonical for x in r.catalog.significance}
        for q,token in [('Q15','B'),('Q33.1','b')]:
            a=self.find(r,q,Metric.PERCENTAGE,label='selected');b=self.find(r,q,Metric.PERCENTAGE,product='002',label='selected')
            self.assertEqual(markers[a.record_id].raw_marker,token)
            self.assertEqual(markers[b.record_id].state,MarkerState.VERIFIED_BLANK)
            self.assertEqual(markers[self.find(r,q,Metric.MEAN).record_id].state,MarkerState.ABSENT)

    def test_primary_source_coordinates(self):
        r=self.run_panel()
        self.assertEqual(self.find(r,'Q15',Metric.FREQUENCY,label='selected').provenance[0].worksheet,'Tables')
        self.assertEqual(self.find(r,'Q15',Metric.PERCENTAGE,label='selected').provenance[0].worksheet,'Percents')
        self.assertEqual(self.find(r,'Q15',Metric.FREQUENCY,label='selected').provenance[0].coordinate,'C10')
        self.assertEqual(self.find(r,'Q15',Metric.PERCENTAGE,label='selected').provenance[0].coordinate,'C10')

    def test_repeatable(self):
        item=self.make();a=pp.parse_panel(item);b=pp.parse_panel(item)
        self.assertEqual(a.catalog,b.catalog)
        self.assertEqual(a.issues,b.issues)

    def test_invalid_input(self):
        p=self.root/'bad.xlsx';p.write_bytes(b'not a workbook')
        r=pp.parse_panel(WorkbookInput(p,InputRole.PANEL))
        self.assertEqual(r.extraction_status,FAILED);self.assertIsNone(r.catalog)
        self.assertEqual([s.stage for s in r.stages],['input_validation'])

    def test_template_role(self):
        item=self.make();r=pp.parse_panel(WorkbookInput(item.path,InputRole.TEMPLATE))
        self.assertEqual(r.extraction_status,FAILED);self.assertEqual(r.issues[0].code,'INVALID_INPUT_ROLES')

    def test_structural_block(self):
        r=self.run_panel(fault='structure');self.assertIsNone(r.catalog)
        self.assertEqual([s.stage for s in r.stages],['input_validation','table_discovery','fingerprint_verification'])
        self.assertTrue(r.fingerprint_verified)

    def test_base_conflict_blocks_statistics(self):
        r=self.run_panel(fault='base');self.assertEqual(r.extraction_status,REVIEW)
        self.assertIsNone(r.catalog);self.assertNotIn('statistical_extraction',[s.stage for s in r.stages])

    def test_stat_conflict_blocks_significance(self):
        r=self.run_panel(fault='stat');self.assertEqual(r.extraction_status,REVIEW)
        self.assertIsNone(r.catalog);self.assertNotIn('significance_extraction',[s.stage for s in r.stages])

    def test_marker_conflict_blocks_consolidation(self):
        r=self.run_panel(fault='marker');self.assertEqual(r.extraction_status,REVIEW)
        self.assertIsNone(r.catalog);self.assertNotIn('record_deduplication',[s.stage for s in r.stages])

    def test_unexpected_error_redacted(self):
        with mock.patch.object(pp,'extract_banners',side_effect=RuntimeError('private value')):
            r=self.run_panel()
        self.assertEqual(r.extraction_status,FAILED);self.assertIsNone(r.catalog)
        self.assertNotIn('private value',repr(r.issues));self.assertEqual(r.issues[-1].code,'UNEXPECTED_STAGE_ERROR')

    def test_final_fingerprint_failure(self):
        item=self.make();original=pp.consolidate_records
        def change(*args):
            result=original(*args);item.path.write_bytes(item.path.read_bytes()+b'changed');return result
        with mock.patch.object(pp,'consolidate_records',side_effect=change):r=pp.parse_panel(item)
        self.assertEqual(r.extraction_status,FAILED);self.assertFalse(r.fingerprint_verified);self.assertIsNone(r.catalog)

    def test_valid_panel_set(self):
        r=pp.parse_panels((self.make('a.xlsx'),self.make('b.xlsx',panel=2)))
        self.assertEqual(r.extraction_status,PASS,r.issues);self.assertEqual(r.status,REVIEW);self.assertEqual(len(r.catalogs),2)

    def test_duplicate_content(self):
        a=self.make();r=pp.parse_panels((a,a))
        self.assertEqual(r.catalogs,());self.assertIn('DUPLICATE_CONTENT',[i.code for i in r.issues])

    def test_duplicate_panel_identity(self):
        r=pp.parse_panels((self.make('a.xlsx'),self.make('b.xlsx',reverse=True)))
        self.assertEqual(r.catalogs,());self.assertIn('DUPLICATE_PANEL_IDENTITY',[i.code for i in r.issues])

    def test_inconsistent_projects(self):
        r=pp.parse_panels((self.make('a.xlsx'),self.make('b.xlsx',panel=2,project='Other')))
        self.assertEqual(r.catalogs,());self.assertIn('PROJECT_SET_CONFLICT',[i.code for i in r.issues])

    def test_batch_limits_and_empty(self):
        a=self.make();self.assertEqual(pp.parse_panels(()).extraction_status,FAILED)
        self.assertEqual(pp.parse_panels((a,a),InputLimits(max_inputs=1)).extraction_status,FAILED)

    def test_batch_boundary_reverify(self):
        a=self.make('a.xlsx');b=self.make('b.xlsx',panel=2);original=pp.parse_panel
        def change(item,*args):
            result=original(item,*args)
            if item==b:a.path.write_bytes(a.path.read_bytes()+b'changed')
            return result
        with mock.patch.object(pp,'parse_panel',side_effect=change):r=pp.parse_panels((a,b))
        self.assertEqual(r.extraction_status,FAILED);self.assertEqual(r.catalogs,());self.assertIsNone(r.panels[0].catalog)

    def test_explicit_shared_preference_base(self):
        from app.skills.topline_generation.base_extraction import BaseDefinition, BaseMetadata
        from app.skills.topline_generation.contracts import BaseKind, Unit, SubjectKind
        item=self.make();manifest=pp.inspect_workbook(item)
        discovery=pp.discover_panel_tables(item,manifest)
        identities=pp.extract_panel_identities(item,manifest,discovery)
        banners=pp.extract_banners(item,manifest,identities)
        table=next(t for t in banners.tables if t.identity.boundary.table_number==3 and t.identity.boundary.worksheet=='Tables')
        definitions=tuple(BaseDefinition(3,c.semantic_key,'Total Interviews','shared eligible',BaseKind.UNWEIGHTED_RESPONDENTS,Unit.COUNT,'synthetic definition',shared_group_id='synthetic preference group') for c in table.columns)
        r=pp.parse_panel(item,base_metadata=BaseMetadata(manifest.file_id,definitions))
        self.assertEqual(r.extraction_status,PASS,r.issues)
        self.assertEqual(len(r.catalog.bases),5)
        a=self.find(r,'P1',Metric.FREQUENCY,label='selected');b=self.find(r,'P1',Metric.FREQUENCY,product='002',label='selected')
        self.assertEqual(a.base.base_id,b.base.base_id)
        self.assertEqual(a.base.scope.subject_kind,SubjectKind.SHARED_GROUP)
        self.assertEqual(a.base.value.normalized,Decimal(10))

    def test_explicit_comparison_metadata_propagates(self):
        from app.skills.topline_generation.significance_extraction import ComparisonDefinition, ComparisonMetadata
        item=self.make();manifest=pp.inspect_workbook(item)
        discovery=pp.discover_panel_tables(item,manifest)
        identities=pp.extract_panel_identities(item,manifest,discovery)
        banners=pp.extract_banners(item,manifest,identities)
        table=next(t for t in banners.tables if t.identity.boundary.table_number==1 and t.identity.boundary.worksheet=='Markers')
        a,b=table.columns
        definition=ComparisonDefinition(1,a.semantic_key,'B',(b.semantic_key,),'synthetic comparison','synthetic evidence')
        r=pp.parse_panel(item,comparison_metadata=ComparisonMetadata(manifest.file_id,(definition,)))
        self.assertEqual(r.extraction_status,PASS,r.issues)
        stat=self.find(r,'Q15',Metric.PERCENTAGE,label='selected')
        marker=next(x.canonical for x in r.catalog.significance if x.canonical.statistical_record_id==stat.record_id)
        self.assertEqual(marker.referenced_subject_ids,('002',))
        self.assertEqual(r.status,REVIEW)

    def test_independent_source_audit(self):
        from scripts.validate_topline_panel_parser import audit_source
        from dataclasses import replace
        item=self.make();r=pp.parse_panel(item);checks,errors=audit_source(item,r)
        self.assertEqual(checks['numeric'],42);self.assertEqual(checks['marker'],8)
        self.assertFalse(errors)
        s=r.catalog.statistics[0]
        changed=replace(s.canonical,value=replace(s.canonical.value,normalized=Decimal('99')))
        altered=replace(r,catalog=replace(r.catalog,statistics=(replace(s,canonical=changed),*r.catalog.statistics[1:])))
        _,errors=audit_source(item,altered)
        self.assertEqual(errors['NUMERIC_SOURCE_MISMATCH'],1)
