import time

from fastapi.testclient import TestClient

from stretch4_nav_webapp.app import create_app
from stretch4_nav_webapp.perception import Perception


def test_quips_follow_dashboard_route_and_current_odometry(tmp_path, monkeypatch):
    app = create_app(maps_dir=tmp_path)
    client = TestClient(app)
    automation = app.state.automation
    robot = automation.robot
    route = "/api/quip-context"

    app.state.pm.active_mode = "navigation"
    robot.driver_mode = "navigation"
    robot.runstop = False
    robot.quip_odometry = (time.monotonic(), 2.0, 3.0)
    automation.goal = object()
    automation.job = {"kind": "single", "state": "driving"}
    assert client.get(route).json() == {"active": False}

    monkeypatch.setattr(Perception, "status", lambda self, private: {
        "observations": [{"label": "person"}, {"label": "chair"}],
    })
    automation.job["kind"] = "route"
    robot.quip_odometry = (time.monotonic(), 2.0, 3.0)
    assert client.get(route).json() == {"active": True, "x": 2.0, "y": 3.0, "events": ["human", "chair"]}

    robot.runstop = True
    assert client.get(route).json() == {"active": False}
    robot.runstop = False
    robot.quip_odometry = (time.monotonic() - 1, 2.0, 3.0)
    assert client.get(route).json() == {"active": False}
