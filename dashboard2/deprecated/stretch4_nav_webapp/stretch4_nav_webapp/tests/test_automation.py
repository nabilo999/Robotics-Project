from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from stretch4_nav_webapp.automation import ActionRejected, Automation, action_result
from stretch4_nav_webapp.automation_ros import NavGoal
from stretch4_nav_webapp.exploration import allowed, write_mask
from stretch4_nav_webapp.perception import rotate_translate, zone_at


class Goal:
    def __init__(self, number):
        self.id = str(number)
        self.response = None
        self.stopped = False

    def result(self):
        return self.response

    def confirm_stop(self):
        self.stopped = True

    def cancel(self):
        self.confirm_stop()
        return {"state": "cancelled", "status": 5, "stop_confirmed": True}


class Robot:
    def __init__(self):
        self.pose = (0, 0)
        self.angle = 0.0
        self.goals = []
        self.reason = None
        self.target = None
        self.reject = False
        self.disarm = MagicMock()
        self.emergency_stop = MagicMock()
        self.renew_motion = MagicMock()

    def issue(self, mode):
        return self.reason

    def send(self, stop):
        if self.reject:
            raise ActionRejected("Action server declined the goal.")
        goal = Goal(len(self.goals) + 1)
        self.goals.append(goal)
        return goal

    def position(self):
        return self.pose

    def acknowledge_runstop(self):
        pass

    def frontier(self, attempts, deadline, interrupt):
        return self.target


@pytest.fixture
def controller():
    clock = SimpleNamespace(now=0)
    robot = Robot()
    save = MagicMock(side_effect=lambda name: {"name": name})
    stop = MagicMock()
    automation = Automation(robot, save, stop, clock=lambda: clock.now)
    automation.run_worker = lambda: None
    return automation, robot, clock, save, stop


def reply(status, code=None, message=None):
    result = SimpleNamespace()
    if code is not None:
        result.error_code = code
    if message is not None:
        result.error_msg = message
    return action_result(SimpleNamespace(status=status, result=result))


def test_loop_requires_reconfirmed_readiness_and_can_cancel_between_rounds(controller):
    auto, robot, *_ = controller
    wall = datetime(2026, 12, 12, 9, tzinfo=timezone.utc)
    auto.wall_clock = lambda: wall
    auto.start_navigation("route", "Lab", [{"x": 0, "y": 0}], loop=True)
    robot.goals[-1].response = reply(4)
    auto.tick()
    assert auto.busy and auto.status()["state"] == "waiting_patrol"
    assert robot.goals[-1].stopped
    wall += timedelta(seconds=4)
    auto.tick()
    assert len(robot.goals) == 2
    robot.goals[-1].response = reply(4)
    auto.tick()
    auto.cancel()
    wall += timedelta(seconds=4)
    auto.tick()
    assert len(robot.goals) == 2 and auto.status()["state"] == "cancelled"


def test_daily_patrol_starts_once_and_disarms_for_runstop(controller):
    auto, robot, *_ = controller
    wall = datetime(2026, 12, 12, 8, 59, tzinfo=timezone.utc)
    auto.wall_clock = lambda: wall
    status = auto.start_navigation("route", "Lab", [{"x": 0, "y": 0}], start_at="09:00", daily=True)
    assert status["state"] == "waiting_patrol"
    auto.tick()
    assert not robot.goals
    wall += timedelta(minutes=1)
    auto.tick()
    robot.goals[-1].response = reply(4)
    auto.tick()
    assert auto.status()["next_start"] == "2026-12-13T09:00:00+00:00"
    robot.reason = "Runstop was engaged."
    auto.tick()
    robot.reason = None
    wall += timedelta(days=1)
    auto.tick()
    assert len(robot.goals) == 1 and auto.status()["state"] == "failed"


def test_unconfirmed_scheduled_start_remains_locked(controller):
    from stretch4_nav_webapp.automation import MotionUnconfirmed
    auto, robot, *_ = controller
    wall = datetime(2026, 12, 12, 8, 59, tzinfo=timezone.utc)
    auto.wall_clock = lambda: wall
    auto.start_navigation("route", "Lab", [{"x": 0, "y": 0}], start_at="09:00")
    robot.send = MagicMock(side_effect=MotionUnconfirmed("Unknown action state"))
    wall += timedelta(minutes=1)
    auto.tick()
    assert auto.busy and auto.status()["state"] == "stop_unconfirmed"
    auto.tick()
    robot.send.assert_called_once()


def test_turn_then_forward_progress_reaches_target(controller):
    auto, robot, clock, *_ = controller
    auto.start_navigation("single", "Lab", [{"x": 1, "y": 0}])
    clock.now = 7
    robot.angle = 1.6
    auto.tick()
    assert not robot.goals[0].stopped
    clock.now = 17
    robot.pose = (0.4, 0)
    auto.tick()
    clock.now = 25
    robot.pose = (1, 0)
    robot.goals[0].response = reply(4, 0)
    auto.tick()
    assert auto.status()["state"] == "completed"
    assert auto.goal_status("1")["stop_confirmed"] is True


def test_turn_without_translation_nav2_abort_keeps_result_and_confirms_stop(controller):
    auto, robot, clock, *_ = controller
    auto.start_navigation("single", "Lab", [{"x": 1, "y": 0}])
    clock.now = 10
    robot.angle = 1.6
    robot.goals[0].response = reply(6, 105, "Failed to make progress")
    auto.tick()
    assert auto.status()["state"] == "failed"
    assert robot.pose == (0, 0)
    assert robot.goals[0].stopped
    assert auto.goal_status("1") == {
        "id": "1", "target": {"x": 1, "y": 0}, "state": "aborted",
        "status": 6, "error_code": 105, "error_msg": "Failed to make progress",
        "stop_confirmed": True,
    }


def test_turn_without_translation_watchdog_cancels_when_nav2_has_no_result(controller):
    auto, robot, clock, *_ = controller
    auto.start_navigation("single", "Lab", [{"x": 1, "y": 0}])
    robot.angle = 1.6
    clock.now = 18
    auto.tick()
    assert auto.status()["state"] == "failed"
    result = auto.goal_status("1")
    assert result["status"] == 5
    assert result["stop_confirmed"]
    assert "No positional progress" in result["stop_reason"]


def test_readiness_and_rejection_are_distinct_from_later_abort(controller):
    auto, robot, *_ = controller
    robot.reason = "Waiting for fresh map-to-base localization."
    with pytest.raises(RuntimeError, match="localization"):
        auto.start_navigation("single", "Lab", [{"x": 1, "y": 0}])
    assert not robot.goals
    robot.reason = None
    robot.reject = True
    with pytest.raises(ActionRejected):
        auto.start_navigation("single", "Lab", [{"x": 1, "y": 0}])
    assert auto.status()["goal"]["state"] == "rejected"
    assert "Nav2 aborted" in reply(6)["error_msg"]


def test_route_stops_on_unreachable_waypoint(controller):
    auto, robot, _, _, _ = controller
    auto.start_navigation("route", "Lab", [
        {"name": "Door", "x": 1, "y": 0}, {"name": "Chair", "x": 2, "y": 0},
        {"name": "Hall", "x": 3, "y": 0},
    ])
    robot.goals[0].response = reply(4, 0)
    robot.pose = (1, 0)
    auto.tick()
    robot.goals[1].response = reply(6, 207, "No valid path")
    auto.tick()
    task = auto.status()
    assert task["state"] == "failed"
    assert task["index"] == 1
    assert task["goal"]["target"]["name"] == "Chair"
    assert task["reason"] == "No valid path"
    assert len(robot.goals) == 2


@pytest.mark.parametrize("reason", ["LiDAR stale", "Runstop", "Localization lost"])
def test_loss_of_state_stops_route(controller, reason):
    auto, robot, *_ = controller
    auto.start_navigation("route", "Lab", [{"x": 1, "y": 0}])
    robot.reason = reason
    auto.tick()
    assert auto.status()["state"] == "failed"
    assert auto.status()["reason"] == reason
    assert robot.goals[0].stopped


def test_auto_timer_freezes_while_paused_and_expiry_saves(controller):
    auto, robot, clock, save, stop = controller
    robot.target = {"x": 1, "y": 0}
    auto.start_auto("partial", 60, lambda: None)
    auto.tick()
    auto.tick()
    clock.now = 10
    paused = auto.pause(60)
    assert robot.goals[0].stopped
    assert paused["remaining_seconds"] == 50
    with pytest.raises(RuntimeError, match="timer"):
        auto.resume()
    clock.now = 90
    auto.tick()
    assert auto.status()["state"] == "paused"
    assert len(robot.goals) == 1
    auto.resume()
    auto.tick()
    clock.now = 140
    auto.tick()
    assert robot.goals[1].stopped
    assert auto.status()["state"] == "saved"
    assert auto.status()["reason"] == "Active mapping time elapsed."
    save.assert_called_once_with("partial")
    stop.assert_called_once()


def test_auto_save_failure_retries_without_starting_motion(controller):
    auto, robot, _, save, stop = controller
    save.side_effect = [RuntimeError("Map saver unavailable"), {"name": "partial"}]
    auto.start_auto("partial", 60, lambda: None)
    auto.tick()
    auto.tick()   # Exhausted reachable frontiers.
    assert auto.status()["state"] == "save_failed"
    assert "Map saver unavailable" in auto.status()["save_error"]
    stop.assert_not_called()
    assert auto.stop_save()["state"] == "saved"
    assert not robot.goals
    assert save.call_count == 2


def test_no_first_motion_if_timer_expires_during_planning(controller):
    auto, robot, clock, save, _ = controller
    auto.start_auto("short", 1, lambda: None)
    auto.tick()

    def plan(*_):
        clock.now = 1.2
        return {"x": 1, "y": 0}

    robot.frontier = plan
    auto.tick()
    assert not robot.goals
    save.assert_called_once_with("short")


def test_unconfirmed_cancel_requests_runstop_and_keeps_motion_locked(controller):
    auto, robot, *_ = controller
    auto.start_navigation("single", "Lab", [{"x": 1, "y": 0}])
    robot.goals[0].cancel = MagicMock(side_effect=RuntimeError("No odometry"))
    assert auto.cancel()["state"] == "stop_unconfirmed"
    robot.emergency_stop.assert_called_once()
    with pytest.raises(RuntimeError, match="active robot task"):
        auto.release_mode()


def test_real_action_adapter_checks_fresh_stationary_odom(monkeypatch):
    now = [0]
    monkeypatch.setattr("stretch4_nav_webapp.automation_ros.time.monotonic", lambda: now[0])
    monkeypatch.setattr("stretch4_nav_webapp.automation_ros.time.sleep", lambda delay: now.__setitem__(0, now[0] + delay))
    handle = MagicMock()
    handle.goal_id.uuid = [221] * 16
    future = handle.get_result_async.return_value
    future.done.return_value = True
    future.result.return_value = SimpleNamespace(status=6, result=SimpleNamespace(error_code=105))
    goal = NavGoal(handle, lambda: (now[0], 0.3 if now[0] < 0.5 else 0, 0))
    assert goal.result()["error_code"] == 105
    goal.confirm_stop()
    assert now[0] >= 0.75
    goal.odometry = lambda: (now[0], 0, 0.2)
    with pytest.raises(RuntimeError, match="stationary"):
        goal.confirm_stop()


def test_keepout_and_boundary_are_encoded_in_mask(tmp_path):
    from PIL import Image
    import yaml

    bounds, keepouts = (-1, -1, 3, 3), [(1, 1, 2, 2)]
    path = write_mask(tmp_path, bounds, keepouts)
    yaml_data = yaml.safe_load(path.read_text())
    image = Image.open(tmp_path / yaml_data["image"])
    assert allowed((0, 0), bounds, keepouts)
    assert not allowed((1.5, 1.5), bounds, keepouts)
    assert not allowed((-0.9, 0), bounds, keepouts)
    assert image.getpixel((80, image.height - 81)) == 255
    assert image.getpixel((110, image.height - 111)) == 0
    assert image.getpixel((0, 0)) == 0


def test_zone_boundary_depth_and_across_doorway():
    rooms = [{"id": 3, "name": "Room", "detection_enabled": True},
             {"id": 8, "name": "Hall"}]
    grid = {"origin": [0, 0, 0], "width": 10, "height": 10, "resolution": 0.20,
            "pixels": ([8] * 5 + [3] * 5) * 10}
    transform = SimpleNamespace(rotation=SimpleNamespace(x=0, y=0, z=0, w=1),
                                translation=SimpleNamespace(x=0.5, y=1, z=0))
    # A person projected from the hallway into the neighboring room.
    assert zone_at(grid, rooms, rotate_translate((1, 0, 0), transform))["zone"] == "Room"
    assert zone_at(grid, rooms, (0.5, 1))["enabled"] is False
    assert zone_at(grid, rooms, (1.0, 1))["zone"] == "Zone unknown"
    assert zone_at(grid, rooms, None)["zone"] == "Zone unknown"
