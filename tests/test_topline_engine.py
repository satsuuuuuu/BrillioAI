import unittest

from app.services.topline_engine import _extract_q_code


class ExtractQuestionCodeTests(unittest.TestCase):
    def test_preserves_decimal_question_subcodes(self) -> None:
        self.assertEqual(_extract_q_code("Q33.1 LIKING ON AFTERTASTE"), "Q33.1")
        self.assertEqual(_extract_q_code("Q33.2 LIKING ON AFTERTASTE"), "Q33.2")
        self.assertNotEqual(
            _extract_q_code("Q33.1 LIKING ON AFTERTASTE"),
            _extract_q_code("Q33.2 LIKING ON AFTERTASTE"),
        )


if __name__ == "__main__":
    unittest.main()
