"""FastAPI application for Stretch4 Nav Webapp."""

import logging
import asyncio
import base64
import binascii
from contextlib import asynccontextmanager
import ipaddress
import math
import os
from functools import wraps
from tempfile import TemporaryDirectory
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlparse
from uuid import uuid4

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import stretch4_nav_webapp.modes  # noqa: F401 — register modes
from stretch4_nav_webapp.automation import ActionRejected, Automation
from stretch4_nav_webapp.automation_ros import RosAutomation
from stretch4_nav_webapp.clearance import Clearance, load_clearance, save_clearance
from stretch4_nav_webapp.exploration import validate_area, write_mask
from stretch4_nav_webapp.face_access import FaceEncoder, FaceRegistry, MAX_PHOTO
from stretch4_nav_webapp.perception import Perception, SOURCES
from stretch4_nav_webapp.presentation import FRONT, world, presentation_stops
from stretch4_nav_webapp.patrol_mapping import PatrolMap
from stretch4_nav_webapp.map_transform import (
    explored_bounds,
    has_backup,
    restore_backup,
    transform_map,
)
from stretch4_nav_webapp.maps_api import (
    import_map,
    list_maps,
    load_layer,
    load_locations,
    load_semantic_regions,
    save_layer,
    save_locations,
    save_map_from_slam,
    save_semantic_regions,
)
from stretch4_nav_webapp.modes.base import ModeContext, get_mode, list_modes
from stretch4_nav_webapp.dock_discovery import DockDiscovery
from stretch4_nav_webapp.docks import delete_dock, load_dock, save_dock
from stretch4_nav_webapp.nav_actions import (
    cancel_docking,
    dock_robot,
    dock_status,
    set_initial_pose,
    undock_robot,
)
from stretch4_nav_webapp.patrol_audio import blocking_person
from stretch4_nav_webapp.paths import default_maps_dir, occupancy_yaml
from stretch4_nav_webapp.process_manager import (
    ProcessManager,
    gamepad_cmd,
    process_running,
    stretch_body_server_cmd,
)
from stretch4_nav_webapp.robot_assets import resolve_mesh_path, rewrite_urdf_mesh_urls
from stretch4_nav_webapp.robot_link import ROBOT_MODES, RobotLink

logger = logging.getLogger(__name__)


PKG_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = PKG_DIR / "config" / "default.yaml"
FRONTEND_DIST = PKG_DIR / "static"


def _fetch_robot_description_param() -> str:
    """Best-effort: ros2 param get from common node names."""

    if not shutil.which("ros2"):
        return ""
    candidates = [
        ("/robot_state_publisher", "robot_description"),
        ("/stretch_driver", "robot_description"),
        ("robot_state_publisher", "robot_description"),
    ]
    for node, param in candidates:
        try:
            ros_cmd = ["ros2", "param", "get", "--no-daemon", node, param]
            setup = [
                "source /opt/ros/jazzy/setup.bash 2>/dev/null || true",
                "source ~/ament_ws/install/setup.bash 2>/dev/null || true",
            ]
            if os.path.exists("/opt/ros/jazzy/lib/librmw_zenoh_cpp.so"):
                setup.append("export RMW_IMPLEMENTATION=${RMW_IMPLEMENTATION:-rmw_zenoh_cpp}")
            setup.append(f"exec {shlex.join(ros_cmd)}")
            result = subprocess.run(
                ["bash", "-lc", "; ".join(setup)],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode != 0:
                continue
            text = result.stdout
            # Output like: String value is: <?xml ...
            marker = "String value is:"
            if marker in text:
                return text.split(marker, 1)[1].strip()
            if "<robot" in text:
                return text.strip()
        except Exception:
            continue
    return ""


def _read_robot_env() -> dict[str, str]:
    env: dict[str, str] = {}
    conf = Path("/etc/hello-robot/hello-robot.conf")
    if conf.is_file():
        for line in conf.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def _deep_update(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def _fetch_robot_description_from_config() -> str:
    """Build URDF from Stretch YAML config when robot_description is not live."""
    try:
        from stretch4_urdf import get_urdf
    except Exception:
        return ""

    robot_env = {**_read_robot_env(), **os.environ}
    fleet_id = robot_env.get("HELLO_FLEET_ID")
    fleet_path = Path(robot_env.get("HELLO_FLEET_PATH", str(Path.home() / "stretch_user"))).expanduser()
    if not fleet_id:
        return ""

    params: dict[str, Any] = {}
    for base in (Path("/etc/hello-robot"), fleet_path):
        for name in ("stretch_configuration_params.yaml", "stretch_user_params.yaml"):
            path = base / fleet_id / name
            if not path.is_file():
                continue
            try:
                with path.open("r", encoding="utf-8") as f:
                    _deep_update(params, yaml.safe_load(f) or {})
            except Exception:
                logger.exception("Failed to read robot params from %s", path)

    robot = params.get("robot") if isinstance(params.get("robot"), dict) else {}
    model_name = robot.get("model_name")
    batch_name = robot.get("batch_name")
    tool_name = robot.get("tool")
    if not (model_name and batch_name and tool_name):
        return ""

    try:
        return get_urdf(model_name, batch_name, tool_name, True)
    except Exception:
        logger.exception(
            "Failed to build URDF from robot params: model=%s batch=%s tool=%s",
            model_name,
            batch_name,
            tool_name,
        )
        return ""


class ModeStartBody(BaseModel):
    map_name: Optional[str] = None
    enable_filters: Optional[bool] = None  # legacy: true => both keepout+speed
    use_keepout: bool = False
    use_speed: bool = False
    # Set by the UI's "Start anyway" escape hatch: the readiness panel offers
    # Home/Stow but never forces them, so the guardrail must be skippable.
    skip_readiness: bool = False


class ConnectionBody(BaseModel):
    connected: bool


class RunstopBody(BaseModel):
    engaged: bool


class SaveMapBody(BaseModel):
    name: str = Field(..., min_length=1)


class LayerSaveBody(BaseModel):
    width: int
    height: int
    pixels: list[int]
    resolution: Optional[float] = None
    origin: Optional[list[float]] = None


class Location(BaseModel):
    id: Optional[str] = None
    name: str
    x: float
    y: float
    yaw: float = 0.0


class LocationsBody(BaseModel):
    locations: list[Location]


class FaceAccessBody(BaseModel):
    mode: Literal["off", "allow_list", "deny_list"] = "off"
    identity_ids: list[str] = Field(default_factory=list, max_length=100)


class SemanticRegion(BaseModel):
    # id is the pixel value painted into semantic.pgm.
    id: int = Field(..., ge=1, le=255)
    name: str = Field(..., min_length=1)
    color: str = "#3d9cf0"
    detection_enabled: bool = False
    face_access: Optional[FaceAccessBody] = None


class SemanticBody(BaseModel):
    regions: list[SemanticRegion]


class CropBox(BaseModel):
    left: int = Field(..., ge=0)
    top: int = Field(..., ge=0)
    width: int = Field(..., gt=0)
    height: int = Field(..., gt=0)


class TransformBody(BaseModel):
    crop: Optional[CropBox] = None
    # "keep" trims to the box; "remove" wipes the box to blank.
    crop_mode: Literal["keep", "remove"] = "keep"
    # Counter-clockwise, as the map looks on screen.
    rotate_deg: float = 0.0


class DockBody(BaseModel):
    # docking_station_link in the map frame: -y points out of the wall.
    x: float
    y: float
    yaw: float = 0.0


class GoalBody(BaseModel):
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)
    yaw: float = Field(0.0, allow_inf_nan=False)
    frame_id: Literal["map"] = "map"


class RouteBody(BaseModel):
    map_name: str
    location_ids: list[str] = Field(min_length=1, max_length=50)
    maintain_map: bool = True


class PatrolBody(BaseModel):
    waypoints: list[GoalBody] = Field(max_length=50)


class PatrolStartBody(BaseModel):
    map_name: str
    laps: int = Field(1, ge=1, le=10)
    maintain_map: bool = True
    loop: bool = False
    start_at: str | None = Field(None, pattern=r"^[0-9]{2}:[0-9]{2}$")
    zone: str = Field("UTC", max_length=64)
    daily: bool = False


class ClearanceBody(BaseModel):
    enabled: bool = True
    person_m: float = Field(ge=0.10, le=2.0, allow_inf_nan=False, strict=True)
    robot_m: float = Field(ge=0.10, le=2.0, allow_inf_nan=False, strict=True)


class AutoMapBody(BaseModel):
    arm_scan: bool = False
    name: str = Field(pattern=r"^[\w-]{1,80}$")
    minutes: float = Field(gt=0, le=120, allow_inf_nan=False)
    bounds: tuple[float, float, float, float]
    keepouts: list[tuple[float, float, float, float]] = Field(default_factory=list, max_length=20)


class PauseBody(BaseModel):
    minutes: float = Field(gt=0, le=120, allow_inf_nan=False)


class PerceptionBody(BaseModel):
    source: str = "right_head"
    sources: Optional[list[str]] = Field(default=None, min_length=1, max_length=len(SOURCES))
    face_id: bool = False
    weapon_alerts: bool = False


class FaceEnrollBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    photo_base64: str = Field(min_length=1, max_length=4 * ((MAX_PHOTO + 2) // 3))
    consent: Literal[True]


def load_config(path: Optional[Path] = None) -> dict:
    cfg_path = path or DEFAULT_CONFIG_PATH
    with cfg_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def create_app(
    *,
    config: Optional[dict] = None,
    maps_dir: Optional[Path] = None,
    process_manager: Optional[ProcessManager] = None,
    robot_link: Optional[RobotLink] = None,
) -> FastAPI:
    config = config or load_config()
    maps_root = Path(maps_dir) if maps_dir else (
        Path(config["maps_dir"]).expanduser() if config.get("maps_dir") else default_maps_dir()
    )
    pm = process_manager or ProcessManager()
    ctx = ModeContext(maps_dir=maps_root, process_manager=pm, config=config)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        await asyncio.to_thread(shutdown_automation)

    app = FastAPI(title="Stretch4 Nav Webapp", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.config = config
    app.state.maps_dir = maps_root
    app.state.pm = pm
    app.state.ctx = ctx
    # Bound once the camera helpers below exist; Find dock hands the head
    # camera back to the camera panel through it.
    discovery = DockDiscovery(pm, maps_root, config, restore_camera=lambda: _start_camera())
    link = robot_link or RobotLink.assume_connected(pm, config)
    app.state.robot_link = link

    def _stack_key():
        launch = pm.processes.get(f"mode:{pm.active_mode}")
        return (pm.active_mode, launch.started_at) if launch is not None else None

    robot = RosAutomation(
        config.get("automation", {}), lambda: pm.active_mode, lambda: link.connected,
        _stack_key, gamepad_active=lambda: process_running("stretch_gamepad_teleop"),
    )
    clearance_path = maps_root / ".dashboard-clearance.json"
    try:
        robot.clearance = load_clearance(clearance_path)
    except (OSError, TypeError, ValueError):
        robot.clearance_error = "Saved clearance settings could not be read. Save new clearance settings to continue."
        logger.exception("Could not load navigation clearance")
    auto_files = None

    def _stop_auto():
        nonlocal auto_files
        robot.disable_arm_scan()
        pm.stop_mode()
        robot.release_auto_gate()
        if auto_files is not None:
            auto_files.cleanup()
            auto_files = None

    def _save_auto(name):
        saved = save_map_from_slam(maps_root, name)
        scan = robot.arm_scan
        if scan is not None and scan.images:
            try:
                saved["arm_scan_images"] = scan.save_captures(maps_root / name)
            except OSError:
                logger.exception("Occupancy map saved but could not copy Auto Map arm captures")
                saved["arm_scan_error"] = "Could not save all arm scan images."
        return saved

    automation = Automation(robot, _save_auto, _stop_auto)
    automation.patrol_map = PatrolMap(maps_root, robot.patrol_sample, automation.lock)
    app.state.automation = automation

    def _perception_context():
        teleop = getattr(app.state, "teleop_context", lambda: None)()
        if link.connected and teleop is not None:
            return teleop
        if link.connected and pm.active_mode in ROBOT_MODES:
            return pm.active_mode, ctx.extras.get("nav_map_name") if pm.active_mode == "navigation" else None
        return None

    faces = FaceRegistry(maps_root / ".dashboard-private" / "faces.json")
    perception = Perception(maps_root, _perception_context, faces)

    automation.presentation_camera = perception

    @app.get("/api/quip-context")
    def quip_context():
        with automation.lock:
            odometry = robot.quip_odometry
            if (not link.connected or pm.active_mode != "navigation" or pm.stopping_mode
                    or automation.job["kind"] != "route" or automation.job["state"] != "driving"
                    or (automation.goal is None and "inspection_started" not in automation.job) or robot.runstop is not False or robot.runstop_latched
                    or robot.driver_mode != "navigation" or odometry is None
                    or time.monotonic() - odometry[0] >= 0.5):
                return {"active": False}
            audio = {k: automation.job[k] for k in ("presentation", "run_id", "alert") if k in automation.job}
            _, x, y = odometry
            plan = robot.quip_path
            goal_id = (automation.job.get("goal") or {}).get("id")
            _, speed, turn = robot.odom
        observations = perception.status(private=False)["observations"]
        labels = {item.get("label") for item in observations}
        events = [event for label, event in (("person", "human"), ("chair", "chair")) if label in labels]
        context = {"active": True, "x": x, "y": y, "events": events, **audio}
        if (goal_id and plan and time.monotonic() - plan[0] < 2.5
                and speed < 0.025 and abs(turn) < 0.06 and "person" in labels):
            stamp = blocking_person(observations, plan[1], robot.position())
            if stamp:
                context.update(blocked_at=stamp, goal_id=goal_id)
        return context

    def shutdown_automation():
        robot.disarm()
        perception.stop()
        automation.closed.set()
        if automation.worker is not None:
            automation.worker.join(timeout=6)
        automation._end_patrol()
        if automation.patrol_map.thread is not None:
            automation.patrol_map.thread.join(timeout=3)
        if robot.arm_scan is not None:
            try:
                robot.arm_scan.stop()
            except RuntimeError:
                logger.exception("Arm scan stop unconfirmed while closing the dashboard.")
                robot.emergency_stop()
        robot.close()

    def _serialized(fn):
        @wraps(fn)
        def run(*args, **kwargs):
            with automation.lock:
                return fn(*args, **kwargs)
        return run

    def _motion_request():
        _require_connected()
        if dock_status().get("state") in {"accepted", "active", "running", "docking", "undocking", "cancelling"}:
            raise HTTPException(409, "Finish the active docking task first.")
        if pm.active_mode != "navigation":
            raise HTTPException(409, "Start navigation and localize first.")
        _start_automation_ros()

    def _start_automation_ros():
        try:
            robot.start()
        except (ImportError, RuntimeError) as exc:
            raise HTTPException(503, f"Jazzy Nav2 Python interfaces unavailable. {exc}") from exc

    def _require_connected() -> None:
        if not link.connected:
            raise HTTPException(
                409, "The app is disconnected from the robot. Connect it from the header first."
            )

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/status")
    def status():
        # dongle_connected is a cheap filesystem check, safe for the 4s poll and
        # used by the global joystick icon. Homed/stowed live under /api/robot/readiness.
        from stretch4_nav_webapp.robot_status import dongle_connected

        return {
            "ok": True,
            "maps_dir": str(maps_root),
            "rosbridge_port": config.get("rosbridge_port", 9090),
            "ui_port": config.get("ui_port", 8080),
            "dongle_connected": dongle_connected(),
            "modes": list_modes(),
            **link.status(),
            **pm.status(),
        }

    @app.get("/api/robot/connection")
    def robot_connection():
        return link.status()

    @app.post("/api/robot/connection")
    @_serialized
    def set_robot_connection(body: ConnectionBody):
        """Connect to / disconnect from the robot. Only between runs, never mid-run."""
        blockers = link.blockers()
        if blockers and body.connected != link.connected:
            raise HTTPException(
                409, "Stop the robot first: " + "; ".join(blockers) + "."
            )
        if body.connected:
            link.connect()
        else:
            link.disconnect()
        return link.status()

    @app.get("/api/robot/readiness")
    def robot_readiness():
        from stretch4_nav_webapp.robot_status import get_readiness

        if not link.connected:
            # Nothing is asked of the robot while disconnected.
            return {"server_ok": False, "disconnected": True, "error": "Disconnected from the robot"}
        return get_readiness()

    @app.post("/api/robot/home")
    @_serialized
    def robot_home():
        _require_connected()
        _require_no_motion()
        from stretch4_nav_webapp.robot_status import start_home

        try:
            return start_home()
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/robot/stow")
    @_serialized
    def robot_stow():
        _require_connected()
        _require_no_motion()
        from stretch4_nav_webapp.robot_status import start_stow

        try:
            return start_stow()
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/robot/runstop")
    def robot_runstop(body: RunstopBody):
        """Engage (stop everything) or release the runstop.
        """
        from stretch4_nav_webapp.robot_status import set_runstop

        if not body.engaged:
            with automation.lock:
                if automation.job["state"] == "stop_unconfirmed":
                    raise HTTPException(409, "Confirm the active task has stopped before releasing Runstop.")
        else:
            robot.disarm()
        try:
            return set_runstop(body.engaged)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(503, str(exc)) from exc

    @app.post("/api/robot/gamepad/start")
    @_serialized
    def robot_gamepad_start():
        """Start gamepad teleop on demand (Actions menu).

        stretch_gamepad_teleop drives the robot through stretch_body_server, so
        bring that up first if nothing else has. Both are tracked in the process
        manager only when the app starts them, so stop_mode() leaves a system-wide
        gamepad alone.
        """
        _require_connected()
        _require_no_motion()
        if pm.active_mode in ("auto_mapping", "navigation"):
            raise HTTPException(409, "Stop Auto Map or Navigation before starting the gamepad.")
        body_server_started = False
        body_cmd = stretch_body_server_cmd()
        if body_cmd and Path(body_cmd).is_file() and not process_running("stretch_body_server"):
            pm.start("body_server", [body_cmd, "--launch"])
            body_server_started = True

        cmd = gamepad_cmd()
        if not (cmd and Path(cmd).is_file()):
            raise HTTPException(500, "stretch_gamepad_teleop not found on this robot")
        gamepad_started = False
        if not process_running("stretch_gamepad_teleop"):
            pm.start("gamepad", [cmd])
            gamepad_started = True
        return {
            "ok": True,
            "running": True,
            "gamepad_started": gamepad_started,
            "body_server_started": body_server_started,
        }

    def _camera_config() -> dict:
        cam = config.get("camera") or {}
        # `launches` is a list (driver + republish); `launch` is the legacy
        # single-command form.
        launches = cam.get("launches") or ([cam["launch"]] if cam.get("launch") else [])
        streams = list(cam.get("streams") or [])
        stock_head = cam.get("topic") == SOURCES["right_head"]["color"]
        stereo = os.environ.get("STRETCH_HEAD_STEREO") == "1"
        if os.environ.get("STRETCH_HEAD_CAMERAS") == "all":
            launches = [command.replace("use_left:=false", "use_left:=true").replace("use_center:=false", "use_center:=true")
                        if "luxonis.launch.py" in command else command for command in launches]
        if os.environ.get("STRETCH_HEAD_CAMERAS") == "right":
            launches = [command.replace("use_left:=true", "use_left:=false").replace("use_center:=true", "use_center:=false")
                        if "luxonis.launch.py" in command else command for command in launches]
            streams = [stream for stream in streams if stream["id"] not in {"left_head", "center_head"}]
            stereo = False
        if stereo:
            launches = [command.replace("use_left:=false", "use_left:=true") +
                        " use_stereo:=true stereo_max_rate:=5.0"
                        if "luxonis.launch.py" in command else command for command in launches]
        if not streams and cam.get("topic"):
            streams = [{"id": "right_head" if stock_head else "primary", "topic": cam["topic"],
                        "rotate_deg": cam.get("rotate_deg", 0), "label": cam.get("label") or "Camera"}]
            if stock_head and any("luxonis.launch.py" in command for command in launches):
                if any("use_left:=true" in command for command in launches):
                    streams.append({"id": "left_head", "label": "Left head camera", "rotate_deg": -90})
                if any("use_center:=true" in command for command in launches):
                    streams.append({"id": "center_head", "label": "Center head camera", "rotate_deg": 90})
        if stereo and any("luxonis.launch.py" in command for command in launches):
            streams.append({"id": "head_stereo", "label": "Calibrated head stereo", "rotate_deg": 0,
                            "message_type": "sensor_msgs/Image", "in_grid": False})
        return {
            "launches": [str(c) for c in launches],
            "post_start": [str(c) for c in (cam.get("post_start") or [])],
            "topic": cam.get("topic") or "",
            "rotate_deg": int(cam.get("rotate_deg", 0)),
            "label": cam.get("label") or "Camera",
            "streams": [
                {**stream, "topic": stream.get("topic") or SOURCES[stream["id"]]["color"]}
                for stream in streams
            ],
        }

    def _run_camera_post_start(commands: list[str]) -> None:
        """Retry one-shot ros2 commands (e.g. param set) until the camera node is up.

        The camera takes ~20-30s to appear on the graph, and runtime params die
        with the node — so this runs after every start, in the background,
        retrying each command until it succeeds or the deadline passes.
        """
        from stretch4_nav_webapp.process_manager import _load_robot_env, _prepare_ros_command

        env = os.environ.copy()
        env.update(_load_robot_env())
        env["PATH"] = f"{os.path.expanduser('~/.local/bin')}:{env.get('PATH', '')}"

        def worker() -> None:
            pending = list(commands)
            deadline = time.time() + 120
            while pending and time.time() < deadline:
                try:
                    res = subprocess.run(
                        _prepare_ros_command(shlex.split(pending[0])),
                        capture_output=True,
                        text=True,
                        timeout=20,
                        env=env,
                    )
                    if res.returncode == 0:
                        logger.info("camera post_start ok: %s", pending.pop(0))
                        continue
                except Exception:
                    pass
                time.sleep(5)
            if pending:
                logger.warning("camera post_start commands never applied: %s", pending)

        threading.Thread(target=worker, daemon=True, name="camera-post-start").start()

    camera_fallback = False

    def _start_camera() -> None:
        nonlocal camera_fallback
        cam = _camera_config()
        mp = pm.processes.get("camera")
        if mp and mp.running:
            return
        camera_fallback = False
        for i, launch in enumerate(cam["launches"]):
            gripper = pm.processes.get("camera:gripper")
            if gripper and gripper.running and "gripper_camera.launch.py" in launch:
                continue
            name = "camera" if i == 0 else f"camera:{i}"
            pm.start(name, shlex.split(launch))
        if cam["post_start"]:
            _run_camera_post_start(cam["post_start"])
        head = pm.processes.get("camera")
        stock = cam["topic"] == SOURCES["right_head"]["color"]
        if head and stock and cam["launches"] and "luxonis.launch.py" in cam["launches"][0]:
            args = shlex.split(cam["launches"][0])
            if "use_left:=true" in args or "use_center:=true" in args:
                threading.Thread(target=_watch_head_camera, args=(head,), daemon=True,
                                 name="head-camera-fallback").start()

    def _watch_head_camera(head) -> None:
        nonlocal camera_fallback
        if head.running and _head_frames_arrive(head):
            return
        with automation.lock:
            if (automation.closed.is_set() or pm.processes.get("camera") is not head or
                    discovery.running() or not link.connected):
                return
            camera_fallback = True
            logger.warning("Multi-camera head launch failed or delivered no right frames. Trying the right camera alone.")
            pm.start("camera", shlex.split(
                "ros2 launch stretch_core luxonis.launch.py use_left:=false use_center:=false use_right:=true"
            ))

    def _head_frames_arrive(head) -> bool:
        # Inspect a real JPEG so an advertised publisher with a stalled device
        # cannot suppress the compatibility retry. This probe never decodes it.
        try:
            import rclpy
            from rclpy.context import Context
            from rclpy.executors import SingleThreadedExecutor
            from rclpy.qos import qos_profile_sensor_data
            from rclpy.signals import SignalHandlerOptions
            from sensor_msgs.msg import CompressedImage
        except ImportError:
            # Without ROS bindings only an observable process exit can trigger the retry.
            return not automation.closed.wait(0.25) and head.running

        context = Context()
        node = executor = None
        try:
            rclpy.init(args=None, context=context, signal_handler_options=SignalHandlerOptions.NO)
            node = rclpy.create_node("dashboard_head_camera_probe", context=context)
            received = threading.Event()
            node.create_subscription(CompressedImage, SOURCES["right_head"]["color"],
                                     lambda message: received.set() if message.data else None,
                                     qos_profile_sensor_data)
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)
            deadline = time.monotonic() + 40
            while (time.monotonic() < deadline and head.running and pm.processes.get("camera") is head
                   and not automation.closed.is_set()):
                executor.spin_once(timeout_sec=0.25)
                if received.is_set():
                    return True
            return False
        except RuntimeError:
            logger.exception("Unable to inspect the head camera feed")
            return head.running
        finally:
            if executor is not None:
                executor.shutdown()
            if node is not None:
                node.destroy_node()
            context.try_shutdown()

    def _camera_proc_names() -> list[str]:
        return [n for n in pm.processes if n == "camera" or n.startswith("camera:")]

    @app.get("/api/camera/status")
    def camera_status():
        cam = _camera_config()
        processes = {name: proc for name, proc in list(pm.processes.items())
                     if name == "camera" or name.startswith("camera:")}
        head = processes.get("camera")
        streams = cam["streams"]
        unavailable = set()
        if (head is None and "camera:gripper" in processes) or (head and not head.running):
            unavailable.update({"right_head", "left_head", "center_head", "head_stereo"})
        if camera_fallback:
            unavailable.update({"left_head", "center_head", "head_stereo"})
        return {
            "running": any(proc.running for proc in processes.values()),
            "head_fallback": camera_fallback,
            "head_error": "Head camera launch exited. Check the head camera log on Stretch."
                          if head and not head.running else None,
            "processes": list(processes),
            "topic": cam["topic"],
            "rotate_deg": cam["rotate_deg"],
            "label": cam["label"],
            "streams": [{**item, "available": False} if item["id"] in unavailable else item for item in streams],
        }

    @app.post("/api/camera/start")
    @_serialized
    def camera_start():
        _require_connected()
        if discovery.running():
            # Both would open the same head camera device.
            raise HTTPException(409, "The head camera is busy finding the dock. Try again when that is done.")
        if not _camera_config()["launches"]:
            raise HTTPException(400, "No camera launch configured (config key: camera.launches)")
        _start_camera()
        return camera_status()

    @app.post("/api/camera/stop")
    @_serialized
    def camera_stop():
        for name in _camera_proc_names():
            pm.stop(name)
        return camera_status()

    @app.get("/api/modes")
    def modes():
        return {"modes": list_modes()}

    @app.post("/api/modes/{mode_id}/start")
    @_serialized
    def start_mode(mode_id: str, body: ModeStartBody = None):
        if body is None:
            body = ModeStartBody()
        mode = get_mode(mode_id)
        if not mode:
            raise HTTPException(404, f"Unknown mode: {mode_id}")
        if mode_id in ROBOT_MODES:
            _require_connected()
        _release_mode()
        try:
            kwargs: dict[str, Any] = {}
            if body.map_name is not None:
                kwargs["map_name"] = body.map_name
            if body.enable_filters is not None:
                kwargs["enable_filters"] = body.enable_filters
            kwargs["use_keepout"] = bool(body.use_keepout)
            kwargs["use_speed"] = bool(body.use_speed)
            kwargs["skip_readiness"] = bool(body.skip_readiness)
            return mode.start(ctx, **kwargs)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            logger.exception("Failed to start mode %s", mode_id)
            raise HTTPException(500, str(exc)) from exc

    @app.post("/api/modes/stop")
    @_serialized
    def stop_mode():
        _release_mode()
        pm.stop_mode()
        return {"ok": True, "stopped": True}

    def _require_no_motion():
        try:
            automation.require_idle()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    def _release_mode():
        try:
            automation.release_mode()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/automation")
    def automation_status():
        if link.connected and pm.active_mode == "navigation" and robot.node is None:
            with automation.lock:
                try:
                    robot.start()
                except ImportError:
                    pass
        return automation.status()

    @app.get("/api/navigation/clearance")
    @_serialized
    def get_clearance():
        return {**robot.clearance.status(), "error": robot.clearance_error, "editable": not automation.busy}

    def _store_clearance(profile):
        _require_connected()
        _require_no_motion()
        try:
            save_clearance(clearance_path, profile)
        except OSError as exc:
            raise HTTPException(503, f"Could not save navigation clearance. {exc}") from exc
        robot.clearance = profile
        robot.clearance_error = None
        return get_clearance()

    @app.put("/api/navigation/clearance")
    @_serialized
    def put_clearance(body: ClearanceBody):
        return _store_clearance(Clearance(**body.model_dump()))

    @app.delete("/api/navigation/clearance")
    @_serialized
    def reset_clearance():
        return _store_clearance(Clearance())

    def _face_local(request: Request):
        if request.client is None:
            return False
        try:
            if not ipaddress.ip_address(request.client.host).is_loopback:
                return False
            origin = request.headers.get("origin")
            return origin is None or urlparse(origin).hostname in {"127.0.0.1", "::1", "localhost"}
        except ValueError:
            return False

    def _require_face_local(request: Request):
        if not _face_local(request):
            raise HTTPException(403, "Manage Face ID and room access from the dashboard or terminal on Stretch.")

    @app.get("/api/perception")
    def perception_status(request: Request):
        return perception.status(private=_face_local(request))

    @app.post("/api/perception/start")
    def perception_start(body: PerceptionBody, request: Request):
        if _perception_context() is None:
            raise HTTPException(409, "Enable mapping or navigation before starting camera detections.")
        if body.face_id:
            _require_face_local(request)
        sources = body.sources if body.sources is not None else [body.source]
        if any(source not in SOURCES for source in sources):
            raise HTTPException(422, "Select a supported detection camera.")
        return _auto_request(perception.start, sources, body.face_id, body.weapon_alerts)

    @app.post("/api/perception/stop")
    def perception_stop():
        return perception.stop()

    @app.get("/api/perception/enrollment-frame/{source}")
    def enrollment_frame(source: str, request: Request):
        _require_face_local(request)
        frame = _auto_request(perception.enrollment_frame, source)
        return {"photo_base64": base64.b64encode(frame).decode("ascii")}

    @app.get("/api/perception/faces")
    def face_list(request: Request):
        _require_face_local(request)
        try:
            return {"identities": faces.list()}
        except (OSError, ValueError, KeyError) as exc:
            raise HTTPException(503, "The local face registry could not be read.") from exc

    @app.post("/api/perception/faces", status_code=201)
    def face_enroll(body: FaceEnrollBody, request: Request):
        _require_face_local(request)
        _require_connected()
        try:
            photo = base64.b64decode(body.photo_base64, validate=True)
            return faces.add(body.name, FaceEncoder().enroll(photo))
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(422, str(exc)) from exc
        except (ImportError, OSError, RuntimeError) as exc:
            raise HTTPException(503, str(exc)) from exc

    @app.delete("/api/perception/faces/{identity_id}")
    def face_remove(identity_id: str, request: Request):
        _require_face_local(request)
        _require_connected()
        try:
            removed = faces.remove(identity_id)
        except (OSError, ValueError, KeyError) as exc:
            raise HTTPException(503, "The local face registry could not be updated.") from exc
        if not removed:
            raise HTTPException(404, "The enrollment could not be found.")
        return {"removed": identity_id}

    @app.get("/api/navigation/goals/{goal_id}")
    def goal_status(goal_id: str):
        record = automation.goal_status(goal_id)
        if not record:
            raise HTTPException(404, "No goal with that action ID in this session.")
        return record

    @app.post("/api/mapping/auto/start")
    @_serialized
    def auto_start(body: AutoMapBody):
        nonlocal auto_files
        _require_connected()
        _require_no_motion()
        if pm.active_mode not in (None, "edit_map"):
            raise HTTPException(409, "Stop the current robot mode before starting Auto Map.")
        if (maps_root / body.name).exists():
            raise HTTPException(409, "Choose a new name for the Auto Map.")
        from stretch4_nav_webapp.robot_status import get_readiness

        readiness = get_readiness()
        if not all(readiness.get(key) is True for key in ("server_ok", "homed", "stowed")) or readiness.get("runstop_engaged") is not False:
            raise HTTPException(409, "Auto Map requires a homed, stowed robot with Runstop released.")
        if any(process_running(name) for name in ("stretch_gamepad_teleop", "stretch_driver")):
            raise HTTPException(409, "Stop external gamepad, teleoperation and driver processes first.")
        try:
            validate_area(body.bounds, body.keepouts)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        _start_automation_ros()
        if robot.node.count_publishers("/wheel_odom") or robot.node.count_publishers("/cmd_vel"):
            raise HTTPException(409, "Another ROS motion stack is still present.")
        robot.bounds, robot.keepouts = body.bounds, body.keepouts
        robot.disarm()
        robot.tf.clear()
        robot.map = (0, None)
        robot.latest_scan = None
        robot.mask_info = None
        robot.costmaps.clear()
        auto_files = TemporaryDirectory(prefix="stretch-auto-map-")
        try:
            mask = write_mask(auto_files.name, body.bounds, body.keepouts)
            robot.attach_auto_gate()
            if body.arm_scan:
                robot.enable_arm_scan(Path(auto_files.name) / "arm-scan")
            command = ["ros2", "launch", str(PKG_DIR / "config" / "auto_mapping.launch.py"), f"mask:={mask}"]

            def launch():
                pm.set_active_mode("auto_mapping", command)
                if body.arm_scan:
                    camera = next((entry for entry in _camera_config()["launches"] if "gripper_camera.launch.py" in entry),
                                  "ros2 launch stretch_core gripper_camera.launch.py")
                    pm.start("camera:gripper", shlex.split(camera))

            response = automation.start_auto(body.name, body.minutes * 60, launch)
            return response
        except Exception as exc:
            _stop_auto()
            raise HTTPException(503, f"Could not launch Auto Map. {exc}") from exc

    @app.post("/api/mapping/auto/pause")
    def auto_pause(body: PauseBody):
        return _auto_request(automation.pause, body.minutes * 60)

    @app.post("/api/mapping/auto/resume")
    def auto_resume():
        return _auto_request(automation.resume)

    @app.post("/api/mapping/auto/stop")
    def auto_stop():
        return _auto_request(automation.stop_save)

    @app.post("/api/mapping/auto/discard")
    def auto_discard():
        return _auto_request(automation.discard)

    def _auto_request(operation, *args, **kwargs):
        _require_connected()
        try:
            return operation(*args, **kwargs)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/mapping/save")
    @_serialized
    def mapping_save(body: SaveMapBody):
        _require_connected()
        if pm.active_mode == "auto_mapping":
            raise HTTPException(409, "Use Auto Map Stop & Save to confirm cancellation before saving.")
        try:
            return save_map_from_slam(maps_root, body.name)
        except Exception as exc:
            logger.exception("map save failed")
            raise HTTPException(500, str(exc)) from exc

    @app.get("/api/maps")
    def maps_list():
        return {"maps": list_maps(maps_root), "maps_dir": str(maps_root)}

    @app.post("/api/maps/{name}/setup")
    @_serialized
    def maps_setup(name: str):
        """Copy a map that isn't in the app's layout into maps/<name>/.

        The picker offers this for any map listed with needs_setup; the user's
        original files are left untouched.
        """
        try:
            dest = import_map(maps_root, name)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - unreadable image / bad YAML
            logger.exception("map setup failed for %s", name)
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "name": name, "path": str(dest)}

    @app.get("/api/maps/{name}/layer/{layer}")
    def maps_layer_get(name: str, layer: str):
        try:
            return load_layer(maps_root, name, layer)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/maps/{name}/layer/{layer}")
    @_serialized
    def maps_layer_save(name: str, layer: str, body: LayerSaveBody):
        meta = {}
        if body.resolution is not None:
            meta["resolution"] = body.resolution
        if body.origin is not None:
            meta["origin"] = body.origin
        try:
            return save_layer(
                maps_root,
                name,
                layer,
                width=body.width,
                height=body.height,
                pixels=body.pixels,
                meta=meta or None,
            )
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/maps/{name}/semantic")
    def get_semantic(name: str):
        return {"regions": load_semantic_regions(maps_root, name)}

    @app.put("/api/maps/{name}/semantic")
    def put_semantic(name: str, body: SemanticBody, request: Request):
        current = {room["id"]: room for room in load_semantic_regions(maps_root, name)}
        changes = []
        incoming = {room.id for room in body.regions}
        if any(room.get("face_access") for key, room in current.items() if key not in incoming):
            _require_face_local(request)
        for region in body.regions:
            data = region.model_dump()
            prior = current.get(region.id, {})
            before = prior.get("face_access")
            if "face_access" not in region.model_fields_set:
                data["face_access"] = before
            if data["face_access"] != before or before and data["detection_enabled"] != prior.get("detection_enabled", False):
                _require_face_local(request)
            changes.append(data)
        try:
            regions = save_semantic_regions(
                maps_root, name, changes
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"regions": regions}

    @app.get("/api/maps/{name}/transform")
    def get_transform_info(name: str):
        """What a "trim to the explored area" crop would use, and undo state."""
        try:
            return {
                "explored_bounds": explored_bounds(maps_root, name),
                "can_undo": has_backup(maps_root, name),
            }
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/maps/{name}/transform")
    @_serialized
    def post_transform(name: str, body: TransformBody):
        try:
            return transform_map(
                maps_root,
                name,
                crop=body.crop.model_dump() if body.crop else None,
                crop_mode=body.crop_mode,
                rotate_deg=body.rotate_deg,
            )
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/maps/{name}/transform/undo")
    @_serialized
    def post_transform_undo(name: str):
        try:
            return restore_backup(maps_root, name)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    def _patrol_path(name):
        yaml = occupancy_yaml(maps_root, name).resolve()
        if yaml.parent.parent != maps_root.resolve() or not yaml.is_file():
            raise HTTPException(404, "Map not found.")
        return yaml.with_suffix(".patrol.json")

    @app.get("/api/maps/{name}/landmarks")
    def map_landmarks(name: str):
        _patrol_path(name)
        return {"landmarks": perception.landmarks.read(name)}

    @app.get("/api/maps/{name}/patrol")
    @_serialized
    def get_patrol(name: str):
        path = _patrol_path(name)
        return PatrolBody.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else PatrolBody(waypoints=[])

    @app.put("/api/maps/{name}/patrol")
    @_serialized
    def save_patrol(name: str, body: PatrolBody):
        path = _patrol_path(name)
        temporary = path.with_suffix(".patrol.tmp")
        temporary.write_text(body.model_dump_json(), encoding="utf-8")
        temporary.replace(path)
        return body

    @app.post("/api/navigation/patrol")
    @_serialized
    def start_patrol(body: PatrolStartBody):
        _motion_request()
        name = body.map_name
        if name != ctx.extras.get("nav_map_name"):
            raise HTTPException(409, "The patrol map must match the active navigation map.")
        waypoints = get_patrol(name).waypoints
        if not waypoints:
            raise HTTPException(422, "Draw and save at least one patrol waypoint.")
        if len(waypoints) * body.laps > 50:
            raise HTTPException(422, "A patrol may visit up to 50 waypoints across all laps.")
        stops = [dict(point.model_dump(), name=f"Lap {lap} · waypoint {index}")
                 for lap in range(1, body.laps + 1) for index, point in enumerate(waypoints, 1)]
        return _auto_request(automation.start_navigation, "route", name, stops, body.maintain_map,
                             body.loop, body.start_at, body.zone, body.daily)

    @app.post("/api/navigation/patrol/lab-round-trip")
    @_serialized
    def start_lab_round_trip():
        name = "test_1_G_lab"
        if ctx.extras.get("nav_map_name") != name:
            raise HTTPException(409, "Load test_1_G_lab and start navigation for the lab patrol.")
        _motion_request()
        _auto_request(automation.require_idle)

        try:
            grid = load_layer(maps_root, name, "occupancy")
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(409, "The saved lab map could not be loaded.") from exc
        if (grid["width"], grid["height"], grid["resolution"], grid["origin"]) != (
                165, 226, 0.05, [-5.094, -7.54, 0.0]):
            raise HTTPException(409, "The lab map geometry has changed. Review the far-end waypoint.")
        end_x, end_y = -0.319, -6.315
        # The far-end waypoint is the center of pixel (95, 201) on the saved map.
        if grid["pixels"][201 * grid["width"] + 95] < 250:
            raise HTTPException(409, "The far-end waypoint is no longer on clear floor.")

        _auto_request(robot.confirm_idle)
        start = robot.map_pose()
        if start is None or not all(math.isfinite(value) for value in start):
            raise HTTPException(409, "Set the robot's pose before starting the lab patrol.")
        x, y, heading = start
        stops = [
            {"x": end_x, "y": end_y, "yaw": math.atan2(y - end_y, x - end_x), "name": "Far end of lab"},
            {"x": x, "y": y, "yaw": heading, "name": "Return to start"},
        ]
        return _auto_request(automation.start_navigation, "route", name, stops,
                             maintain_map=False, routine="lab-round-trip")

    @app.post("/api/navigation/presentation/{routine}")
    @_serialized
    def start_presentation(routine: Literal["hallway", "face", "prop"]):
        _motion_request()
        if ctx.extras.get("nav_map_name") != "big_map":
            raise HTTPException(409, "Load big_map and localize at the front of the classroom.")
        pose = robot.position()
        if pose is None or math.dist(pose, world(FRONT)) > 1.25:
            raise HTTPException(409, "Localize and stage Stretch at the marked front position.")
        if routine == "hallway" and not ctx.extras.get("nav_speed_enabled"):
            raise HTTPException(409, "Restart navigation with the speed filter enabled for the return door.")
        stops = _auto_request(presentation_stops, maps_root, routine)
        if routine != "hallway":
            _auto_request(automation.require_idle)
            camera = camera_start()
            if not any(stream["id"] == "head_stereo" and stream.get("available", True)
                       for stream in camera["streams"]):
                raise HTTPException(409, "Start Dashboard 3 with --presentation to enable calibrated stereo.")
        return _auto_request(automation.start_navigation, "route", "big_map", stops, False, presentation=routine)

    @app.get("/api/maps/{name}/locations")
    def get_locations(name: str):
        return {"locations": load_locations(maps_root, name)}

    @app.put("/api/maps/{name}/locations")
    @_serialized
    def put_locations(name: str, body: LocationsBody):
        locs = [loc.model_dump() for loc in body.locations]
        for i, loc in enumerate(locs):
            if not loc.get("id"):
                loc["id"] = f"loc_{i}_{loc['name']}"
        return {"locations": save_locations(maps_root, name, locs)}

    @app.post("/api/maps/{name}/locations", status_code=201)
    @_serialized
    def add_location(name: str, body: Location):
        if not occupancy_yaml(maps_root, name).is_file():
            raise HTTPException(404, "Set up the saved map before adding checkpoints.")
        if not body.name.strip() or not all(math.isfinite(value) for value in (body.x, body.y, body.yaw)):
            raise HTTPException(422, "Enter a checkpoint name and finite map coordinates.")
        location = {**body.model_dump(), "name": body.name.strip(), "id": uuid4().hex}
        save_locations(maps_root, name, [*load_locations(maps_root, name), location])
        return {"location": location}

    @app.get("/api/maps/{name}/dock")
    def get_dock(name: str):
        return {"dock": load_dock(maps_root, name)}

    @app.put("/api/maps/{name}/dock")
    def put_dock(name: str, body: DockBody):
        try:
            return {"dock": save_dock(maps_root, name, body.x, body.y, body.yaw)}
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.delete("/api/maps/{name}/dock")
    def remove_dock(name: str):
        return {"dock": delete_dock(maps_root, name)}

    @app.post("/api/navigation/goal")
    @_serialized
    def nav_goal(body: GoalBody):
        _motion_request()
        try:
            status = automation.start_navigation("single", ctx.extras.get("nav_map_name"), [body.model_dump()])
        except ActionRejected as exc:
            raise HTTPException(422, {"state": "action_rejected", "message": str(exc)}) from exc
        except RuntimeError as exc:
            raise HTTPException(409, {"state": "unavailable", "message": str(exc)}) from exc
        return {"ok": True, **body.model_dump(), **status, "goal_id": status["goal"]["id"]}

    @app.post("/api/navigation/route")
    @_serialized
    def nav_route(body: RouteBody):
        _motion_request()
        if body.map_name != ctx.extras.get("nav_map_name"):
            raise HTTPException(409, "The route map must match the active navigation map.")
        by_id = {str(loc.get("id") or f"legacy-{i}"): loc
                 for i, loc in enumerate(load_locations(maps_root, body.map_name))}
        stops = []
        for key in body.location_ids:
            if key not in by_id:
                raise HTTPException(422, f"Saved location {key!r} was not found.")
            loc = by_id[key]
            try:
                pose = GoalBody.model_validate(loc).model_dump()
            except ValueError as exc:
                raise HTTPException(422, f"Saved location {key!r} is invalid.") from exc
            stops.append({**pose, "id": key, "name": loc.get("name", key)})
        return _auto_request(automation.start_navigation, "route", body.map_name, stops, body.maintain_map)

    @app.post("/api/navigation/cancel")
    @_serialized
    def nav_cancel():
        # Cancel stops the robot whatever it is doing, a dock / undock included.
        try:
            was_busy = automation.busy
            res = automation.cancel()
            docking = cancel_docking() if not was_busy else {}
        except Exception as exc:
            raise HTTPException(503, str(exc)) from exc
        return {**res, "cancelled": res["state"] == "cancelled" or bool(docking.get("cancelled"))}

    @app.post("/api/navigation/initial_pose")
    @_serialized
    def nav_initial_pose(body: GoalBody):
        _require_connected()
        _require_no_motion()
        try:
            return set_initial_pose(body.x, body.y, body.yaw)
        except Exception as exc:
            logger.exception("initial pose failed")
            raise HTTPException(503, str(exc)) from exc

    def _on_dock() -> Optional[bool]:
        """The dock contacts are powered (adapter_voltage_present), or None if unknown."""
        from stretch4_nav_webapp.robot_status import get_readiness

        try:
            return get_readiness().get("plugged_in")
        except Exception:  # noqa: BLE001 - no reading is not a reason to refuse
            return None

    @app.post("/api/navigation/dock")
    @_serialized
    def nav_dock():
        _require_connected()
        _require_no_motion()
        map_name = ctx.extras.get("nav_map_name")
        if pm.active_mode != "navigation" or not map_name:
            raise HTTPException(409, "Start navigation before docking")
        dock = load_dock(maps_root, map_name)
        if not dock:
            raise HTTPException(
                409, f"No dock is marked on map '{map_name}'. Mark the dock on the map first."
            )
        # The docking server only short-circuits when the charger is CHARGING; on
        # a dock whose charger is idle it would drive off and dock all over again.
        if _on_dock() is True:
            return {"ok": True, "action": "dock", "started": False, "message": "Already on the dock."}
        try:
            return dock_robot(dock["x"], dock["y"], dock["yaw"])
        except Exception as exc:
            logger.exception("dock failed")
            raise HTTPException(503, str(exc)) from exc

    @app.post("/api/navigation/undock")
    @_serialized
    def nav_undock():
        _require_connected()
        _require_no_motion()
        if pm.active_mode != "navigation":
            raise HTTPException(409, "Start navigation before undocking.")
        if _on_dock() is False:
            return {"ok": True, "action": "undock", "started": False, "message": "Not on the dock."}
        try:
            return undock_robot()
        except Exception as exc:
            logger.exception("undock failed")
            raise HTTPException(503, str(exc)) from exc

    @app.post("/api/navigation/dock/discover/start")
    @_serialized
    def nav_discover_start():
        _require_connected()
        _require_no_motion()
        map_name = ctx.extras.get("nav_map_name")
        if pm.active_mode != "navigation" or not map_name:
            raise HTTPException(409, "Start navigation before looking for the dock")
        # The camera panel's driver holds the same head camera device: stop it
        # now, and the session restarts it when it ends.
        camera = pm.processes.get("camera")
        camera_was_on = bool(camera and camera.running)
        for name in _camera_proc_names():
            pm.stop(name)
        return discovery.start(map_name, camera_was_on=camera_was_on)

    @app.post("/api/navigation/dock/discover/stop")
    def nav_discover_stop():
        return discovery.stop()

    @app.get("/api/navigation/dock/discover")
    def nav_discover_status():
        return discovery.status()

    @app.get("/api/navigation/dock/status")
    def nav_dock_status():
        return dock_status()

    @app.get("/api/robot/meshes/{full_path:path}")
    def robot_mesh(full_path: str, v: str = ""):
        path = resolve_mesh_path(full_path)
        if not path or not path.is_file():
            raise HTTPException(404, f"Mesh not found: {full_path}")
        # a changed file gets a new URL.
        cache = "public, max-age=31536000, immutable" if v else "no-cache"
        return FileResponse(path, headers={"Cache-Control": cache})

    @app.get("/api/robot/description")
    def robot_description():
        urdf = _fetch_robot_description_param() or _fetch_robot_description_from_config()
        if not urdf:
            raise HTTPException(
                404,
                "robot_description not found and URDF could not be built from robot config",
            )
        host = "/api/robot/meshes"
        return {"urdf": rewrite_urdf_mesh_urls(urdf, host), "raw": True}

    @app.get("/api/robot/dock/description")
    def dock_description():
        """The charging dock's URDF (stretch4_urdf's docking_station accessory)."""
        try:
            from stretch4_urdf import get_accessory

            urdf = get_accessory("docking_station")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(404, f"docking_station URDF unavailable: {exc}") from exc
        return {"urdf": rewrite_urdf_mesh_urls(urdf, "/api/robot/meshes")}

    @app.post("/api/robot/rewrite-urdf")
    def rewrite_urdf(body: dict):
        """Rewrite package:// mesh URLs in a URDF string for the browser."""
        urdf = body.get("urdf") or ""
        if not urdf:
            raise HTTPException(400, "urdf required")
        host = body.get("mesh_base_url") or "/api/robot/meshes"
        return {"urdf": rewrite_urdf_mesh_urls(urdf, host)}

    if FRONTEND_DIST.is_dir():
        assets = FRONTEND_DIST / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/")
        def index():
            return FileResponse(FRONTEND_DIST / "index.html")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            candidate = FRONTEND_DIST / full_path
            if candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


app = create_app()
