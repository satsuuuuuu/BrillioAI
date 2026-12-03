from dataclasses import replace
from decimal import Decimal
import unittest
from app.skills.topline_generation.contracts import (SourceLocation, Metric, Unit, SubjectKind, ResponseKind, ValidationState)
from app.skills.topline_generation.destination_contracts import (SectionKind, CellState, ValueKind, Eligibility, DestinationScope, CellSnapshot, DestinationRecord, DestinationCatalog, DestinationIssue)

class DestinationContractTests(unittest.TestCase):
    def setUp(self):
        self.loc = SourceLocation('template', 'Synthetic', 'C10')
        self.cell = CellSnapshot(self.loc, CellState.BLANK, style_id=1, number_format='0.00', merged=False, sheet_protected=False, locked=True, hidden=False, formatting_inventory_complete=True)
        self.scope = DestinationScope('project', '1', 'Q33.1', SubjectKind.PRODUCT, '001', ('overall',), 'eligible', 'base1', 'scale7')
        self.record = DestinationRecord('d1', 'a'*64, SectionKind.HEDONICS, self.scope, self.cell, ValueKind.NUMERIC, Metric.MEAN, Unit.SCALE_POINT, evidence=(SourceLocation('template','Synthetic','B10'),), eligibility=Eligibility.CANDIDATE, validation=ValidationState.PASS)
    def test_blank_candidate_not_replacement(self):
        self.assertFalse(self.record.requires_replacement_approval)
        self.assertFalse(hasattr(self.record, 'authorized'))
    def test_zero_requires_approval(self):
        r = replace(self.record, cell=replace(self.cell,state=CellState.NUMBER,raw='0',number=Decimal('0')))
        self.assertTrue(r.requires_replacement_approval)
    def test_exact_decimal(self):
        cell=replace(self.cell,state=CellState.NUMBER,raw='0.123456789012345678',number=Decimal('0.123456789012345678'))
        self.assertEqual(cell.raw,str(cell.number))
    def test_invalid_decimal(self):
        for raw,num in [('bad',Decimal('1')),('NaN',Decimal('1')),('2',Decimal('1')),('1',Decimal('Infinity'))]:
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                replace(self.cell,state=CellState.NUMBER,raw=raw,number=num)
    def test_blank_has_no_raw(self):
        with self.assertRaises(ValueError): replace(self.cell,raw='0')
    def test_empty_text_not_blank(self):
        c=replace(self.cell,state=CellState.TEXT,raw='')
        self.assertNotEqual(c.state,CellState.BLANK)
    def test_formula_protected(self):
        c=replace(self.cell,state=CellState.FORMULA,raw='=SUM(C1:C9)')
        with self.assertRaises(ValueError): replace(self.record,cell=c)
        self.assertEqual(replace(self.record,cell=c,eligibility=Eligibility.PROTECTED).cell.raw,'=SUM(C1:C9)')
    def test_protection_flags(self):
        for change in ({'merged':True},{'hidden':True},{'sheet_protected':True},{'locked':None},{'formatting_inventory_complete':False},{'style_id':None},{'number_format':None},{'merged':None}):
            with self.subTest(change=change),self.assertRaises(ValueError): replace(self.record,cell=replace(self.cell,**change))
    def test_locked_unprotected_sheet(self):
        self.assertTrue(self.cell.protection_clear)
    def test_boolean_error_text_not_numeric(self):
        for state,raw in [(CellState.BOOLEAN,False),(CellState.ERROR,'#N/A'),(CellState.TEXT,'0'),(CellState.OTHER,'date')]:
            with self.subTest(state=state),self.assertRaises(ValueError): replace(self.record,cell=replace(self.cell,state=state,raw=raw))
    def test_unresolved_scope(self):
        r=replace(self.record,scope=DestinationScope(),eligibility=Eligibility.UNRESOLVED,validation=ValidationState.REVIEW_REQUIRED,unit=Unit.UNKNOWN,metric=None)
        self.assertFalse(r.scope.complete)
    def test_missing_identity_blocks_candidate(self):
        for name in ('project_id','panel_id','question_id','condition_id','base_definition_id','scale_id'):
            with self.subTest(name=name),self.assertRaises(ValueError): replace(self.record,scope=replace(self.scope,**{name:None}))
    def test_subcodes_and_product_preserved(self):
        self.assertNotEqual(self.scope,replace(self.scope,question_id='Q33.2'))
        self.assertEqual(self.scope.subject_id,'001')
        for q in ('Q33.','Q33. 1','Q33-Q34'):
            with self.assertRaises(ValueError): replace(self.scope,question_id=q)
    def test_preference_identifier(self):
        self.assertEqual(replace(self.scope,question_id='P1').question_id,'P1')
    def test_subject_pair(self):
        with self.assertRaises(ValueError): replace(self.scope,subject_id=None)
    def test_metric_units(self):
        with self.assertRaises(ValueError): replace(self.record,unit=Unit.PERCENT)
        with self.assertRaises(ValueError): replace(self.record,unit=Unit.UNKNOWN)
    def test_category_net_distinction(self):
        r=replace(self.record,metric=Metric.PERCENTAGE,unit=Unit.PERCENT,response_kind=ResponseKind.CATEGORY,response_id='top')
        self.assertNotEqual(r,replace(r,response_kind=ResponseKind.NET))
        with self.assertRaises(ValueError): replace(r,response_kind=ResponseKind.NONE,response_id=None)
    def test_evidence_required(self):
        with self.assertRaises(ValueError): replace(self.record,evidence=())
        with self.assertRaises(ValueError): replace(self.record,evidence=(SourceLocation('foreign','Synthetic','B10'),))
    def test_unknown_section(self):
        with self.assertRaises(ValueError): replace(self.record,section=SectionKind.UNKNOWN)
    def marker(self):
        return replace(self.record,destination_id='m1',cell=replace(self.cell,location=SourceLocation('template','Synthetic','C11'),state=CellState.TEXT,raw='b'),value_kind=ValueKind.SIGNIFICANCE,unit=Unit.UNKNOWN,associated_destination_id='d1',comparison_group_id='group')
    def test_marker_preserves_case(self):
        marker=self.marker()
        self.assertEqual(marker.cell.raw,'b')
        self.assertTrue(marker.requires_replacement_approval)
        self.assertNotEqual(marker,replace(marker,cell=replace(marker.cell,raw='B')))
    def test_marker_requires_link(self):
        with self.assertRaises(ValueError): replace(self.marker(),associated_destination_id=None)
        with self.assertRaises(ValueError): replace(self.marker(),comparison_group_id=None)
    def test_catalog_valid(self):
        catalog=DestinationCatalog('template','a'*64,(self.record,self.marker()),status=ValidationState.PASS)
        self.assertEqual(len(catalog.records),2)
    def test_catalog_duplicates(self):
        for second in (self.record,replace(self.record,destination_id='d2')):
            with self.assertRaises(ValueError): DestinationCatalog('template','a'*64,(self.record,second))
    def test_catalog_foreign_fingerprint(self):
        with self.assertRaises(ValueError): DestinationCatalog('template','b'*64,(self.record,))
    def test_catalog_orphan_marker(self):
        with self.assertRaises(ValueError): DestinationCatalog('template','a'*64,(self.marker(),))
    def test_catalog_mismatched_marker(self):
        with self.assertRaises(ValueError): DestinationCatalog('template','a'*64,(self.record,replace(self.marker(),scope=replace(self.scope,subject_id='002'))))
    def test_catalog_review_not_pass(self):
        r=replace(self.record,eligibility=Eligibility.UNRESOLVED,validation=ValidationState.REVIEW_REQUIRED)
        with self.assertRaises(ValueError): DestinationCatalog('template','a'*64,(r,),status=ValidationState.PASS)
        with self.assertRaises(ValueError): DestinationCatalog('template','a'*64,(),status=ValidationState.PASS)
        self.assertEqual(DestinationCatalog('template','a'*64,(r,),status=ValidationState.REVIEW_REQUIRED).status,ValidationState.REVIEW_REQUIRED)
    def test_foreign_issue(self):
        with self.assertRaises(ValueError): DestinationCatalog('template','a'*64,(self.record,),(DestinationIssue('ERROR','Review',SourceLocation('other','Sheet','A1')),))
