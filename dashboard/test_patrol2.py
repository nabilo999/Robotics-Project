import unittest
from threading import Event
from types import SimpleNamespace

from patrol2 import Observation, Patrol2


class Patrol2Test(unittest.TestCase):
    def setUp(self):
        self.mission = Patrol2()
        self.zones = (dict(origin=[0, 0, 0], resolution=1, width=2, height=2,
                           pixels=[1, 2, 0, 0]), {1: "restricted", 2: "unrestricted"})
        self.mission.zones = self.zones

    def report(self, key, x, kind="person"):
        return self.mission.observe(Observation(run_id=self.mission.id, event_id=key, kind=kind, x=x, y=1.5))

    def test_report_uses_detected_position_and_suppresses_duplicates(self):
        self.assertFalse(self.report("a", 0.5))
        self.assertTrue(self.report("b", 1.5))
        self.assertFalse(self.report("b", 1.5))
        self.assertTrue(self.report("c", -1, "weapon"))
        self.assertEqual([a["zone"] for a in self.mission.snapshot()["alerts"]], ["unlabelled", "unrestricted"])

    def test_resume_interrupted_checkpoint_then_wrap(self):
        self.mission.pause_seconds = 0
        stopped = Event()
        visits = []

        def leg(point, stop, pause):
            visits.append(point["name"])
            if len(visits) == 1:
                self.report("a", 1.5)
                return False
            if len(visits) == 4:
                stopped.set()
            return True

        robot = SimpleNamespace(patrol_zones=lambda name: self.zones, stationary=lambda: True,
                                check_patrol_entry=lambda: None, patrol_leg=leg)
        self.mission.run(robot, "office", [{"name": "A"}, {"name": "B"}], stopped, lambda name: None)
        self.assertEqual(visits, ["A", "A", "B", "A"])
