#!/usr/bin/env python3
"""Control the running dashboard robot API from a terminal using the standard library."""

import argparse
import base64
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


def request(base, path, method="GET", body=None):
    payload = None if body is None else json.dumps(body, allow_nan=False).encode()
    req = Request(base.rstrip("/") + path, data=payload, method=method,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=100) as response:
        return json.load(response)


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--url", default=os.environ.get("STRETCH_DASHBOARD_URL", "http://127.0.0.1:8081"))
    groups = cli.add_subparsers(dest="group", required=True)
    pickup = groups.add_parser("pickup", help="Simulation and read-only alignment").add_subparsers(dest="action", required=True)
    sim = pickup.add_parser("simulate")
    sim.add_argument("--offset-mm", type=float, default=15)
    sim.add_argument("--mass-g", type=float, default=40)
    check = pickup.add_parser("check")
    check.add_argument("--source", choices=["left_gripper", "right_gripper"], default="left_gripper")
    robot = groups.add_parser("robot").add_subparsers(dest="action", required=True)
    for action in ("connect", "disconnect", "readiness", "home", "stow", "runstop", "release"):
        robot.add_parser(action)

    modes = groups.add_parser("mode").add_subparsers(dest="action", required=True)
    modes.add_parser("status")
    modes.add_parser("stop")
    modes.add_parser("manual-map")
    nav = modes.add_parser("navigate")
    nav.add_argument("map")
    nav.add_argument("--keepout", action="store_true")
    nav.add_argument("--speed", action="store_true")

    maps = groups.add_parser("map").add_subparsers(dest="action", required=True)
    maps.add_parser("list")
    for action in ("save", "locations", "rooms", "setup"):
        maps.add_parser(action).add_argument("map")
    checkpoint = maps.add_parser("checkpoint-add", help="Save a checkpoint in map coordinates.")
    checkpoint.add_argument("map")
    checkpoint.add_argument("name")
    checkpoint.add_argument("x", type=float)
    checkpoint.add_argument("y", type=float)
    checkpoint.add_argument("--yaw", type=float, default=0, help="Heading in radians")
    room = maps.add_parser("room-detection")
    room.add_argument("map")
    room.add_argument("room_id", type=int)
    room.add_argument("setting", choices=("on", "off"))
    access = maps.add_parser("room-access")
    access.add_argument("map")
    access.add_argument("room_id", type=int)
    access.add_argument("policy", choices=("off", "allow_list", "deny_list"))
    access.add_argument("--identity", action="append", default=[], metavar="ID")

    auto = groups.add_parser("auto").add_subparsers(dest="action", required=True)
    start = auto.add_parser("start")
    start.add_argument("name")
    start.add_argument("--minutes", type=float, required=True)
    start.add_argument("--bounds", type=float, nargs=4, required=True, metavar=("XMIN", "YMIN", "XMAX", "YMAX"))
    start.add_argument("--keepout", type=float, nargs=4, action="append", default=[],
                       metavar=("XMIN", "YMIN", "XMAX", "YMAX"))
    start.add_argument("--arm-scan", action="store_true", help="Scan with the wrist camera at stationary Auto Map stops")
    auto.add_parser("pause").add_argument("minutes", type=float)
    for action in ("resume", "stop", "retry-save", "discard", "status", "watch"):
        auto.add_parser(action)

    route = groups.add_parser("route").add_subparsers(dest="action", required=True)
    start = route.add_parser("start")
    start.add_argument("map")
    start.add_argument("ids", nargs="+", help="Ordered IDs from map locations")
    start.add_argument("--keep-map", action="store_true", help="Omit saved LiDAR map updates for this patrol")
    route.add_parser("drawn").add_argument("map")
    drawn = route.add_parser("start-drawn")
    drawn.add_argument("map")
    drawn.add_argument("--laps", type=int, default=1)
    drawn.add_argument("--loop", action="store_true", help="Repeat the drawn patrol until cancelled")
    drawn.add_argument("--start-at", help="Arm a patrol for the next HH:MM time")
    drawn.add_argument("--zone", default="UTC", help="IANA time zone for --start-at, defaults to UTC")
    drawn.add_argument("--daily", action="store_true", help="Repeat a finite patrol every day at --start-at")
    drawn.add_argument("--keep-map", action="store_true", help="Omit saved LiDAR map updates for this patrol")
    for action in ("status", "watch", "cancel"):
        route.add_parser(action)

    goal = groups.add_parser("goal").add_subparsers(dest="action", required=True)
    for action in ("send", "initial-pose"):
        pose = goal.add_parser(action)
        pose.add_argument("x", type=float)
        pose.add_argument("y", type=float)
        pose.add_argument("--yaw", type=float, default=0, help="Heading in radians")
    for action in ("status", "watch"):
        goal.add_parser(action).add_argument("id", nargs="?", help="NavigateToPose UUID")
    goal.add_parser("cancel")

    clearance = groups.add_parser("clearance").add_subparsers(dest="action", required=True)
    clearance.add_parser("show")
    limits = clearance.add_parser("set")
    limits.add_argument("--person", type=float, required=True, help="Requested person clearance in meters")
    limits.add_argument("--robot", type=float, required=True, help="Requested nearby robot clearance in meters")
    clearance.add_parser("reset", help="Restore the stock Nav2 clearance profile")

    camera = groups.add_parser("camera").add_subparsers(dest="action", required=True)
    detect = groups.add_parser("detect").add_subparsers(dest="action", required=True)
    for action in ("start", "status", "stop"):
        camera.add_parser(action)
    for action in ("status", "watch", "stop"):
        detect.add_parser(action)
    start = detect.add_parser("start")
    start.add_argument("--source", action="append",
                       choices=("right_head", "left_head", "center_head", "left_gripper", "right_gripper", "head_stereo"),
                       help="Repeat to monitor multiple cameras. Defaults to the right head camera.")
    start.add_argument("--face-id", action="store_true")
    start.add_argument("--weapon-alerts", action="store_true")
    faces = groups.add_parser("faces").add_subparsers(dest="action", required=True)
    faces.add_parser("list")
    enroll = faces.add_parser("enroll")
    enroll.add_argument("name")
    enroll.add_argument("photo", type=Path)
    enroll.add_argument("--consent", action="store_true", required=True,
                        help="Confirm that the person in the enrollment photo agreed to enroll.")
    faces.add_parser("remove").add_argument("identity_id")
    return cli


def dispatch(args):
    def get(path):
        return request(args.url, "/api/" + path)

    def post(path, body=None):
        return request(args.url, "/api/" + path, "POST", {} if body is None else body)

    group, action = args.group, args.action
    if group == "pickup":
        from pickup import alignment, simulate
        if action == "simulate":
            return simulate(args.offset_mm, args.mass_g)
        return alignment(lambda: get("perception"), args.source)
    if group == "robot":
        if action in {"connect", "disconnect"}:
            return post("robot/connection", {"connected": action == "connect"})
        if action in {"runstop", "release"}:
            return post("robot/runstop", {"engaged": action == "runstop"})
        if action == "readiness":
            return get("robot/readiness")
        return post("robot/" + action)
    if group == "mode":
        if action == "status":
            return get("status")
        if action == "stop":
            return post("modes/stop")
        if action == "manual-map":
            return post("modes/mapping/start")
        return post("modes/navigation/start", {"map_name": args.map, "use_keepout": args.keepout, "use_speed": args.speed})
    if group == "map":
        if action == "list":
            return get("maps")
        if action == "save":
            return post("mapping/save", {"name": args.map})
        base = "maps/" + quote(args.map, safe="")
        if action == "setup":
            return post(base + "/setup")
        if action == "checkpoint-add":
            return post(base + "/locations", {"name": args.name, "x": args.x, "y": args.y, "yaw": args.yaw})
        if action in {"room-detection", "room-access"}:
            path = base + "/semantic"
            rooms = get(path)["regions"]
            for room in rooms:
                if room["id"] == args.room_id:
                    if action == "room-detection":
                        room["detection_enabled"] = args.setting == "on"
                    else:
                        room["face_access"] = {"mode": args.policy, "identity_ids": args.identity}
                        if args.policy != "off":
                            room["detection_enabled"] = True
                    return request(args.url, "/api/" + path, "PUT", {"regions": rooms})
            raise ValueError(f"Room {args.room_id} does not exist in {args.map}.")
        result = get(base + ("/semantic" if action == "rooms" else "/locations"))
        if action == "locations":
            for i, item in enumerate(result["locations"]):
                item["id"] = item.get("id") or f"legacy-{i}"
        return result
    if group == "auto":
        if action == "start":
            return post("mapping/auto/start", {"name": args.name, "minutes": args.minutes,
                                              "bounds": args.bounds, "keepouts": args.keepout,
                                              **({"arm_scan": True} if args.arm_scan else {})})
        if action == "pause":
            return post("mapping/auto/pause", {"minutes": args.minutes})
        if action in {"status", "watch"}:
            return get("automation")
        return post("mapping/auto/" + ("stop" if action == "retry-save" else action))
    if group == "route":
        options = {"maintain_map": False} if getattr(args, "keep_map", False) else {}
        if action in {"drawn", "start-drawn"}:
            path = f"maps/{quote(args.map, safe='')}/patrol"
            if action == "drawn":
                return get(path)
            if args.loop:
                options["loop"] = True
            if args.start_at:
                options.update(start_at=args.start_at, zone=args.zone)
            if args.daily:
                options["daily"] = True
            return post("navigation/patrol", {"map_name": args.map, "laps": args.laps, **options})
        if action == "start":
            return post("navigation/route", {"map_name": args.map, "location_ids": args.ids, **options})
        if action == "cancel":
            return post("navigation/cancel")
        return get("automation")
    if group == "goal":
        if action in {"send", "initial-pose"}:
            return post("navigation/" + ("goal" if action == "send" else "initial_pose"),
                        {"x": args.x, "y": args.y, "yaw": args.yaw})
        if action == "cancel":
            return post("navigation/cancel")
        return get("navigation/goals/" + quote(args.id, safe="") if args.id else "automation")
    if group == "camera":
        return get("camera/status") if action == "status" else post("camera/" + action)
    if group == "clearance":
        path = "/api/navigation/clearance"
        if action == "show":
            return request(args.url, path)
        if action == "reset":
            return request(args.url, path, "DELETE")
        return request(args.url, path, "PUT", {"enabled": True, "person_m": args.person, "robot_m": args.robot})
    if group == "faces":
        if urlsplit(args.url).hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("Manage face enrollment from the local dashboard or Stretch terminal.")
        path = "perception/faces"
        if action == "list":
            return get(path)
        if action == "remove":
            return request(args.url, f"/api/{path}/" + quote(args.identity_id, safe=""), "DELETE")
        if args.photo.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("Choose an enrollment photo up to 4 MiB.")
        photo = base64.b64encode(args.photo.read_bytes()).decode("ascii")
        return post(path, {"name": args.name, "photo_base64": photo, "consent": args.consent})
    if action in {"status", "watch"}:
        return get("perception")
    if action == "stop":
        return post("perception/stop")
    sources = args.source or ["right_head"]
    options = {"source": sources[0]} if len(sources) == 1 else {"sources": sources}
    if args.face_id:
        options["face_id"] = True
    if args.weapon_alerts:
        options["weapon_alerts"] = True
    return post("perception/start", options)


def main():
    args = parser().parse_args()
    previous = None
    try:
        while True:
            result = dispatch(args)
            if result != previous:
                print(json.dumps(result, indent=2, ensure_ascii=False), flush=True)
                previous = result
            if args.action != "watch":
                return 1 if result.get("state") in {"failed", "save_failed", "stop_unconfirmed", "error"} else 0
            time.sleep(1)
    except HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')}", file=sys.stderr)
        return 1
    except (URLError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
