import json
from types import SimpleNamespace
from threading import Event

from fastapi.testclient import TestClient

from stretch4_nav_webapp.app import create_app
from stretch4_nav_webapp.automation import action_result
from stretch4_nav_webapp import automation_ros
from stretch4_nav_webapp.landmarks import Landmarks
from stretch4_nav_webapp.process_manager import ProcessManager


def test_landmark_merges_repeated_static_views_without_persisting_people(tmp_path):
    room = tmp_path / "lab"
    room.mkdir()
    (room / "map.yaml").write_text("image: map.pgm", encoding="utf-8")
    registry = Landmarks(tmp_path)
    for step in range(8):
        registry.observe("lab", [
            {"label": "chair", "map_xy": [1 + step * 0.01, 2]}, {"label": "person", "map_xy": [2, 3]},
        ], 100 + step)
    saved = Landmarks(tmp_path).read("lab")
    assert len(saved) == 1 and saved[0]["label"] == "chair"
    assert 1 < saved[0]["x"] < 1.10
    assert not registry.read("../other")
    registry.observe("lab", [{"label": "chair", "map_xy": [4, 2]}], 110)
    assert len(registry.read("lab")) == 1
    assert not any((room / name).exists() for name in ("map.pgm", "semantic.png"))


def test_patrol_can_be_saved_loaded_and_rejects_out_of_scope_map(tmp_path):
    room = tmp_path / "lab"
    room.mkdir()
    (room / "map.yaml").write_text("image: map.pgm", encoding="utf-8")
    client = TestClient(create_app(maps_dir=tmp_path))
    assert client.get("/api/maps/lab/patrol").json() == {"waypoints": []}
    waypoint = dict(x=1.0, y=2.0, yaw=0.1, frame_id="map")
    assert client.put("/api/maps/lab/patrol", json={"waypoints": [waypoint]}).status_code == 200
    assert client.get("/api/maps/lab/patrol").json() == {"waypoints": [waypoint]}
    assert json.loads((room / "map.patrol.json").read_text()) == {"waypoints": [waypoint]}
    assert client.put("/api/maps/other/patrol", json={"waypoints": [waypoint]}).status_code == 404
    assert client.put("/api/maps/lab/patrol", json={"waypoints": [waypoint] * 51}).status_code == 422


def test_nav2_error_102_surfaces_controller_tf_failure():
    reply = action_result(SimpleNamespace(status=6, result=SimpleNamespace(error_code=102, error_msg="")))
    assert reply["state"] == "aborted" and reply["error_code"] == 102
    assert "TF error" in reply["error_msg"]


def test_controller_cancel_precedes_odometry_check_after_abort(monkeypatch):
    events = []
    response = SimpleNamespace(status=6, result=SimpleNamespace(error_code=102, error_msg=""))
    future = SimpleNamespace(done=lambda: True, result=lambda: response)
    handle = SimpleNamespace(goal_id=SimpleNamespace(uuid=bytes(16)), get_result_async=lambda: future)
    goal = automation_ros.NavGoal(handle, lambda: None, stop_controller=lambda: events.append("cancel child"))
    monkeypatch.setattr(automation_ros, "confirm_stationary", lambda odom: events.append("check odometry"))
    goal.result()
    goal.confirm_stop()
    assert events == ["cancel child", "check odometry"]


def test_failed_head_launcher_retries_right_and_keeps_gripper_streams(tmp_path, monkeypatch):
    manager = ProcessManager()
    retried = Event()

    def launch(name, command):
        fallback = "use_left:=false" in command
        manager.processes[name] = SimpleNamespace(running=name != "camera" or fallback)
        if fallback:
            retried.set()

    monkeypatch.setattr(manager, "start", launch)
    client = TestClient(create_app(config={"camera": {
        "launches": ["ros2 launch stretch_core luxonis.launch.py use_left:=true use_center:=true use_right:=true",
                     "ros2 launch stretch_core gripper_camera.launch.py"],
        "topic": "/cameras_head/right/image_raw/compressed",
        "streams": [{"id": item, "label": item} for item in
                    ("left_head", "center_head", "right_head", "left_gripper", "right_gripper")],
    }}, process_manager=manager, maps_dir=tmp_path))
    assert client.post("/api/camera/start").status_code == 200
    assert retried.wait(timeout=2)
    state = client.get("/api/camera/status").json()
    assert state["running"] and state["head_fallback"]
    assert {item["id"] for item in state["streams"] if item.get("available", True)} == {
        "right_head", "left_gripper", "right_gripper",
    }
    assert {item["id"] for item in state["streams"] if item.get("available") is False} == {
        "left_head", "center_head",
    }
