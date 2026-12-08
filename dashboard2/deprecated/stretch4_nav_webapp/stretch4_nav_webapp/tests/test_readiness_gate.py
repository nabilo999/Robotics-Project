"""The readiness guardrail must block by default and be skippable on request.

The preflight screen *offers* Home/Stow rather than forcing them, so the UI needs
an escape hatch ("Start anyway") that reaches the backend as
``skip_readiness=True``. Without the flag the guardrail must still fire —
otherwise the default path silently loses its safety check.
"""

import tempfile
from pathlib import Path

import pytest

from stretch4_nav_webapp.app import ModeStartBody, load_config
from stretch4_nav_webapp.modes import mapping as mapping_mod
from stretch4_nav_webapp.modes import navigation as navigation_mod
from stretch4_nav_webapp.modes.base import ModeContext
from stretch4_nav_webapp.modes.mapping import MappingMode
from stretch4_nav_webapp.modes.navigation import NavigationMode


class _RecordingPM:
    def __init__(self):
        self.started = []
        self.active_mode = None

    def set_active_mode(self, mode_id, cmd, **_kwargs):
        self.active_mode = mode_id
        self.started.append((mode_id, cmd))

    def start(self, name, cmd):
        self.started.append((name, cmd))

    def stop_mode(self):
        pass


def _ctx():
    maps_dir = Path(tempfile.mkdtemp())
    (maps_dir / "down").mkdir()
    for name in ("map.yaml", "map.pgm"):
        (maps_dir / "down" / name).write_text("x")
    return ModeContext(
        maps_dir=maps_dir,
        process_manager=_RecordingPM(),
        config=load_config(),
        extras={},
    )


@pytest.fixture
def blocked(monkeypatch):
    """Make require_ready() behave as it does on an un-homed robot."""

    def _raise(mode_id):
        raise ValueError(f"Robot not ready for {mode_id}: robot is not homed.")

    monkeypatch.setattr(navigation_mod, "require_ready", _raise)
    monkeypatch.setattr(mapping_mod, "require_ready", _raise)
    # Mapping otherwise shells out to look for helper binaries / processes.
    monkeypatch.setattr(mapping_mod, "_stretch_body_server_cmd", lambda: None)
    monkeypatch.setattr(mapping_mod, "_gamepad_cmd", lambda: None)


def test_navigation_blocks_when_not_ready(blocked):
    with pytest.raises(ValueError, match="not homed"):
        NavigationMode().start(_ctx(), map_name="down")


def test_navigation_starts_when_readiness_skipped(blocked):
    res = NavigationMode().start(_ctx(), map_name="down", skip_readiness=True)
    assert res["ok"] is True
    assert any(tok.startswith("map:=") for tok in res["command"])


def test_navigation_refuses_gamepad_teleop_even_when_readiness_is_skipped(monkeypatch):
    monkeypatch.setattr(navigation_mod, "process_running", lambda name: name == "stretch_gamepad_teleop")
    ctx = _ctx()
    with pytest.raises(ValueError, match="Stop gamepad teleoperation"):
        NavigationMode().start(ctx, map_name="down", skip_readiness=True)
    assert ctx.process_manager.started == []


def test_only_manual_mapping_requires_the_gamepad_dongle(monkeypatch):
    from stretch4_nav_webapp import robot_status

    monkeypatch.setattr(robot_status, "get_readiness", lambda: {
        "server_ok": True, "homed": True, "stowed": True, "dongle_connected": False,
    })
    robot_status.require_ready("navigation")
    with pytest.raises(ValueError, match="gamepad dongle"):
        robot_status.require_ready("mapping")


@pytest.mark.parametrize("mode", ["navigation", "auto_mapping"])
def test_automated_modes_reject_gamepad_start_and_stop_for_a_conflict(mode, tmp_path):
    from fastapi.testclient import TestClient
    from stretch4_nav_webapp.app import create_app
    from stretch4_nav_webapp.automation_ros import RosAutomation

    app = create_app(maps_dir=tmp_path)
    app.state.pm.active_mode = mode
    response = TestClient(app).post("/api/robot/gamepad/start")
    assert response.status_code == 409
    assert "before starting the gamepad" in response.json()["detail"]

    robot = RosAutomation({}, lambda: mode, lambda: True)
    kind = "auto" if mode == "auto_mapping" else mode
    assert robot.issue(kind) == "Waiting for robot telemetry."
    robot.gamepad_running = True
    assert "Gamepad teleoperation is running" in robot.issue(kind)


def test_mapping_blocks_when_not_ready(blocked):
    with pytest.raises(ValueError, match="not homed"):
        MappingMode().start(_ctx())


def test_mapping_starts_when_readiness_skipped(blocked):
    ctx = _ctx()
    res = MappingMode().start(ctx, skip_readiness=True)
    assert res["ok"] is True
    assert ctx.process_manager.active_mode == "mapping"


def test_skip_readiness_defaults_to_false():
    # A body without the field (every existing client) keeps the guardrail.
    assert ModeStartBody().skip_readiness is False
    assert ModeStartBody(map_name="down").skip_readiness is False


def test_start_mode_forwards_skip_readiness(monkeypatch):
    """The API layer must marshal the flag.

    ``start_mode`` builds its kwargs field by field rather than splatting the
    model, so a missing line there would silently re-arm the guardrail for the
    UI's "Start anyway" button while every unit test below still passed.
    """
    from fastapi.testclient import TestClient

    from stretch4_nav_webapp import app as app_mod

    seen: dict = {}

    class _Mode:
        id = "navigation"

        def start(self, ctx, **kwargs):
            seen.clear()
            seen.update(kwargs)
            return {"ok": True}

    monkeypatch.setattr(app_mod, "get_mode", lambda mode_id: _Mode())
    client = TestClient(app_mod.create_app(maps_dir=Path(tempfile.mkdtemp())))

    client.post("/api/modes/navigation/start", json={"map_name": "down", "skip_readiness": True})
    assert seen["skip_readiness"] is True

    client.post("/api/modes/navigation/start", json={"map_name": "down"})
    assert seen["skip_readiness"] is False
