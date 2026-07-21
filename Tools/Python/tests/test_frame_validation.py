import unittest

import numpy as np

from synthetic_workbench.frame_validation import decode_instance_ids, visible_box


class FrameValidationTests(unittest.TestCase):
    def test_rgb_encoding_round_trip_and_inclusive_box(self) -> None:
        mask = np.zeros((5, 7, 3), dtype=np.uint8)
        instance_id = 0x030201
        mask[1:4, 2:6] = (0x01, 0x02, 0x03)
        id_map = decode_instance_ids(mask)
        self.assertEqual(visible_box(id_map, instance_id), ((2, 1, 4, 3), 12))


if __name__ == "__main__":
    unittest.main()

