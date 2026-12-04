from dataclasses import replace
from decimal import Decimal,localcontext
from unittest import TestCase
from app.skills.topline_generation.contracts import Metric,NumericValue,SourceLocation,Unit,ValueState,ValidationState
from app.skills.topline_generation.destination_contracts import CellSnapshot,CellState,DestinationScope,DestinationRecord,SectionKind,ValueKind
from app.skills.topline_generation.mapping_contracts import SourceReference,SourceKind
from app.skills.topline_generation.numerical_resolution import UnitClaim,FormatKind,classify_format,_assess

class NumericalTests(TestCase):
    def setUp(self):
        self.d=DestinationRecord('d','a'*64,SectionKind.HEDONICS,DestinationScope(question_id='Q1'),CellSnapshot(SourceLocation('a'*64,'Report','C1'),CellState.BLANK,number_format='0.0%'),ValueKind.NUMERIC,Metric.PERCENTAGE)
        self.ref=SourceReference('b'*64,SourceKind.STATISTIC,'s',(SourceLocation('b'*64,'Percents','C1'),))
        self.claim=UnitClaim('a'*64,'d',self.ref,Unit.PERCENT,Unit.PROPORTION,('synthetic',))
    def value(self,raw='85',unit=Unit.PERCENT): return NumericValue(raw,Decimal(raw),unit,ValueState.PRESENT)
    def run_pair(self,v=None,d=None,c=None): return _assess(d or self.d,self.ref,v or self.value(),(d or self.d).metric,c)
    def test_percent_fraction(self):
        r=self.run_pair(c=self.claim);self.assertEqual(r.preview,Decimal('.85'));self.assertEqual(r.compatibility,ValidationState.PASS);self.assertFalse(r.write_authorized);self.assertEqual(r.status,ValidationState.REVIEW_REQUIRED)
    def test_no_claim(self): self.assertIsNone(self.run_pair().preview)
    def test_zero(self): self.assertEqual(self.run_pair(self.value('0'),c=self.claim).preview,Decimal('0'))
    def test_missing_states(self):
        for s in (ValueState.MISSING,ValueState.SUPPRESSED,ValueState.UNAVAILABLE,ValueState.INVALID):
            r=self.run_pair(NumericValue(None,None,Unit.PERCENT,s),c=self.claim);self.assertIsNone(r.preview);self.assertIn('SOURCE_VALUE_'+s.value,r.diagnostics)
    def test_context_precision(self):
        raw='85.12345678901234567890123456789'
        with localcontext() as ctx:
            ctx.prec=3;r=self.run_pair(self.value(raw),c=self.claim)
        self.assertEqual(r.preview,Decimal('.8512345678901234567890123456789'));self.assertIn('EXCEL_SIGNIFICANT_DIGIT_REVIEW',r.diagnostics)
    def test_inverse(self):
        d=replace(self.d,cell=replace(self.d.cell,number_format='0.0'));c=replace(self.claim,source_unit=Unit.PROPORTION,destination_unit=Unit.PERCENT)
        self.assertEqual(self.run_pair(self.value('.855',Unit.PROPORTION),d,c).preview,Decimal('85.5'))
    def test_plain_percent(self):
        d=replace(self.d,cell=replace(self.d.cell,number_format='0.0'));self.assertEqual(self.run_pair(d=d,c=replace(self.claim,destination_unit=Unit.PERCENT)).preview,Decimal(85))
    def test_percent_format_conflict(self): self.assertEqual(self.run_pair(c=replace(self.claim,destination_unit=Unit.PERCENT)).compatibility,ValidationState.FAILED)
    def test_unknown_source_requires_claim(self): self.assertIn('SOURCE_UNIT_REQUIRED',self.run_pair(self.value(unit=Unit.UNKNOWN)).diagnostics)
    def test_unknown_source_hypothesis(self): self.assertEqual(self.run_pair(self.value(unit=Unit.UNKNOWN),c=self.claim).preview,Decimal('.85'))
    def test_claim_conflicts_source(self): self.assertIsNone(self.run_pair(c=replace(self.claim,source_unit=Unit.PROPORTION)).preview)
    def test_claim_conflicts_destination(self): self.assertIsNone(self.run_pair(d=replace(self.d,unit=Unit.PERCENT),c=self.claim).preview)
    def test_stale_claim(self): self.assertEqual(self.run_pair(c=replace(self.claim,template_sha256='c'*64)).compatibility,ValidationState.FAILED)
    def test_wrong_source_claim(self): self.assertIsNone(self.run_pair(c=replace(self.claim,source=replace(self.ref,record_id='other'))).preview)
    def test_token_mismatch(self): self.assertEqual(self.run_pair(NumericValue('80',Decimal(85),Unit.PERCENT,ValueState.PRESENT),c=self.claim).compatibility,ValidationState.FAILED)
    def test_percent_bounds(self):
        for raw in ('-1','101'): self.assertIsNone(self.run_pair(self.value(raw),c=self.claim).preview)
    def test_format_grammar(self):
        for fmt in ('0.0%','#,##0.00%'):self.assertIs(classify_format(fmt),FormatKind.PERCENT)
        for fmt in ('General','0','0.00','#,##0'):self.assertIs(classify_format(fmt),FormatKind.NUMBER)
        for fmt in (None,'0.0"%"','0.0\\%','0;0','0,','yyyy-mm-dd','0.00E+00'):self.assertIs(classify_format(fmt),FormatKind.UNSUPPORTED)
    def test_custom_format(self):self.assertIsNone(self.run_pair(d=replace(self.d,cell=replace(self.d.cell,number_format='0.0"%"')),c=self.claim).preview)
    def test_count_conversion(self):
        d=replace(self.d,metric=Metric.FREQUENCY,cell=replace(self.d.cell,number_format='0'))
        c=replace(self.claim,source_unit=Unit.COUNT,destination_unit=Unit.WEIGHTED_COUNT)
        self.assertIsNone(self.run_pair(self.value('10',Unit.COUNT),d,c).preview)
    def test_fractional_count(self):
        d=replace(self.d,metric=Metric.FREQUENCY,cell=replace(self.d.cell,number_format='0'))
        c=replace(self.claim,source_unit=Unit.COUNT,destination_unit=Unit.COUNT)
        self.assertIsNone(self.run_pair(self.value('1.5',Unit.UNKNOWN),d,c).preview)
    def test_weighted_count_preserved(self):
        d=replace(self.d,metric=Metric.BASE,cell=replace(self.d.cell,number_format='0.00'))
        c=replace(self.claim,source_unit=Unit.WEIGHTED_COUNT,destination_unit=Unit.WEIGHTED_COUNT)
        self.assertEqual(self.run_pair(self.value('10.125',Unit.WEIGHTED_COUNT),d,c).preview,Decimal('10.125'))
    def test_mean_not_rounded(self):
        d=replace(self.d,metric=Metric.MEAN,cell=replace(self.d.cell,number_format='0.00'))
        c=replace(self.claim,source_unit=Unit.SCALE_POINT,destination_unit=Unit.SCALE_POINT)
        self.assertEqual(self.run_pair(self.value('5.783333333333',Unit.SCALE_POINT),d,c).preview,Decimal('5.783333333333'))
    def test_negative_sd(self):
        d=replace(self.d,metric=Metric.STANDARD_DEVIATION,cell=replace(self.d.cell,number_format='0.00'))
        c=replace(self.claim,source_unit=Unit.SCALE_POINT,destination_unit=Unit.SCALE_POINT)
        self.assertIsNone(self.run_pair(self.value('-1',Unit.SCALE_POINT),d,c).preview)
    def test_invalid_claim(self):
        with self.assertRaises(ValueError):replace(self.claim,evidence_ids=())

class CandidateMembershipTests(TestCase):
    value=NumericalTests.value
    def setUp(self):
        NumericalTests.setUp(self)
        from app.skills.topline_generation.contracts import StatisticalScope,StatisticalIdentity,SourceStatisticalRecord,SubjectKind,ResponseKind
        from app.skills.topline_generation.source_index import IndexedSource,SourceIndex
        from app.skills.topline_generation.destination_contracts import DestinationCatalog
        scope=StatisticalScope('Synthetic','1','Q1','1',SubjectKind.PRODUCT,'001',('Total',),'All')
        record=SourceStatisticalRecord('s',StatisticalIdentity(scope,Metric.PERCENTAGE,ResponseKind.CATEGORY,'high'),'Q1. Test',self.value(),self.ref.locations,'High')
        entry=IndexedSource(self.ref.key,scope,Metric.PERCENTAGE,record)
        self.index=SourceIndex({entry.key:entry},{},{},())
        self.catalog=DestinationCatalog('a'*64,'a'*64,(self.d,))
    def batch(self,pairs=None,claims=None):
        from app.skills.topline_generation.numerical_resolution import assess_numerical_units
        return assess_numerical_units(self.catalog,self.index,pairs if pairs is not None else (('d',self.ref),),claims if claims is not None else (self.claim,))
    def test_batch_membership(self): self.assertEqual(self.batch()[0].preview,Decimal('.85'))
    def test_batch_duplicate_candidate(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE_NUMERICAL_CANDIDATE'): self.batch((('d',self.ref),('d',self.ref)))
    def test_batch_duplicate_claim(self):
        with self.assertRaisesRegex(ValueError,'FOREIGN_OR_DUPLICATE_UNIT_CLAIM'): self.batch(claims=(self.claim,self.claim))
    def test_batch_foreign_reference(self):
        with self.assertRaisesRegex(ValueError,'SOURCE_NOT_FOUND'): self.batch((('d',replace(self.ref,record_id='missing')),))
    def test_batch_wrong_provenance(self):
        ref=replace(self.ref,locations=(SourceLocation('b'*64,'Percents','C2'),))
        with self.assertRaisesRegex(ValueError,'SOURCE_EVIDENCE_MISMATCH'): self.batch((('d',ref),))
    def test_batch_unknown_destination(self):
        with self.assertRaisesRegex(ValueError,'UNKNOWN_DESTINATION'): self.batch((('other',self.ref),))
    def test_batch_unused_claim(self):
        with self.assertRaisesRegex(ValueError,'UNUSED_UNIT_CLAIM'): self.batch(())
