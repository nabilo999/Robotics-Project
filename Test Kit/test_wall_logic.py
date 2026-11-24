"""Run without ROS/hardware: python3 -m unittest discover -s . -p 'test_*.py'."""
import math
import unittest

from wall_logic import front_clearance, sample_is_fresh


def wall_scan(x=1.0):
    # A vertical wall at x, plus infinite returns outside its visible angles.
    angles = [math.radians(i) for i in range(-90, 91)]
    return [x / math.cos(a) if abs(a) < math.radians(85) else math.inf for a in angles]


class WallLogicTests(unittest.TestCase):
    def clearance(self, ranges):
        return front_clearance(ranges, -math.pi / 2, math.pi / 180,
                               0.05, 100.0, 0.30, 0.30)

    def test_distance_is_from_front_edge_not_scan_origin(self):
        self.assertAlmostEqual(self.clearance(wall_scan(0.70)), 0.40)

    def test_close_obstacle_in_corridor_overrides_distant_wall(self):
        ranges = wall_scan(2.0)
        ranges[110] = 0.45
        self.assertLess(self.clearance(ranges), 0.15)

    def test_obstacle_outside_corridor_is_not_a_front_wall(self):
        ranges = wall_scan(2.0)
        ranges[170] = 0.60
        self.assertAlmostEqual(self.clearance(ranges), 1.70)

    def test_unknown_or_out_of_range_forward_readings_fail_closed(self):
        for value in (math.nan, -math.inf, -1.0, 0.0, 101.0):
            with self.subTest(value=value):
                ranges = wall_scan()
                ranges[90] = value
                with self.assertRaises(ValueError):
                    self.clearance(ranges)

    def test_all_infinite_is_not_permission_to_drive(self):
        with self.assertRaises(ValueError):
            self.clearance([math.inf] * 181)

    def test_partial_scan_or_bad_metadata_fails_closed(self):
        for minimum, increment in ((0.0, math.pi / 180), (-math.pi / 2, 0.0), (math.nan, 0.1)):
            with self.assertRaises(ValueError):
                front_clearance(wall_scan(), minimum, increment, 0.05, 100.0, 0.3, 0.3)

    def test_receive_time_and_acquisition_time_must_both_be_fresh(self):
        self.assertTrue(sample_is_fresh(9.9, 99.9, 10.0, 100.0))
        self.assertFalse(sample_is_fresh(9.0, 99.9, 10.0, 100.0))
        self.assertFalse(sample_is_fresh(9.9, 99.0, 10.0, 100.0))
        self.assertFalse(sample_is_fresh(9.9, 101.0, 10.0, 100.0))
        self.assertFalse(sample_is_fresh(9.9, 0.0, 10.0, 100.0))
        self.assertFalse(sample_is_fresh(9.9, math.nan, 10.0, 100.0))


if __name__ == "__main__":
    unittest.main()
