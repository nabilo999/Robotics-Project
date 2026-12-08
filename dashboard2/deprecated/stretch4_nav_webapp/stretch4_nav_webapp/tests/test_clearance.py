import math
from types import SimpleNamespace as NS

from fastapi.testclient import TestClient
import pytest

from stretch4_nav_webapp.app import create_app
from stretch4_nav_webapp.clearance import Clearance, guard_reason, inflation_for, nearest_return


def test_selected_profile_persists_across_clients_and_blocks_edits_during_motion(tmp_path):
    app = create_app(maps_dir=tmp_path)
    client = TestClient(app)
    path = "/api/navigation/clearance"
    assert client.get(path).json()["effective_gap_m"] is None
    response = client.put(path, json={"person_m": 0.75, "robot_m": 0.9})
    assert response.status_code == 200, response.text
    assert response.json()["effective_gap_m"] == 0.9
    app.state.automation.job.update(state="driving")
    assert client.put(path, json={"person_m": 0.4, "robot_m": 0.6}).status_code == 409
    reopened = TestClient(create_app(maps_dir=tmp_path))
    assert reopened.get(path).json()["effective_gap_m"] == 0.9
    assert reopened.put(path, json={"person_m": -1, "robot_m": 0.6}).status_code == 422
    assert reopened.delete(path).json()["enabled"] is False


def test_corrupt_settings_block_motion_until_replaced(tmp_path):
    (tmp_path / ".dashboard-clearance.json").write_text("bad:", encoding="utf-8")
    app = create_app(maps_dir=tmp_path)
    client = TestClient(app)
    assert "could not be read" in client.get("/api/navigation/clearance").json()["error"]
    assert "could not be read" in app.state.automation.robot._check_clearance(0)
    response = client.put("/api/navigation/clearance", json={"person_m": 0.5, "robot_m": 0.7})
    assert response.json()["error"] is None


def test_scan_uses_base_transform_and_treats_all_invalid_readings_as_unavailable():
    transform = NS(translation=NS(x=0.15, y=0, z=0), rotation=NS(x=0, y=0, z=0, w=1))
    scan = NS(ranges=[math.nan, 0.5, math.inf, 0.01],
              angle_min=0, angle_increment=math.pi / 2, range_min=0.03, range_max=6)
    assert nearest_return(scan, transform) == pytest.approx(math.hypot(0.5, 0.15))
    scan.ranges = [math.nan, 0.01]
    assert nearest_return(scan, transform) is None


def test_gap_accounts_for_footprint_speed_and_larger_requested_distance():
    profile = Clearance(enabled=True, person_m=0.75, robot_m=0.35)
    assert guard_reason(profile, surface=1.25, radius=0.25, linear_speed=0.18) is None
    assert "Clearance stop" in guard_reason(profile, surface=1.10, radius=0.25, linear_speed=0.18)
    assert "footprint" in guard_reason(profile, surface=None, radius=math.nan, linear_speed=0)
    radius, scale = inflation_for((0.9, 3.0), radius=0.25, gap=profile.gap)
    assert radius == pytest.approx(1.1) and scale < 3.0
