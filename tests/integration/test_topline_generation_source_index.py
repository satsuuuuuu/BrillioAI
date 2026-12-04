"""Synthetic source membership and identifier hardening regression tests."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from openpyxl import load_workbook
from app.skills.topline_generation.contracts import MarkerState, Metric, ValidationState
from app.skills.topline_generation.input_validation import InputRole, InputValidationError
from app.skills.topline_generation.mapping_contracts import SourceKind, SourceReference
from app.skills.topline_generation.panel_parser import parse_panels
from app.skills.topline_generation.source_index import build_source_index, SourceIndexError
from test_topline_generation_panel_parser import fixture

class SourceIndexTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.items = tuple(fixture(Path(tmp.name)/f'p{i}.xlsx', panel=i) for i in (1,2))
        cls.batch = parse_panels(cls.items)
        if cls.batch.extraction_status is not ValidationState.PASS:
            raise AssertionError(cls.batch.issues)
        cls.index = build_source_index(cls.items, cls.batch)

    def observed(self, kind=SourceKind.STATISTIC):
        return next(e for e in self.index.entries.values() if e.key[1] is kind and e.reference is not None)

    def changed_panel(self, **changes):
        return replace(self.batch, panels=(replace(self.batch.panels[0], **changes), self.batch.panels[1]))

    def test_inventory(self):
        self.assertEqual(Counter(e.key[1] for e in self.index.entries.values()),
                         {SourceKind.BASE:12, SourceKind.STATISTIC:72, SourceKind.SIGNIFICANCE:48})

    def test_exact_resolution(self):
        for e in self.index.entries.values():
            ref=e.reference
            if ref is not None:
                self.assertIs(self.index.resolve(ref),e)

    def test_question_bucket(self):
        e=self.observed(); key=e.candidate_key
        self.assertEqual(set(x.key for x in self.index.candidates(key)),
                         {x.key for x in self.index.entries.values() if x.candidate_key==key})
        self.assertEqual(self.index.candidates((key[0],key[1],'Q999',key[3],key[4])),())

    def test_full_scope_bucket(self):
        e=self.observed(); self.assertEqual(set(x.key for x in self.index.scope_candidates(e.scope_key)),
                         {x.key for x in self.index.entries.values() if x.scope_key==e.scope_key})

    def test_decimal_not_parent(self):
        e=next(x for x in self.index.entries.values() if x.scope.question_id=='Q33.1')
        key=e.candidate_key
        self.assertTrue(self.index.candidates(key))
        self.assertFalse(self.index.candidates((key[0],key[1],'Q33',key[3],key[4])))

    def test_leading_zero_codes(self):
        self.assertIn('001',{e.scope.subject_id for e in self.index.entries.values()})
        self.assertNotIn('1',{e.scope.subject_id for e in self.index.entries.values()})

    def test_order_independent(self):
        other=build_source_index(self.items[::-1],replace(self.batch,panels=self.batch.panels[::-1]))
        self.assertEqual(tuple(other.entries),tuple(self.index.entries))
        self.assertEqual(other.entries,self.index.entries)
        self.assertEqual(other.by_question,self.index.by_question)
        self.assertEqual(other.by_scope,self.index.by_scope)

    def test_no_write_or_promotion(self):
        self.assertFalse(self.index.write_authorized)
        self.assertEqual(self.index.status,ValidationState.REVIEW_REQUIRED)

    def test_read_only_mappings(self):
        with self.assertRaises(TypeError): self.index.entries[self.observed().key]=self.observed()

    def test_wrong_kind(self):
        ref=self.observed(SourceKind.BASE).reference
        with self.assertRaisesRegex(SourceIndexError,'SOURCE_NOT_FOUND'):
            self.index.resolve(replace(ref,kind=SourceKind.STATISTIC))

    def test_unknown_id(self):
        with self.assertRaisesRegex(SourceIndexError,'SOURCE_NOT_FOUND'):
            self.index.resolve(replace(self.observed().reference,record_id='unregistered'))

    def test_foreign_workbook(self):
        ref=self.observed().reference
        foreign='f'*64
        with self.assertRaisesRegex(SourceIndexError,'SOURCE_NOT_FOUND'):
            self.index.resolve(replace(ref,workbook_sha256=foreign,locations=tuple(replace(p,workbook_id=foreign) for p in ref.locations)))

    def test_wrong_evidence(self):
        ref=self.observed().reference
        with self.assertRaisesRegex(SourceIndexError,'SOURCE_EVIDENCE_MISMATCH'):
            self.index.resolve(replace(ref,locations=(replace(ref.locations[0],coordinate='X999'),)))

    def test_incomplete_evidence(self):
        ref=self.observed().reference
        self.assertGreater(len(ref.locations),1)
        with self.assertRaisesRegex(SourceIndexError,'SOURCE_EVIDENCE_MISMATCH'):
            self.index.resolve(replace(ref,locations=ref.locations[:1]))

    def test_reordered_evidence(self):
        ref=self.observed().reference
        with self.assertRaisesRegex(SourceIndexError,'SOURCE_EVIDENCE_MISMATCH'):
            self.index.resolve(replace(ref,locations=ref.locations[::-1]))

    def test_absent_marker(self):
        e=next(x for x in self.index.entries.values() if x.key[1] is SourceKind.SIGNIFICANCE and x.record.state is MarkerState.ABSENT)
        self.assertIsNone(e.reference)
        parent=self.index.entries[(e.key[0],SourceKind.STATISTIC,e.key[2])]
        with self.assertRaisesRegex(SourceIndexError,'SOURCE_NOT_OBSERVED'):
            self.index.resolve(SourceReference(*e.key,parent.record.provenance))

    def test_marker_parent_and_blank(self):
        markers=[e for e in self.index.entries.values() if e.key[1] is SourceKind.SIGNIFICANCE]
        for e in markers:
            self.assertEqual(e.scope,self.index.entries[(e.key[0],SourceKind.STATISTIC,e.key[2])].scope)
        self.assertTrue(any(e.record.state is MarkerState.VERIFIED_BLANK and e.reference is not None for e in markers))

    def test_unaccepted_batch(self):
        with self.assertRaisesRegex(SourceIndexError,'BATCH_NOT_ACCEPTED'):
            build_source_index(self.items,replace(self.batch,extraction_status=ValidationState.REVIEW_REQUIRED))

    def test_unverified_panel(self):
        with self.assertRaisesRegex(SourceIndexError,'PANEL_NOT_ACCEPTED'):
            build_source_index(self.items,self.changed_panel(fingerprint_verified=False))

    def test_wrong_input_order(self):
        with self.assertRaises(InputValidationError): build_source_index(self.items[::-1],self.batch)

    def test_changed_catalog(self):
        c=self.batch.panels[0].catalog
        with self.assertRaisesRegex(SourceIndexError,'CANONICAL_EVIDENCE_MISMATCH'):
            build_source_index(self.items,self.changed_panel(catalog=replace(c,statistics=c.statistics[:-1])))

    def test_duplicate_workbook(self):
        with self.assertRaisesRegex(SourceIndexError,'DUPLICATE_WORKBOOK'):
            build_source_index((self.items[0],)*2,replace(self.batch,panels=(self.batch.panels[0],)*2))

    def test_final_fingerprint_guard(self):
        from app.skills.topline_generation import source_index
        verify=source_index.verify_fingerprint
        calls=[]
        def check(*args):
            calls.append(1)
            if len(calls)==3: raise InputValidationError('FINGERPRINT_MISMATCH','Synthetic change.')
            return verify(*args)
        with mock.patch.object(source_index,'verify_fingerprint',side_effect=check):
            with self.assertRaises(InputValidationError): build_source_index(self.items,self.batch)

    def test_malformed_decimal_stops_pipeline(self):
        with TemporaryDirectory() as temp:
            item=fixture(Path(temp)/'malformed.xlsx')
            wb=load_workbook(item.path)
            for ws in wb:
                for row in ws.iter_rows():
                    for cell in row:
                        if cell.value=='Q33.1 Synthetic':cell.value='Q33. 1 Synthetic'
            wb.save(item.path);wb.close()
            result=parse_panels((item,))
            self.assertIsNot(result.extraction_status,ValidationState.PASS)
            self.assertFalse(result.catalogs)
            self.assertIn('UNRESOLVED_QUESTION',{i.code for p in result.panels for i in p.issues})
