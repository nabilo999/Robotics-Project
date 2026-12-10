import base64
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from stretch4_nav_webapp import app as app_module
from stretch4_nav_webapp.face_access import FaceRegistry, access_result, match_face
from stretch4_nav_webapp.perception import CpuDetectors, Perception, SOURCES
from stretch4_nav_webapp.weapon_detection import ConfirmedWeapons, verified_label


def vector(index):
    return [float(i == index) for i in range(128)]


def test_enrollment_requires_local_consent_and_exports_only_labels(tmp_path, monkeypatch):
    class FakeEncoder:
        def enroll(self, data):
            assert data == b"test image"
            return vector(1)

    monkeypatch.setattr(app_module, "FaceEncoder", FakeEncoder)
    app = app_module.create_app(maps_dir=tmp_path)
    client = TestClient(app, client=("127.0.0.1", 51000))
    photo = base64.b64encode(b"test image").decode("ascii")
    path = "/api/perception/faces"
    assert client.post(path, json={"name": "Visitor", "photo_base64": photo, "consent": False}).status_code == 422
    assert client.post(path, headers={"Origin": "https://example.com"},
                       json={"name": "Visitor", "photo_base64": photo, "consent": True}).status_code == 403
    remote = TestClient(app, client=("192.0.2.1", 51000))
    assert remote.get(path).status_code == 403
    created = client.post(path, json={"name": "Visitor", "photo_base64": photo, "consent": True})
    assert created.status_code == 201, created.text
    identity = created.json()
    assert set(identity) == {"id", "name"}
    assert client.get(path).json()["identities"] == [identity]
    registry = tmp_path / ".dashboard-private" / "faces.json"
    assert "photo_base64" not in registry.read_text(encoding="utf-8")
    assert client.delete(f"{path}/{identity['id']}").status_code == 200
    assert client.get(path).json()["identities"] == []


def test_old_semantic_clients_preserve_saved_room_policy(tmp_path):
    app = app_module.create_app(maps_dir=tmp_path)
    client = TestClient(app, client=("127.0.0.1", 51000))
    room = {"id": 5, "name": "Lab", "detection_enabled": True}
    policy = {"mode": "deny_list", "identity_ids": ["a" * 32]}
    path = "/api/maps/test/semantic"
    response = client.put(path, json={"regions": [{**room, "face_access": policy}]})
    assert response.status_code == 200, response.text
    assert client.put(path, json={"regions": [{**room, "name": "Renamed Lab"}]}).json()["regions"][0]["face_access"] == policy
    remote = TestClient(app, client=("192.0.2.1", 51000))
    assert remote.put(path, json={"regions": [{**room, "face_access": None}]}).status_code == 403
    assert client.put(path, json={"regions": [{**room, "face_access": None}]}).status_code == 200
    assert "face_access" not in client.get(path).json()["regions"][0]


def test_face_match_and_policy_require_a_reliable_identity(tmp_path):
    registry = FaceRegistry(tmp_path / "registry.json")
    a = registry.add("A", vector(1))
    registry.add("B", vector(2))
    person = match_face(vector(1), registry.snapshot())
    assert person["id"] == a["id"]
    assert match_face(vector(3), registry.snapshot()) is None
    access = {"face_access": {"mode": "allow_list", "identity_ids": [a["id"]]}}
    assert access_result(access, person) == "allowed"
    assert access_result(access, None) == "review"
    access["face_access"]["mode"] = "deny_list"
    assert access_result(access, person) == "barred"
    assert access_result(None, person) is None
    registry.add("Similar to A", vector(1))
    assert match_face(vector(1), registry.snapshot()) is None


def test_weapon_verification_rejects_toys_and_matches_two_fresh_frames_from_same_camera():
    labels = ["gun", "knife", "toy_gun", "other"]
    assert verified_label(labels, [0.42, 0.22, 0.12, 0.15], 0.2, 0.025) == "gun"
    assert verified_label(labels, [0.42, 0.22, 0.43, 0.15], 0.2, 0.025) is None
    assert verified_label(labels, [0.42, 0.22, 0.40, 0.15], 0.2, 0.025) is None
    votes = ConfirmedWeapons()
    detection = {"label": "gun", "box": [10, 10, 30, 35], "confidence": 0.7}
    assert votes.update("left_head", 1, [detection]) == []
    assert votes.update("right_head", 1, [detection]) == []
    assert votes.update("left_head", 1, [detection]) == []
    assert votes.update("left_head", 2, [detection]) == [{**detection, "kind": "weapon"}]
    assert votes.update("right_head", 6, [detection]) == []


def test_camera_status_lists_each_stock_color_feed(tmp_path, monkeypatch):
    monkeypatch.delenv("STRETCH_HEAD_CAMERAS", raising=False)
    monkeypatch.delenv("STRETCH_HEAD_STEREO", raising=False)
    client = TestClient(app_module.create_app(maps_dir=tmp_path))
    status = client.get("/api/camera/status").json()
    assert status["topic"] == SOURCES["right_head"]["color"]
    assert status["running"] is False
    assert {camera["id"]: camera["topic"] for camera in status["streams"]} == {
        camera: source["color"] for camera, source in SOURCES.items() if camera != "head_stereo"
    }
    assert status["streams"][1]["rotate_deg"] == -90


def test_combined_perception_accepts_all_camera_sources():
    request = app_module.PerceptionBody(sources=list(SOURCES), weapon_alerts=True)
    assert request.sources == list(SOURCES)


def test_object_model_reports_supported_classes_beyond_furniture():
    detector = CpuDetectors.__new__(CpuDetectors)
    detector.size = 416
    detector.objects = Mock()
    prediction = SimpleNamespace(
        names={0: "person", 1: "chair", 2: "laptop"},
        boxes=SimpleNamespace(
            xyxy=Mock(tolist=Mock(return_value=[[0, 0, 10, 10]] * 3)),
            cls=Mock(tolist=Mock(return_value=[0, 1, 2])),
            conf=Mock(tolist=Mock(return_value=[0.7, 0.8, 0.9])),
        ),
    )
    detector.objects.predict.return_value = [prediction]
    assert [item["label"] for item in detector.detect(object(), include_face=False)] == [
        "person", "chair", "laptop",
    ]


def test_private_face_label_is_removed_on_remote_view_and_after_revocation(tmp_path):
    registry = FaceRegistry(tmp_path / "registry.json")
    a = registry.add("Visitor", vector(1))
    camera = Perception(tmp_path, lambda: ("navigation", "lab"), registry)
    camera.face_id = True
    import time

    camera.latest["left_head"] = (
        time.monotonic(), ("navigation", "lab"), [{"face_match": a, "room_access": "allowed", "source": "left_head"}],
    )
    assert camera.status()["observations"][0]["face_match"] == a
    assert "face_match" not in camera.status(private=False)["observations"][0]
    registry.remove(a["id"])
    assert camera.status()["observations"][0]["room_access"] == "review"
