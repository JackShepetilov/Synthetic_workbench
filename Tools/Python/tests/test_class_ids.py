from __future__ import annotations

import unittest

from synthetic_workbench.class_ids import head_width, validate_dense_class_ids


class DenseClassIdTests(unittest.TestCase):
    def test_five_and_twenty_one_class_sets_are_both_valid(self) -> None:
        self.assertEqual(validate_dense_class_ids([1, 2, 3, 4, 5], "five"), [1, 2, 3, 4, 5])
        self.assertEqual(
            validate_dense_class_ids(range(1, 22), "twenty-one"), list(range(1, 22))
        )

    def test_a_gap_is_rejected_because_background_is_label_zero(self) -> None:
        with self.assertRaises(ValueError) as caught:
            validate_dense_class_ids([1, 2, 4], "gapped")
        self.assertIn("dense class identifiers", str(caught.exception))

    def test_zero_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_dense_class_ids([0, 1, 2], "zero based")

    def test_duplicates_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_dense_class_ids([1, 2, 2], "duplicated")

    def test_empty_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_dense_class_ids([], "empty")

    def test_expected_set_can_still_be_pinned(self) -> None:
        validate_dense_class_ids([1, 2, 3, 4, 5], "pinned", expected=[1, 2, 3, 4, 5])
        with self.assertRaises(ValueError) as caught:
            validate_dense_class_ids(range(1, 22), "pinned", expected=[1, 2, 3, 4, 5])
        self.assertIn("expected class identifiers", str(caught.exception))

    def test_head_width_reserves_background(self) -> None:
        self.assertEqual(head_width([1, 2, 3, 4, 5]), 6)
        self.assertEqual(head_width(range(1, 22)), 22)
        with self.assertRaises(ValueError):
            head_width([])


if __name__ == "__main__":
    unittest.main()
