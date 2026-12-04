from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openpyxl import Workbook
from openpyxl.styles import Font
from app.skills.topline_generation.contracts import Metric, ValidationState
from app.skills.topline_generation.destination_contracts import Eligibility, ValueKind
from app.skills.topline_generation.destination_protection import assess_destination_protection
from app.skills.topline_generation.template_significance_inventory import inventory_template_significance, SlotState
import test_topline_generation_destination_protection as fixtures

class TemplateSignificanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'markers.xlsx'; self.wb=Workbook(); self.ws=self.wb.active; self.ws.title='Report'
    def matrix(self,*a,**k): return fixtures.DestinationProtectionTests.matrix(self,*a,**k)
    def distribution(self,*a,**k): return fixtures.DestinationProtectionTests.distribution(self,*a,**k)
    def catalog(self): return fixtures.DestinationProtectionTests.catalog(self)
    def from_file(self): return fixtures.DestinationProtectionTests.from_file(self)
    def protection(self): return fixtures.DestinationProtectionTests.result(self)
    def result(self): return inventory_template_significance(self.protection())
    def patch_formulas(self,changes): return inventory_template_significance(fixtures.DestinationProtectionTests.patch_formulas(self,changes))
    def matrix_slots(self,kind='hed',row=3,col=2):
        a=self.matrix(kind,row,col); r=a+8; self.ws.insert_rows(r)
        for c in range(col+1,col+7): self.ws.cell(r,c).font=Font(bold=True)
        return r
    def preference_slots(self):
        self.distribution(); self.ws.insert_rows(12); self.ws.insert_rows(15)
        for r in (12,15):
            for c in (3,4): self.ws.cell(r,c).font=Font(bold=True)
    def at(self,r,coord):
        return next(s for s in r.slots if s.physical and s.physical.snapshot.location.coordinate==coord)
    def counts(self,r): return Counter(s.state for s in r.slots)
    def test_matrix_blank_slots(self):
        self.matrix_slots(); r=self.result(); self.assertEqual(self.counts(r),{SlotState.EXPLICIT_BLANK:6}); self.assertEqual(r.status,ValidationState.PASS)
    def test_jar_slots(self):
        self.matrix_slots('jar'); self.assertEqual(len(self.result().marker_records),6)
    def test_no_slot(self):
        self.matrix(); r=self.result(); self.assertEqual(self.counts(r),{SlotState.ABSENT:6}); self.assertFalse(r.marker_records)
    def test_implicit_slot(self):
        self.matrix_slots(); self.ws['C12'].font=Font(); self.ws['C12']._style=None; r=self.result(); self.assertEqual(self.counts(r)[SlotState.ABSENT],1)
    def test_raw_case(self):
        self.matrix_slots(); self.ws['C12']='B'; self.ws['D12']='a'; r=self.result(); self.assertEqual(self.at(r,'C12').record.cell.raw,'B'); self.assertEqual(self.at(r,'D12').record.cell.raw,'a')
    def test_plus_marker(self):
        self.matrix_slots(); self.ws['C12']='++'; self.assertEqual(self.at(self.result(),'C12').state,SlotState.PRESENT)
    def test_unrecognized_text(self):
        self.matrix_slots(); self.ws['C12']='Note'; r=self.result(); self.assertEqual(self.at(r,'C12').state,SlotState.AMBIGUOUS); self.assertEqual(len(r.remaining_unassigned),1); self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)
    def test_unknown_letter(self):
        self.matrix_slots(); self.ws['C12']='z'; self.assertEqual(self.at(self.result(),'C12').state,SlotState.AMBIGUOUS)
    def test_numeric_marker_row(self):
        self.matrix_slots(); self.ws['C12']=0; r=self.result(); self.assertEqual(self.at(r,'C12').state,SlotState.AMBIGUOUS); self.assertEqual(len(r.remaining_unassigned),1)
    def test_resolved_text_diagnostic(self):
        self.matrix_slots(); self.ws['C12']='B'; r=self.result(); self.assertEqual(len(r.resolved_unassigned),1); self.assertFalse(r.remaining_unassigned); self.assertIn('UNASSIGNED_STATISTICAL_TEXT',{i.code for i in r.source.source.canonical.issues}); self.assertNotIn('UNASSIGNED_STATISTICAL_TEXT',{i.code for i in r.canonical.issues})
    def test_preference(self):
        self.preference_slots(); self.ws['C12']='B'; r=self.result(); self.assertEqual(self.counts(r),{SlotState.PRESENT:1,SlotState.EXPLICIT_BLANK:3}); self.assertEqual(len(r.marker_records),4)
    def test_distribution_no_marker(self):
        self.distribution('pi'); r=self.result(); self.assertEqual(self.counts(r),{SlotState.ABSENT:16}); self.assertFalse(r.marker_records)
    def test_mean_eligible(self):
        self.matrix_slots(); self.assertEqual(sum(m.metric is Metric.MEAN for m in self.result().marker_records),2)
    def test_associations(self):
        self.matrix_slots(); r=self.result(); numeric={n.destination_id:n for n in r.source.source.records}; self.assertTrue(all(m.scope==numeric[m.associated_destination_id].scope and m.metric==numeric[m.associated_destination_id].metric and m.value_kind is ValueKind.SIGNIFICANCE for m in r.marker_records))
    def test_unique_physical_ids(self):
        self.matrix_slots(); r=self.result(); self.assertEqual(len({x.destination_id for x in r.canonical.records}),18); self.assertEqual(len({x.cell.location for x in r.canonical.records}),18)
    def test_no_authorization(self):
        self.matrix_slots(); r=self.result(); self.assertTrue(all(not s.write_authorized for s in r.slots)); self.assertTrue(all(m.eligibility is Eligibility.UNRESOLVED and m.comparison_group_id is None for m in r.marker_records))
    def test_existing_marker_approval(self):
        self.matrix_slots(); self.ws['C12']='B'; r=self.result(); self.assertTrue(self.at(r,'C12').record.requires_replacement_approval); self.assertFalse(self.at(r,'D12').record.requires_replacement_approval)
    def test_missing_comparison(self):
        self.matrix_slots(); self.ws['C7']=None; self.ws['C7'].value=None; r=self.result(); self.assertEqual(self.at(r,'C12').state,SlotState.AMBIGUOUS)
    def test_hidden_marker_row(self):
        self.matrix_slots(); self.ws.row_dimensions[12].hidden=True; r=self.result(); self.assertEqual(self.at(r,'C12').record.eligibility,Eligibility.PROTECTED)
    def test_protected_sheet(self):
        self.matrix_slots(); self.ws.protection.sheet=True; r=self.result(); self.assertTrue(all(m.eligibility is Eligibility.PROTECTED for m in r.marker_records))
    def test_formula_range(self):
        self.matrix_slots(); self.ws['C11']='=1'; r=self.patch_formulas([('C11',{'t':'array','ref':'C11:C12'},'1')]); self.assertIn('FORMULA_CONTROLLED_RANGE',self.at(r,'C12').protection_reasons)
    def test_unknown_formula_extent(self):
        self.matrix_slots(); self.ws['A1']='=FILTER(A2:A9,A2:A9>0)'; r=self.result(); self.assertTrue(all(m.eligibility is Eligibility.PROTECTED for m in r.marker_records))
    def test_formatting(self):
        self.matrix_slots(); r=self.result(); self.assertEqual(len(r.formatting),18); self.assertEqual({f.destination_id for f in r.formatting},{m.destination_id for m in r.canonical.records}); self.assertTrue(all(f.style.style_id==f.physical.snapshot.style_id for f in r.formatting))
    def test_preservation_status(self):
        self.matrix_slots(); r=self.result(); self.assertEqual(r.preservation_status,r.source.preservation_status); self.assertEqual(r.canonical.status,ValidationState.REVIEW_REQUIRED); self.assertEqual(r.semantic_status,ValidationState.REVIEW_REQUIRED)
    def test_shifted(self):
        self.matrix_slots(row=6,col=4); r=self.result(); self.assertEqual(len(r.marker_records),6); self.assertEqual(self.at(r,'E15').state,SlotState.EXPLICIT_BLANK)
    def test_changed_catalog(self):
        self.matrix_slots(); p=self.protection(); self.assertRaises(ValueError,inventory_template_significance,replace(p,workbook_id='foreign'))
    def test_repeatability_fingerprint(self):
        self.matrix_slots(); p=self.protection(); before=sha256(self.path.read_bytes()).hexdigest(); r=inventory_template_significance(p); self.assertEqual(r,inventory_template_significance(p)); self.assertEqual(before,sha256(self.path.read_bytes()).hexdigest())
    def test_legend_and_header_evidence(self):
        self.matrix_slots(); r=self.result(); s=self.at(r,'C12'); self.assertEqual(s.comparison_header.raw,'(a)'); self.assertIn('95%',s.raw_legend); self.assertIn(s.legend_location,s.record.evidence)

if __name__=='__main__': unittest.main()
