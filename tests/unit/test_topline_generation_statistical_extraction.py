"""Synthetic product-test exports; no reference project data included."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from io import BytesIO

from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink

from app.skills.topline_generation.contracts import Metric, ResponseKind, Unit, ValueState, ValidationState, BaseKind, SubjectKind
from app.skills.topline_generation.input_validation import InputRole, WorkbookInput, inspect_workbook, verify_fingerprint, InputValidationError
from app.skills.topline_generation.table_discovery import SHEETS, discover_panel_tables
from app.skills.topline_generation.identity_extraction import extract_panel_identities
from app.skills.topline_generation.banner_extraction import extract_banners
from app.skills.topline_generation.base_extraction import extract_bases, BaseDefinition, BaseMetadata
from app.skills.topline_generation.statistical_extraction import extract_statistics


class StatisticalExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'synthetic.xlsx'
        self.wb=Workbook(); self.addCleanup(self.wb.close)
        index=self.wb.active;index.title='Contents'
        index.append(['Table name','Percents','Markers','Rows'])
        index.append([None,'(Tables) Project: Synthetic - Panel 7'])
        index.append(['Table 1','Percents','Markers','Q33.1 Synthetic'])
        for j,name in enumerate(SHEETS,1):
            ws=self.wb.create_sheet(name)
            for r in [['JH','Project: Synthetic - Panel 7'],['BL'],['TB','Return to contents sheet'],
                      ['VT','Q33.1 Synthetic'],['CT','Table 1',None,'Synthetic banner'],
                      ['CH',None,'TOTAL PRODUCT TRIED'],['CL','Total eligible','Prototype (Code 001)','Control (Code 002)'],
                      ['RT','Total eligible',10,20],['CP',None,'%','%']]: ws.append(r)
            ws.merge_cells('C6:D6')
            for label,counts,pcts in [(' Top 2 Box (NET)',(8,10),(80,50)),('Like extremely',(3,4),(30,20)),('Like very much',(5,6),(50,30)),('Dislike extremely',(0,0),(0,0))]:
                if name=='Tables': ws.append(['RW',label,*counts])
                ws.append(['PV',None if name=='Tables' else label,*pcts])
            for label,values in [('Mean score',(5.2,4.4)),('Standard deviation',(1.2,1.1)),('Standard error',(.38,.25))]: ws.append(['RS',label,*values])
            ws.append(['FT','Synthetic footer'])
            index.cell(3,j).hyperlink=Hyperlink(ref=index.cell(3,j).coordinate,location=f'{name}!B3')

    def rows(self,sheet,tag,label=None):
        ws=self.wb[sheet]
        return [r for r in range(1,ws.max_row+1) if ws.cell(r,1).value==tag and (label is None or ws.cell(r,2).value==label)]

    def set_metric(self,tag,label,col,value):
        for name in SHEETS:
            if tag=='PV' and name=='Tables':
                r=self.rows(name,'RW',label)[0]+1
            else:
                found=self.rows(name,tag,label)
                if not found: continue
                r=found[0]
            self.wb[name].cell(r,col).value=value

    def prepare(self,metadata=False,transform=None):
        self.wb.save(self.path)
        i=WorkbookInput(self.path,InputRole.PANEL);m=inspect_workbook(i)
        d=discover_panel_tables(i,m);self.assertEqual(d.status,ValidationState.PASS,d.issues)
        a=extract_panel_identities(i,m,d);self.assertEqual(a.status,ValidationState.PASS,a.issues)
        b=extract_banners(i,m,a);self.assertEqual(b.status,ValidationState.PASS,b.issues)
        meta=None
        if metadata:
            t=next(t for t in b.tables if t.identity.boundary.worksheet=='Tables')
            defs=tuple(BaseDefinition(1,c.semantic_key,'Total eligible','approved-condition',BaseKind.UNWEIGHTED_RESPONDENTS,Unit.COUNT,'synthetic-evidence') for c in t.columns)
            if transform: defs=transform(defs)
            meta=BaseMetadata(m.file_id,defs)
        bases=extract_bases(i,m,b,metadata=meta)
        return i,m,b,bases

    def run_stats(self,**kwargs):
        i,m,b,base=self.prepare(**kwargs)
        r=extract_statistics(i,m,b,base);verify_fingerprint(i,m);return r

    def find(self,r,metric,label=None,product='001'):
        return next(x for x in r.records if x.identity.metric is metric and x.identity.scope.subject_id==product and (label is None or x.identity.response_id==label))

    def issue(self,r,code): self.assertIn(code,{x.code for x in r.issues})

    def test_primary_sources_and_counts(self):
        r=self.run_stats();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        self.assertEqual(len(r.records),22);self.assertEqual(len(r.observations),50)
        f=self.find(r,Metric.FREQUENCY,'like extremely');p=self.find(r,Metric.PERCENTAGE,'like extremely')
        self.assertEqual(f.provenance[0].worksheet,'Tables');self.assertEqual(p.provenance[0].worksheet,'Percents')
        self.assertEqual(f.value.normalized,3);self.assertEqual(p.value.normalized,30)
        self.assertEqual(f.identity.scope.question_id,'Q33.1');self.assertEqual(f.base.value.normalized,10)

    def test_net_category_and_scale_not_inferred(self):
        r=self.run_stats();net=self.find(r,Metric.PERCENTAGE,'top 2 box (net)');cat=self.find(r,Metric.PERCENTAGE,'like extremely')
        self.assertEqual(net.identity.response_kind,ResponseKind.NET);self.assertEqual(cat.identity.response_kind,ResponseKind.CATEGORY)
        self.assertIsNone(cat.identity.scale_id);self.assertFalse(any(x.identity.response_id=='top box' for x in r.records))
        self.assertEqual(net.response_label,' Top 2 Box (NET)')

    def test_scores_and_provenance(self):
        r=self.run_stats()
        for metric,value in [(Metric.MEAN,'5.2'),(Metric.STANDARD_DEVIATION,'1.2'),(Metric.STANDARD_ERROR,'0.38')]:
            s=self.find(r,metric);self.assertEqual(s.value.normalized,Decimal(value));self.assertEqual(s.value.unit,Unit.SCALE_POINT)
            self.assertEqual(s.provenance[0].worksheet,'Percents');self.assertEqual({p.worksheet for p in s.provenance},set(SHEETS))

    def test_zero_preserved(self):
        r=self.run_stats();x=self.find(r,Metric.PERCENTAGE,'dislike extremely');self.assertEqual(x.value.state,ValueState.PRESENT);self.assertEqual(x.value.normalized,0)

    def test_reporting_metadata_separate(self):
        r=self.run_stats(metadata=True);self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues);self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)
        self.assertEqual(self.find(r,Metric.MEAN).identity.scope.condition_id,'approved-condition');self.issue(r,'REPORTING_METADATA_REQUIRED')

    def test_unknown_frequency_methodology(self):
        r=self.run_stats();self.assertEqual(self.find(r,Metric.FREQUENCY,'like extremely').value.unit,Unit.UNKNOWN)

    def test_percentage_not_automatically_scaled(self):
        self.set_metric('PV','Like extremely',3,.5);r=self.run_stats();x=self.find(r,Metric.PERCENTAGE,'like extremely');self.assertEqual(x.value.normalized,Decimal('0.5'));self.assertEqual(x.value.unit,Unit.PERCENT)

    def test_proportion_explicit(self):
        for name in SHEETS:
            self.wb[name]['C9']='proportion';self.wb[name]['D9']='proportion'
        for label,values in [(' Top 2 Box (NET)',(.8,.5)),('Like extremely',(.3,.2)),('Like very much',(.5,.3))]:
            for col,v in enumerate(values,3): self.set_metric('PV',label,col,v)
        r=self.run_stats();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues);self.assertEqual(self.find(r,Metric.PERCENTAGE,'like extremely').value.unit,Unit.PROPORTION)

    def test_invalid_percent_range(self):
        self.set_metric('PV','Like extremely',3,101);r=self.run_stats();self.issue(r,'STATISTIC_INVALID');self.assertEqual(self.find(r,Metric.PERCENTAGE,'like extremely').value.state,ValueState.INVALID)

    def test_missing_not_zero(self):
        self.set_metric('PV','Like extremely',3,None);r=self.run_stats();self.issue(r,'STATISTIC_MISSING');self.assertIsNone(self.find(r,Metric.PERCENTAGE,'like extremely').value.normalized)

    def test_suppression(self):
        self.set_metric('PV','Like extremely',3,'suppressed');r=self.run_stats();self.issue(r,'STATISTIC_SUPPRESSED');self.assertEqual(self.find(r,Metric.PERCENTAGE,'like extremely').value.state,ValueState.SUPPRESSED)

    def test_formula_rejected(self):
        self.set_metric('RS','Mean score',3,'=1+1');r=self.run_stats();self.issue(r,'STATISTIC_INVALID')

    def test_negative_mean_not_assumed_invalid(self):
        self.set_metric('RS','Mean score',3,-1.5);r=self.run_stats();self.assertEqual(self.find(r,Metric.MEAN).value.normalized,Decimal('-1.5'));self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)

    def test_negative_sd_rejected(self):
        self.set_metric('RS','Standard deviation',3,-1);r=self.run_stats();self.issue(r,'STATISTIC_INVALID')

    def test_copy_conflict(self):
        self.wb['Markers'].cell(self.rows('Markers','PV','Like extremely')[0],3,31);r=self.run_stats();self.issue(r,'STATISTIC_COPY_CONFLICT');self.assertFalse(any(x.identity.metric is Metric.PERCENTAGE and x.identity.response_id=='like extremely' and x.identity.scope.subject_id=='001' for x in r.records))

    def test_reordered_columns(self):
        ws=self.wb['Markers']
        for row in range(7,ws.max_row):
            a,b=ws.cell(row,3),ws.cell(row,4);a.value,b.value=b.value,a.value
        r=self.run_stats();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)

    def test_missing_primary(self):
        ws=self.wb['Percents'];ws.delete_rows(self.rows('Percents','PV','Like extremely')[0]);r=self.run_stats();self.issue(r,'PRIMARY_SOURCE_NOT_UNIQUE')

    def test_duplicate_rows(self):
        ws=self.wb['Percents'];r0=self.rows('Percents','PV','Like extremely')[0];ws.insert_rows(r0);ws.cell(r0,1,'PV');ws.cell(r0,2,'Like extremely');ws.cell(r0,3,30);ws.cell(r0,4,20)
        r=self.run_stats();self.issue(r,'DUPLICATE_STATISTIC_ROW')

    def test_missing_unit(self):
        for name in SHEETS: self.wb[name]['C9']=None
        r=self.run_stats();self.issue(r,'PERCENT_UNIT_UNRESOLVED')

    def test_zero_denominator(self):
        for name in SHEETS: self.wb[name]['C8']=0
        r=self.run_stats();self.issue(r,'ZERO_DENOMINATOR');self.assertEqual(self.find(r,Metric.MEAN).base.value.normalized,0)

    def test_unresolved_base_blocks(self):
        for name in SHEETS: self.wb[name]['C8']=None
        r=self.run_stats();self.issue(r,'PREREQUISITES_NOT_ACCEPTED');self.assertFalse(r.records)

    def test_multiple_bases_not_guessed(self):
        for name in SHEETS:
            ws=self.wb[name];ws.insert_rows(9);ws.cell(9,1,'RT');ws.cell(9,2,'Other base');ws.cell(9,3,8);ws.cell(9,4,9)
        r=self.run_stats();self.issue(r,'BASE_NOT_UNIQUE');self.assertFalse(r.records)

    def test_explicit_shared_base_not_sum(self):
        for name in SHEETS: self.wb[name]['D8']=10
        r=self.run_stats(metadata=True,transform=lambda ds:tuple(replace(d,shared_group_id='pair') for d in ds));a=self.find(r,Metric.MEAN);b=self.find(r,Metric.MEAN,product='002');self.assertEqual(a.base,b.base);self.assertEqual(a.base.value.normalized,10);self.assertEqual(a.identity.scope.subject_kind,SubjectKind.PRODUCT)

    def test_wrong_catalog(self):
        i,m,b,base=self.prepare()
        with self.assertRaises(InputValidationError): extract_statistics(i,m,b,replace(base,workbook_id='other'))

    def test_fingerprint_change(self):
        i,m,b,base=self.prepare();self.wb['Tables']['C10']=9;self.wb.save(self.path)
        with self.assertRaises(InputValidationError): extract_statistics(i,m,b,base)

    def test_exact_xml_precision(self):
        i,m,b,base=self.prepare()
        # Modify a synthetic source token identically across the three copies, then rebuild catalogs.
        old=self.path.read_bytes();out=BytesIO()
        with ZipFile(BytesIO(old)) as z, ZipFile(out,'w') as dest:
            for info in z.infolist():
                data=z.read(info.filename)
                if info.filename.startswith('xl/worksheets/sheet') and info.filename.endswith('.xml'):
                    data=data.replace(b'<v>5.2</v>',b'<v>5.20000000000000001</v>')
                dest.writestr(info,data)
        self.path.write_bytes(out.getvalue())
        m=inspect_workbook(i);d=discover_panel_tables(i,m);a=extract_panel_identities(i,m,d);b=extract_banners(i,m,a);base=extract_bases(i,m,b)
        r=extract_statistics(i,m,b,base);self.assertEqual(self.find(r,Metric.MEAN).value.normalized,Decimal('5.20000000000000001'))

    def test_unrelated_screener_excluded(self):
        self.wb['Contents']['D3']='S1 Synthetic'
        for name in SHEETS:self.wb[name]['B4']='S1 Synthetic'
        r=self.run_stats();self.assertEqual(r.excluded_tables,(1,));self.assertFalse(r.records);self.issue(r,'NO_CANONICAL_STATISTICS')

    def test_explicit_top_box_net(self):
        for name in SHEETS:
            ws=self.wb[name]
            r=self.rows(name,'RW' if name=='Tables' else 'PV','Like extremely')[0]
            ws.cell(r,2,'Top Box')
        r=self.run_stats();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        self.assertEqual(self.find(r,Metric.PERCENTAGE,'top box').identity.response_kind,ResponseKind.NET)

    def test_no_missing_net_synthesis(self):
        for name in SHEETS:
            ws=self.wb[name];r=self.rows(name,'RW' if name=='Tables' else 'PV',' Top 2 Box (NET)')[0]
            ws.delete_rows(r,2 if name=='Tables' else 1)
        r=self.run_stats();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        self.assertFalse(any(x.identity.response_kind is ResponseKind.NET for x in r.records))

    def test_frequency_not_derived_from_percentage(self):
        self.set_metric('RW','Like extremely',3,7)
        r=self.run_stats();self.assertEqual(self.find(r,Metric.FREQUENCY,'like extremely').value.normalized,7)
        self.assertEqual(self.find(r,Metric.PERCENTAGE,'like extremely').value.normalized,30)
        self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)

    def test_unknown_rs_review(self):
        for name in SHEETS:
            self.wb[name].cell(self.rows(name,'RS','Mean score')[0],2,'Unknown statistic')
        r=self.run_stats();self.issue(r,'UNSUPPORTED_STATISTIC')

    def test_unavailable_not_zero(self):
        self.set_metric('RS','Mean score',3,'not available');r=self.run_stats()
        self.assertEqual(self.find(r,Metric.MEAN).value.state,ValueState.UNAVAILABLE)
        self.issue(r,'STATISTIC_UNAVAILABLE')

    def test_secondary_unit_conflict(self):
        self.wb['Markers']['C9']='proportion';r=self.run_stats();self.issue(r,'STATISTIC_COPY_CONFLICT')

    def test_orphan_unlabeled_tables_pv(self):
        ws=self.wb['Tables'];r=self.rows('Tables','RW','Like extremely')[0]
        ws.delete_rows(r);result=self.run_stats();self.issue(result,'UNLABELED_PERCENT_ROW')

    def test_preference_identifier(self):
        self.wb['Contents']['D3']='P1. Synthetic preference'
        for name in SHEETS:self.wb[name]['B4']='P1. Synthetic preference'
        r=self.run_stats();self.assertEqual(r.extraction_status,ValidationState.PASS,r.issues)
        self.assertEqual({x.identity.scope.question_id for x in r.records},{'P1'})

if __name__=='__main__': unittest.main()
