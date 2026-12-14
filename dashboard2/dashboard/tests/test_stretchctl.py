import unittest
from unittest.mock import patch

import stretchctl


class StretchCtlTest(unittest.TestCase):
    def check(self, argv, path, method="GET", body=None):
        args = stretchctl.parser().parse_args(argv)
        with patch("stretchctl.request") as request:
            stretchctl.dispatch(args)
        request.assert_called_once_with(args.url, "/api/" + path, *([method, body] if method != "GET" else []))

    def test_auto_start_and_lifecycle(self):
        self.check(["auto", "start", "lab", "--minutes", "3", "--bounds", "-1", "-1", "4", "2",
                    "--keepout", "1", "1", "2", "2"],
                   "mapping/auto/start", "POST",
                   {"name": "lab", "minutes": 3.0, "bounds": [-1, -1, 4, 2], "keepouts": [[1, 1, 2, 2]]})
        self.check(["auto", "pause", "2"], "mapping/auto/pause", "POST", {"minutes": 2.0})
        self.check(["auto", "resume"], "mapping/auto/resume", "POST", {})
        self.check(["auto", "retry-save"], "mapping/auto/stop", "POST", {})

    def test_route_goal_and_perception(self):
        self.check(["route", "start", "lab", "b", "a", "b"], "navigation/route", "POST",
                   {"map_name": "lab", "location_ids": ["b", "a", "b"]})
        self.check(["route", "cancel"], "navigation/cancel", "POST", {})
        self.check(["goal", "status", "abc123"], "navigation/goals/abc123")
        self.check(["detect", "start", "--source", "head_stereo"], "perception/start", "POST",
                   {"source": "head_stereo"})
        self.check(["detect", "stop"], "perception/stop", "POST", {})

    def test_drawn_patrol_schedule_and_loop(self):
        self.check(["route", "start-drawn", "lab", "--loop"], "navigation/patrol", "POST",
                   {"map_name": "lab", "laps": 1, "loop": True})
        self.check(["route", "start-drawn", "lab", "--laps", "2", "--start-at", "09:00",
                    "--zone", "America/New_York", "--daily"], "navigation/patrol", "POST",
                   {"map_name": "lab", "laps": 2, "start_at": "09:00",
                    "zone": "America/New_York", "daily": True})

    def test_clearance_uses_shared_robot_settings(self):
        self.check(["clearance", "show"], "navigation/clearance")
        self.check(["clearance", "set", "--person", "0.8", "--robot", "0.6"],
                   "navigation/clearance", "PUT", {"enabled": True, "person_m": 0.8, "robot_m": 0.6})

    def test_append_checkpoint(self):
        self.check(["map", "checkpoint-add", "lab", "Door", "1", "-0.4", "--yaw", "1.57"],
                   "maps/lab/locations", "POST", {"name": "Door", "x": 1, "y": -0.4, "yaw": 1.57})

    def test_multi_camera_detection_options_and_local_face_list(self):
        self.check(["detect", "start", "--source", "left_head", "--source", "head_stereo",
                    "--face-id", "--weapon-alerts"], "perception/start", "POST",
                   {"sources": ["left_head", "head_stereo"], "face_id": True, "weapon_alerts": True})
        self.check(["faces", "list"], "perception/faces")
