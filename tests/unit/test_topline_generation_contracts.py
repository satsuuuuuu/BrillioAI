from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
import unittest

from app.skills.topline_generation.contracts import (
    BaseKind, MarkerState, Metric, NumericValue, RespondentBase,
    ResponseKind, SignificanceRecord, SourceLocation,
    SourceStatisticalRecord, StatisticalIdentity, StatisticalScope,
    SubjectKind, Unit, ValidationState, ValueState,
)


class ToplineContractTests(unittest.TestCase):
    def setUp(self):
        self.loc = SourceLocation("synthetic-1", "Percents", "C12")
        self.scope = StatisticalScope(
            "SYNTHETIC", "PANEL-1", "Q33.1", "T1",
            SubjectKind.PRODUCT, "101", ("Overall", "Product"),
            "CONDITION-A",
        )
        self.identity = StatisticalIdentity(self.scope, Metric.MEAN)

    def test_decimal_question_subcodes_remain_distinct(self):
        other = replace(self.scope, question_id="Q33.2")
        self.assertNotEqual(self.scope, other)
        self.assertEqual(self.scope.question_id, "Q33.1")

    def test_preference_identifier_preserved(self):
        self.assertEqual(replace(self.scope, question_id="P1").question_id, "P1")

    def test_banner_and_condition_affect_identity(self):
        self.assertNotEqual(self.scope, replace(self.scope, condition_id="B"))
        self.assertNotEqual(self.scope, replace(self.scope, banner_path=("First tried",)))

    def test_zero_and_missing_are_distinct(self):
        zero = NumericValue(0, Decimal("0"), Unit.COUNT, ValueState.PRESENT)
        missing = NumericValue(None, None, Unit.COUNT, ValueState.MISSING)
        self.assertNotEqual(zero, missing)
        self.assertEqual(zero.normalized, Decimal("0"))
        self.assertIsNone(missing.normalized)

    def test_missing_cannot_be_normalized_to_zero(self):
        with self.assertRaises(ValueError):
            NumericValue(None, Decimal("0"), Unit.COUNT, ValueState.MISSING)

    def test_precision_and_units_preserved(self):
        value = NumericValue("76.123456", Decimal("76.123456"), Unit.PERCENT, ValueState.PRESENT)
        self.assertEqual(value.normalized, Decimal("76.123456"))
        self.assertNotEqual(value, replace(value, unit=Unit.PROPORTION))

    def test_nonfinite_and_float_normalized_values_rejected(self):
        for invalid in (Decimal("NaN"), Decimal("Infinity"), 1.2):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                NumericValue("1.2", invalid, Unit.SCALE_POINT, ValueState.PRESENT)

    def test_weighted_base_can_be_fractional(self):
        value = NumericValue("43.25", Decimal("43.25"), Unit.WEIGHTED_COUNT, ValueState.PRESENT)
        base = RespondentBase("B1", self.scope, BaseKind.WEIGHTED_RESPONDENTS, value, (self.loc,))
        self.assertEqual(base.value.normalized, Decimal("43.25"))

    def test_fractional_unweighted_count_rejected(self):
        with self.assertRaises(ValueError):
            NumericValue("43.25", Decimal("43.25"), Unit.COUNT, ValueState.PRESENT)

    def test_base_unit_conflict_rejected(self):
        value = NumericValue(10, Decimal("10"), Unit.PERCENT, ValueState.PRESENT)
        with self.assertRaises(ValueError):
            RespondentBase("B1", self.scope, BaseKind.UNWEIGHTED_RESPONDENTS, value, (self.loc,))

    def test_response_net_and_category_are_distinct(self):
        category = StatisticalIdentity(self.scope, Metric.PERCENTAGE, ResponseKind.CATEGORY, "A")
        net = replace(category, response_kind=ResponseKind.NET)
        self.assertNotEqual(category, net)

    def test_source_record_requires_provenance(self):
        value = NumericValue(5, Decimal("5"), Unit.SCALE_POINT, ValueState.PRESENT)
        with self.assertRaises(ValueError):
            SourceStatisticalRecord("R1", self.identity, "Synthetic question", value, ())
        record = SourceStatisticalRecord("R1", self.identity, "Synthetic question", value, (self.loc,))
        self.assertEqual(record.validation, ValidationState.NOT_VALIDATED)
        with self.assertRaises(FrozenInstanceError):
            record.record_id = "R2"

    def test_marker_case_and_symbols_preserved(self):
        for raw in ("a", "A", "+", "++"):
            marker = SignificanceRecord("R1", "101", MarkerState.PRESENT, raw, (self.loc,))
            self.assertEqual(marker.raw_marker, raw)
            self.assertEqual(marker.validation, ValidationState.NOT_VALIDATED)

    def test_blank_and_absent_markers_are_distinct(self):
        blank = SignificanceRecord("R1", "101", MarkerState.VERIFIED_BLANK, None, (self.loc,))
        absent = SignificanceRecord("R1", "101", MarkerState.ABSENT, None)
        self.assertNotEqual(blank, absent)
        with self.assertRaises(ValueError):
            SignificanceRecord("R1", "101", MarkerState.ABSENT, None, (self.loc,))

    def test_invalid_value_state_rejected(self):
        with self.assertRaises(ValueError):
            NumericValue(None, None, Unit.COUNT, "OTHER")

    def test_metric_unit_conflict_rejected(self):
        value = NumericValue(25, Decimal("25"), Unit.PERCENT, ValueState.PRESENT)
        with self.assertRaises(ValueError):
            SourceStatisticalRecord("R1", self.identity, "Synthetic question", value, (self.loc,))

    def test_invalid_coordinate_rejected(self):
        for coordinate in ("A0", "XFE1", "A1048577", "C"):
            with self.subTest(coordinate=coordinate), self.assertRaises(ValueError):
                SourceLocation("synthetic-1", "Percents", coordinate)

    def test_suppressed_and_unavailable_keep_raw_evidence(self):
        suppressed = NumericValue("*", None, Unit.PERCENT, ValueState.SUPPRESSED)
        unavailable = NumericValue("N/A", None, Unit.PERCENT, ValueState.UNAVAILABLE)
        self.assertNotEqual(suppressed, unavailable)
        self.assertEqual(suppressed.raw, "*")

    def test_shared_group_scope_distinct(self):
        shared = replace(self.scope, subject_kind=SubjectKind.SHARED_GROUP)
        self.assertNotEqual(shared, self.scope)


if __name__ == "__main__":
    unittest.main()
