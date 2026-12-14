import importlib.util
import unittest
from unittest.mock import patch

import pickup
import stretchctl


def sample(stamp, **fields):
    cup = dict(stamp=stamp, source="left_gripper", label="cup", kind="object",
               frame_size=[640, 480], box=[240, 160, 400, 320], confidence=.91)
    cup.update(fields)
    return dict(state="active", object_model=True, observations=[cup])


@patch("pickup.time.sleep", return_value=None)
@patch("pickup.time.time", return_value=100.)
class Camera(unittest.TestCase):
    def test_check_only_reads(self, *_):
        args = stretchctl.parser().parse_args(["pickup", "check"])
        with patch("stretchctl.request", side_effect=[sample(t) for t in (99.3, 99.3, 99.6, 99.9)]) as api:
            self.assertEqual(stretchctl.dispatch(args)["state"], "centered")
            self.assertEqual(api.call_count, 4)
            for call in api.call_args_list:
                self.assertEqual(call.args, (args.url, "/api/perception"))

    def test_rejections(self, *_):
        clutter = sample(100)
        clutter["observations"] *= 2
        for status in (sample(95), sample(100), sample(100, confidence=.2), clutter,
                       sample(100, source="right_gripper"), sample(100, label="person"),
                       sample(100, box=[1, 1, 90, 90])):
            with self.assertRaises(ValueError):
                pickup.alignment(lambda: status, "left_gripper")


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "Optional physics environment")
class Bench(unittest.TestCase):
    def test_lift(self):
        for offset in (-30, 0, 15):
            result = pickup.simulate(offset)
            self.assertEqual(result["state"], "held", result)
            self.assertGreaterEqual(result["lift_mm"], 27)

    def test_slip(self):
        result = pickup.simulate(mass_g=400)
        self.assertEqual(result["state"], "failed")
        self.assertIn("slipped", result["reason"])

    def test_unreachable(self):
        self.assertEqual(pickup.simulate(60)["phases"], [])
