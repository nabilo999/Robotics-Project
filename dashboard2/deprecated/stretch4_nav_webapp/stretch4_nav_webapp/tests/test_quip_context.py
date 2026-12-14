import time

from fastapi.testclient import TestClient

from stretch4_nav_webapp.app import create_app
from stretch4_nav_webapp.perception import Perception


def test_person_has_to_be_localized_on_the_nearby_path():
    from stretch4_nav_webapp.patrol_audio import blocking_person

    path = [(i / 10, 0) for i in range(40)]
    person = {"label": "person", "map_xy": [1, 0.1], "stamp": 22.5}
    assert blocking_person([person], path, (0, 0)) == 22.5
    for coordinates in (None, [1, 1], [3, 0], [-1, 0]):
        assert blocking_person([{**person, "map_xy": coordinates}], path, (0, 0)) is None
    assert blocking_person([{**person, "label": "chair"}], path, (0, 0)) is None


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
