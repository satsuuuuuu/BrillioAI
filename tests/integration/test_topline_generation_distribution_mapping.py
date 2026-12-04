"""Synthetic distribution evidence, independent metrics and omissions."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink
from app.skills.topline_generation.contracts import Metric, ResponseKind, SourceStatisticalRecord, ValidationState
from app.skills.topline_generation.destination_contracts import SectionKind
from app.skills.topline_generation.distribution_mapping import assess_distributions, _group
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole, InputValidationError
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.template_parser import parse_template

PASS, REVIEW = ValidationState.PASS, ValidationState.REVIEW_REQUIRED
DEFS = (
    ('P1. PRODUCT PREFERENCE', ('Preferred','Not Preferred')),
    ('Q15. OVERALL LIKING', ('Top 2 Box (NET)','Like extremely','Like very much','Like slightly','Neither like nor dislike','Dislike slightly','Dislike very much','Dislike extremely','Bottom 2 Box (NET)')),
    ('Q39. PURCHASE INTENTION', ('Top 2 Box (NET)','I definitely would buy it','I probably would buy it','I might or might not buy it','I probably would not buy it','I definitely would not buy it','Bottom 2 Box (NET)')),
)

def panel(path, missing_net=False):
    wb=Workbook(); idx=wb.active; idx.title='Contents'; idx.append(['Table name','Percents','Markers','Rows']); idx.append([None,'(Tables) Project: Synthetic integration - Panel 7'])
    for n,(title,_) in enumerate(DEFS,1): idx.append([f'Table {n}','Percents','Markers',title])
    for j,name in enumerate(('Tables','Percents','Markers'),1):
        ws=wb.create_sheet(name); ws.append(['JH','Project: Synthetic integration - Panel 7'])
        for n,(title,labels) in enumerate(DEFS,1):
            ws.append(['BL']); ws.append(['TB','Return to contents sheet']); c=idx.cell(n+2,j); c.hyperlink=Hyperlink(ref=c.coordinate,location=f'{name}!B{ws.max_row}')
            ws.append(['VT',title]); ws.append(['CT',f'Table {n}',None,'Synthetic banner']); ws.append(['CH',None,'Total Product Tried']); ws.merge_cells(start_row=ws.max_row,start_column=3,end_row=ws.max_row,end_column=4)
            ws.append(['CL','Total Interviews','Prototype (Code 001)','Control (Code 002)']); ws.append(['RT','Total Interviews',10,10]); ws.append(['CP',None,'%','%'])
            for i,label in enumerate(labels):
                if missing_net and label=='Bottom 2 Box (NET)': continue
                # Deliberately independent exported frequency and percentage evidence.
                counts=(0,2) if i==1 else (3,4); percentages=(0,21.25) if i==1 else (31.25,41.25)
                if name=='Tables': ws.append(['RW',label,*counts])
                ws.append(['PV',None if name=='Tables' else label,*percentages])
            if n>1:
                for label,values in [('Mean score',(4.2,3.1)),('Standard deviation',(1.2,1.1)),('Standard error',(.3,.4))]: ws.append(['RS',label,*values])
            ws.append(['FT','90% lower case or +, 95% UPPER CASE or ++'])
    wb.save(path);wb.close();return WorkbookInput(path,InputRole.PANEL)


def template(path, omit=True):
    wb=Workbook(); wb.remove(wb.active)
    for n,(title,labels) in enumerate(DEFS,1):
        w=wb.create_sheet(f'Report {n}'); w['B1']='Synthetic integration'; w['B2']=title; w['B3']='Table 9'; w['C3']='PRODUCT TRIED'; w.merge_cells('C3:D3'); w['C4']='PANEL 7: Group A'; w.merge_cells('C4:D4'); w['C5']='Prototype (CODE001)'; w['D5']='Control (002)'; w['C6']='(A)';w['D6']='(b)';w['B8']='All respondents'
        for c in (3,4): w.cell(8,c,10).number_format='0';w.cell(9,c,'%')
        r=10
        for label in labels:
            if omit and label=='I definitely would not buy it': continue
            w.cell(r,2,label)
            for c in (3,4): w.cell(r,c,0).number_format='0';w.cell(r+1,c,0).number_format='0.0'
            r+=2
        if n>1:
            for label in ('Mean score','Standard deviation','Standard error'):
                w.cell(r,2,label)
                for c in (3,4): w.cell(r,c,1).number_format='0.00'
                r+=1
        w.cell(r,2,'90% lower case or +, 95% UPPER CASE or ++')
    wb.save(path);wb.close();return WorkbookInput(path,InputRole.TEMPLATE)


class DistributionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup); cls.items=(panel(Path(tmp.name)/'p.xlsx'),);cls.batch=parse_panels(cls.items)
        if cls.batch.extraction_status is not PASS: raise AssertionError(cls.batch.issues)

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.item=template(self.root/'t.xlsx');self.template=parse_template(self.item)
        self.assertEqual(self.template.extraction_status,PASS,self.template.issues)

    def assess(self): return assess_distributions(self.item,self.template,self.items,self.batch)
    def find(self,result,metric,section=SectionKind.PREFERENCE,label=None,code='001'):
        return next(a for a in result.assessments if a.section is section and a.request.metric is metric and a.request.product_code==code and (label is None or a.request.response_label==label))

    def test_coverage(self):
        r=self.assess(); self.assertEqual(len(r.assessments),86);self.assertTrue(all(len(a.groups)==1 and len(a.groups[0].candidates)==1 for a in r.assessments))
    def test_no_write(self):
        r=self.assess();self.assertEqual(r.status,REVIEW);self.assertFalse(r.write_authorized);self.assertTrue(all(a.status is REVIEW and not a.write_authorized for a in r.assessments))
    def test_frequency_percentage_independent(self):
        r=self.assess();a=self.find(r,Metric.FREQUENCY,label='Preferred',code='002');b=self.find(r,Metric.PERCENTAGE,label='Preferred',code='002');x=a.groups[0].candidates[0];y=b.groups[0].candidates[0];self.assertNotEqual(x.key,y.key);self.assertEqual(x.record.value.normalized,Decimal(4));self.assertEqual(y.record.value.normalized,Decimal('41.25'));self.assertEqual(x.record.provenance[0].worksheet,'Tables');self.assertEqual(y.record.provenance[0].worksheet,'Percents')
    def test_zero_preserved(self):
        a=self.find(self.assess(),Metric.FREQUENCY,label='Not Preferred');self.assertEqual(a.groups[0].candidates[0].record.value.normalized,Decimal(0))
    def test_shared_preference_unresolved(self):
        a=self.find(self.assess(),Metric.BASE);self.assertIn('SHARED_SUBJECT_DEFINITION_REQUIRED',a.diagnostics);self.assertEqual(a.status,REVIEW)
    def test_base_reference(self):
        a=self.find(self.assess(),Metric.BASE);g=a.groups[0];self.assertEqual(g.candidates[0].reference,g.base.reference)
    def test_net_not_category(self):
        a=self.find(self.assess(),Metric.PERCENTAGE,SectionKind.OVERALL_LIKING,'Top 2 Box (NET)');self.assertEqual(a.groups[0].candidates[0].record.identity.response_kind,ResponseKind.NET);self.assertIn('DISTRIBUTION_EXPORTED_NET_MEMBERSHIP_REQUIRED',a.diagnostics)
    def test_descriptive_stats(self):
        r=self.assess();
        for metric in (Metric.MEAN,Metric.STANDARD_DEVIATION,Metric.STANDARD_ERROR):
            a=self.find(r,metric,SectionKind.OVERALL_LIKING);self.assertEqual(a.groups[0].candidates[0].metric,metric);self.assertIn('DISTRIBUTION_SCALE_AND_STATISTIC_DEFINITION_REQUIRED',a.diagnostics)
    def test_omission_inventory(self):
        r=self.assess();self.assertEqual(len(r.omissions),4);self.assertTrue(all(o.source.record.response_label=='I definitely would not buy it' for o in r.omissions));self.assertEqual({o.source.metric for o in r.omissions},{Metric.FREQUENCY,Metric.PERCENTAGE})
    def test_omission_diagnostic(self):
        r=self.assess();self.assertTrue(all(('DISTRIBUTION_SOURCE_RESPONSE_OMISSION_REVIEW' in a.diagnostics)==(a.section is SectionKind.PURCHASE_INTENTION) for a in r.assessments))
    def test_complete_template_no_omission(self):
        item=template(self.root/'complete.xlsx',False);r=assess_distributions(item,parse_template(item),self.items,self.batch);self.assertEqual(len(r.assessments),90);self.assertFalse(r.omissions)
    def test_missing_net_no_arithmetic(self):
        items=(panel(self.root/'missing.xlsx',True),);r=assess_distributions(self.item,self.template,items,parse_panels(items));a=self.find(r,Metric.PERCENTAGE,SectionKind.OVERALL_LIKING,'Bottom 2 Box (NET)');self.assertFalse(a.groups[0].candidates);self.assertIn('DISTRIBUTION_NO_EXACT_EXPORTED_CANDIDATE',a.diagnostics)
    def test_missing_label_no_fuzzy_match(self):
        r=self.assess();a=self.find(r,Metric.PERCENTAGE,label='Preferred');g=a.groups[0];idx=r.population.identity.source_index;other=_group(g.base,idx.resolve(g.base.reference),g.candidates,replace(a.request,response_label='Prefer'));self.assertFalse(other.candidates)
    def test_duplicate_candidates_preserved(self):
        r=self.assess();a=self.find(r,Metric.PERCENTAGE,label='Preferred');g=a.groups[0];other=_group(g.base,r.population.identity.source_index.resolve(g.base.reference),g.candidates*2,a.request);self.assertEqual(len(other.candidates),2);self.assertIn('DISTRIBUTION_MULTIPLE_EXPORTED_CANDIDATES',other.diagnostics)
    def test_cross_scope_rejected(self):
        r=self.assess();a=self.find(r,Metric.PERCENTAGE,label='Preferred');b=self.find(r,Metric.PERCENTAGE,label='Preferred',code='002');g=a.groups[0]
        with self.assertRaisesRegex(ValueError,'BASE_SCOPE_MISMATCH'): _group(g.base,r.population.identity.source_index.resolve(g.base.reference),b.groups[0].candidates,a.request)
    def test_exact_reference(self):
        r=self.assess();idx=r.population.identity.source_index
        for a in r.assessments:
            for g in a.groups:
                for e in g.candidates:
                    self.assertIsNotNone(e.reference);self.assertEqual(idx.resolve(e.reference),e);self.assertEqual(e.scope,g.base.base.scope)
    def test_repeatability(self): self.assertEqual(self.assess().assessments,self.assess().assessments)
    def test_changed_input(self):
        self.item.path.write_bytes(self.item.path.read_bytes()+b'changed')
        with self.assertRaises(InputValidationError): self.assess()
