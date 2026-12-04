"""Population policy boundaries: no authorization even for plausible claims."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from app.skills.topline_generation.contracts import ValidationState
from app.skills.topline_generation.destination_contracts import CellState, Eligibility, ValueKind
from app.skills.topline_generation.destination_protection import ProcessingMode, ProtectionPolicy
from app.skills.topline_generation.input_validation import WorkbookInput, InputRole
from app.skills.topline_generation.mapping_contracts import MappingStatus
from app.skills.topline_generation.mapping_engine import map_workbooks, decision_digest
from app.skills.topline_generation.population_contracts import assess_population_policy, PopulationDisposition, _marker_policy
from test_topline_generation_distribution_mapping import panel, template

class PopulationPolicyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup); root=Path(tmp.name)
        cls.items=(panel(root/'p.xlsx'),); cls.item=template(root/'t.xlsx')
        cls.execution=map_workbooks(cls.item,cls.items)
        if cls.execution.result is None: raise AssertionError(cls.execution.stages)
        cls.catalogs={m:assess_population_policy(cls.item,cls.items,cls.execution,m) for m in ProcessingMode}

    def test_default_validate_only(self):
        c=assess_population_policy(self.item,self.items,self.execution)
        self.assertEqual(c,self.catalogs[ProcessingMode.VALIDATE_ONLY])
        self.assertTrue(all(r.disposition is PopulationDisposition.INSPECT_ONLY for r in c.records))
    def test_complete_coverage(self):
        for c in self.catalogs.values():
            self.assertEqual(tuple(r.mapping for r in c.records),c.mapping.records)
            self.assertEqual(len({r.destination_id for r in c.records}),len(c.mapping.records))
    def test_no_write_all_modes(self):
        for c in self.catalogs.values():
            self.assertIs(c.status,ValidationState.REVIEW_REQUIRED); self.assertFalse(c.write_authorized)
            self.assertTrue(all(not r.write_authorized for r in c.records))
    def test_fill_preserves_existing(self):
        c=self.catalogs[ProcessingMode.FILL_BLANKS]; occupied=[r for r in c.records if r.mapping.destination.cell.state is CellState.NUMBER]
        self.assertTrue(occupied); self.assertTrue(all(r.disposition is PopulationDisposition.PRESERVE for r in occupied))
    def test_zero_preserved(self):
        c=self.catalogs[ProcessingMode.FILL_BLANKS]; zeros=[r for r in c.records if r.mapping.destination.cell.number==0]
        self.assertTrue(zeros);self.assertTrue(all(r.disposition is PopulationDisposition.PRESERVE for r in zeros))
    def test_refresh_requires_replacement_approval(self):
        c=self.catalogs[ProcessingMode.REFRESH_VALUES]; occupied=[r for r in c.records if r.mapping.destination.cell.state is CellState.NUMBER]
        self.assertTrue(occupied);self.assertTrue(all(r.protection is ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED and 'EXPLICIT_REPLACEMENT_APPROVAL_REQUIRED' in r.diagnostics for r in occupied))
    def test_unapproved_candidates_never_write(self):
        self.assertTrue(any(r.mapping.sources for r in self.catalogs[ProcessingMode.REFRESH_VALUES].records))
        self.assertTrue(all(r.mapping.status is not MappingStatus.MATCHED and not r.write_authorized for r in self.catalogs[ProcessingMode.REFRESH_VALUES].records))
    def test_omissions_retained(self):
        c=self.catalogs[ProcessingMode.REFRESH_VALUES]
        self.assertEqual(c.response_omission_count,4); self.assertIn('RESPONSE_OMISSION_APPROVAL_REQUIRED',c.diagnostics)
    def test_absent_slots_no_insertion(self):
        c=self.catalogs[ProcessingMode.REFRESH_VALUES]
        self.assertTrue(c.absent_marker_parent_ids);self.assertIn('ABSENT_MARKER_SLOT_REVIEW_REQUIRED',c.diagnostics)
    def test_invalid_mode(self):
        with self.assertRaisesRegex(ValueError,'EXPLICIT_PROCESSING_MODE'):assess_population_policy(self.item,self.items,self.execution,'FILL_BLANKS')
    def test_failed_execution(self):
        with self.assertRaisesRegex(ValueError,'ACCEPTED_MAPPING_EXECUTION'):assess_population_policy(self.item,self.items,replace(self.execution,execution_status=ValidationState.FAILED))
    def test_fingerprint_not_verified(self):
        with self.assertRaisesRegex(ValueError,'ACCEPTED_MAPPING_EXECUTION'):assess_population_policy(self.item,self.items,replace(self.execution,fingerprint_verified=False))
    def test_changed_digest(self):
        with self.assertRaisesRegex(ValueError,'MAPPING_DIGEST_CONFLICT'):assess_population_policy(self.item,self.items,replace(self.execution,decision_digest='0'*64))
    def test_missing_panels(self):
        with self.assertRaisesRegex(ValueError,'INPUT_ROLE_OR_LIMIT'):assess_population_policy(self.item,(),self.execution)
    def test_wrong_role(self):
        with self.assertRaisesRegex(ValueError,'INPUT_ROLE_OR_LIMIT'):assess_population_policy(WorkbookInput(self.item.path,InputRole.PANEL),self.items,self.execution)
    def test_duplicate_input(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE_INPUT_PATH'):assess_population_policy(self.item,self.items*2,self.execution)
    def test_changed_template_rejected(self):
        with TemporaryDirectory() as tmp:
            changed=template(Path(tmp)/'different.xlsx',False)
            with self.assertRaises(ValueError):assess_population_policy(changed,self.items,self.execution)
    def test_changed_panel_rejected(self):
        with TemporaryDirectory() as tmp:
            changed=panel(Path(tmp)/'different.xlsx',True)
            with self.assertRaises(ValueError):assess_population_policy(self.item,(changed,),self.execution)
    def test_original_mapping_retained(self):
        r=self.execution.result;assert r is not None
        for c in self.catalogs.values(): self.assertIs(c.mapping,r.catalog);self.assertEqual(c.mapping_digest,self.execution.decision_digest)
    def test_final_fingerprint_check(self):
        from app.skills.topline_generation import population_contracts as pc
        real=pc.verify_fingerprint
        calls=0
        def fail_late(*args,**kwargs):
            nonlocal calls
            calls+=1
            if calls>2: raise ValueError('STALE_INPUT')
            return real(*args,**kwargs)
        with patch.object(pc,'verify_fingerprint',side_effect=fail_late):
            with self.assertRaisesRegex(ValueError,'STALE_INPUT'):assess_population_policy(self.item,self.items,self.execution)

    def test_marker_and_blank_modes(self):
        from openpyxl import Workbook
        from test_topline_generation_template_parser import matrix
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'matrix.xlsx';w=Workbook();s=w.active
            matrix(s);s['B1']='Synthetic integration';s['C12']='b';w.save(p);w.close()
            item=WorkbookInput(p,InputRole.TEMPLATE);execution=map_workbooks(item,self.items)
            self.assertIs(execution.execution_status,ValidationState.PASS,execution.stages)
            fill=assess_population_policy(item,self.items,execution,ProcessingMode.FILL_BLANKS)
            refresh=assess_population_policy(item,self.items,execution,ProcessingMode.REFRESH_VALUES)
            f={r.mapping.destination.cell.location.coordinate:r for r in fill.records}
            g={r.mapping.destination.cell.location.coordinate:r for r in refresh.records}
            self.assertEqual(f['C12'].mapping.destination.cell.raw,'b')
            self.assertIs(f['C12'].disposition,PopulationDisposition.PRESERVE)
            self.assertIs(g['C12'].protection,ProtectionPolicy.REPLACEMENT_APPROVAL_REQUIRED)
            self.assertIs(f['D12'].protection,ProtectionPolicy.CONDITIONAL_FILL)
            self.assertIs(f['C11'].disposition,PopulationDisposition.REVIEW_REQUIRED)
            self.assertTrue(all(not r.write_authorized for r in (*fill.records,*refresh.records)))

    def test_protected_marker_blocks(self):
        from openpyxl import Workbook
        from test_topline_generation_template_parser import matrix
        from app.skills.topline_generation.template_parser import parse_template
        from app.skills.topline_generation.mapping_contracts import MappingRecord
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'marker.xlsx';w=Workbook();matrix(w.active);w.save(p);w.close()
            t=parse_template(WorkbookInput(p,InputRole.TEMPLATE));inventory=t.inventory
            assert inventory is not None
            slot=next(s for s in inventory.slots if s.record is not None);assert slot.record is not None
            parent=next(a for a in inventory.source.assessments if a.destination_id==slot.numerical_destination_id)
            r=MappingRecord(slot.record,MappingStatus.UNMATCHED,diagnostics=('UNAPPROVED',))
            self.assertIs(_marker_policy(r,replace(slot,protection_reasons=('FORMULA_CONTROLLED_RANGE',)),parent,ProcessingMode.REFRESH_VALUES),ProtectionPolicy.BLOCKED)
            self.assertIs(_marker_policy(r,slot,replace(parent,refresh_policy=ProtectionPolicy.BLOCKED),ProcessingMode.REFRESH_VALUES),ProtectionPolicy.BLOCKED)

    def test_forged_matched_claim_rejected(self):
        from app.skills.topline_generation.mapping_contracts import MatchCheck, required_dimensions
        r=self.execution.result;assert r is not None
        old=next(m for m in r.catalog.records if m.sources and m.destination.value_kind is ValueKind.NUMERIC)
        claim=replace(old,status=MappingStatus.MATCHED,sources=(old.sources[0],),diagnostics=(),checks=tuple(MatchCheck(d,ValidationState.PASS,('unverified claim',)) for d in required_dimensions(old.destination)))
        catalog=replace(r.catalog,records=tuple(claim if m==old else m for m in r.catalog.records))
        fake=replace(r,catalog=catalog)
        with self.assertRaisesRegex(ValueError,'AUTHENTICATED_MATCH_RESOLUTION_NOT_IMPLEMENTED'):
            assess_population_policy(self.item,self.items,replace(self.execution,result=fake,decision_digest=decision_digest(fake)))

    def test_failed_stage_cannot_be_promoted(self):
        stages=(*self.execution.stages[:-1],replace(self.execution.stages[-1],status=ValidationState.FAILED))
        with self.assertRaisesRegex(ValueError,'MAPPING_STAGE_INTEGRITY_CONFLICT'):
            assess_population_policy(self.item,self.items,replace(self.execution,stages=stages))
