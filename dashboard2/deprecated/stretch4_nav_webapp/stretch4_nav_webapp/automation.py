"""Robot-owned, serial execution of single goals, ordered routes and exploration."""

from copy import deepcopy
from datetime import datetime, time as wall_time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import logging
import math
import threading
import time
from uuid import uuid4

log = logging.getLogger(__name__)


class ActionRejected(RuntimeError):
    """Nav2 explicitly declined the submitted action."""


class MotionUnconfirmed(RuntimeError):
    """A motion request may still be active. Require confirmation before reuse."""


def action_result(response):
    status = response.status
    result = response.result
    state = {4: "reached", 5: "cancelled", 6: "aborted"}.get(status, "unavailable")
    code = getattr(result, "error_code", None)
    message = getattr(result, "error_msg", None)
    if not message and state == "aborted" and code == 102:
        message = "Nav2 aborted: the controller could not transform the path (TF error)."
    if not message:
        message = {
            "reached": "Goal reached.",
            "cancelled": "Nav2 confirmed cancellation.",
            "aborted": "Nav2 aborted the goal. See the planner and controller logs for details.",
            "unavailable": "Nav2 returned an unknown result status.",
        }[state]
    return {"state": state, "status": status, "error_code": code, "error_msg": message}


def next_patrol_start(at, zone, now):
    try:
        hour, minute = map(int, at.split(":"))
        local_time = wall_time(hour, minute)
        local_zone = timezone.utc if zone == 'UTC' else ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise RuntimeError("Enter a valid 24-hour start time and IANA time zone.") from exc
    day = now.astimezone(local_zone).date()
    for offset in range(3):
        candidate = datetime.combine(day + timedelta(days=offset), local_time, local_zone)
        utc = candidate.astimezone(timezone.utc)
        if utc.astimezone(local_zone).replace(tzinfo=None) == candidate.replace(tzinfo=None) and utc > now:
            return utc
    raise RuntimeError("Could not resolve the next patrol start.")


class Automation:
    """One lock covers the motion owner, active goal and worker transitions."""

    def __init__(self, robot, save, stop_stack, clock=time.monotonic, wall_clock=lambda: datetime.now(timezone.utc)):
        self.robot = robot
        self.save = save
        self.stop_stack = stop_stack
        self.clock = clock
        self.wall_clock = wall_clock
        self.lock = threading.RLock()
        self.job = {"kind": None, "state": "idle"}
        self.goal = None
        self.history = {}
        self.worker = None
        self.closed = threading.Event()
        self.interrupt_auto = threading.Event()
        self.patrol_map = None
        self.patrol_recording = False
        self.presentation_camera = None
        self.owns_camera = False

    def run_worker(self):
        if self.worker is None:
            self.worker = threading.Thread(target=self._run, name="stretch-automation", daemon=True)
            self.worker.start()

    def _run(self):
        while not self.closed.wait(0.2):
            try:
                self.tick()
            except Exception:
                log.exception("Automation worker failed")
                with self.lock:
                    self._finish("failed", "Automation worker failed. See the robot API log.")

    def status(self):
        with self.lock:
            data = deepcopy(self.job)
            if data.get("maintain_map") and self.patrol_map is not None:
                data["map_update"] = dict(self.patrol_map.status)
            if data["kind"] == "auto":
                scan = getattr(self.robot, "arm_scan", None)
                if scan is not None:
                    data["arm_scan"] = scan.status()
                now = self.clock()
                data["remaining_seconds"] = max(0, math.ceil(
                    self.job.get("deadline", now) - now if data["state"] == "exploring"
                    else data["remaining_seconds"]
                ))
                data["pause_remaining_seconds"] = max(0, math.ceil(data.get("pause_until", now) - now))
                for field in ("deadline", "pause_until", "startup_until"):
                    data.pop(field, None)
            return data

    @property
    def busy(self):
        return self.job["state"] in {
            "starting", "driving", "exploring", "paused", "saving", "save_failed", "stop_unconfirmed", "waiting_patrol"
        }

    def require_idle(self):
        if self.busy:
            raise RuntimeError("Finish or cancel the active robot task first.")

    def goal_status(self, goal_id):
        with self.lock:
            goal = self.job.get("goal") or {}
            return deepcopy(goal if goal.get("id") == goal_id else self.history.get(goal_id))

    def start_navigation(self, kind, map_name, stops, maintain_map=True, loop=False, start_at=None,
                         zone='UTC', daily=False, *, presentation=None, routine=None):
        with self.lock:
            self.require_idle()
            if daily and (not start_at or loop):
                raise RuntimeError("Daily patrol needs a start time and a finite lap count.")
            scheduled = next_patrol_start(start_at, zone, self.wall_clock()) if start_at else None
            self.robot.acknowledge_runstop()
            issue = self.robot.issue("navigation")
            if issue:
                raise RuntimeError(issue)
            self.job = {"kind": kind, "state": "driving", "map_name": map_name,
                        "stops": deepcopy(stops), "index": 0, "results": [], "goal": None}
            if routine:
                self.job["routine"] = routine
            if loop or scheduled:
                self.job["repeat"] = {"loop": loop, "daily": daily, "at": start_at, "zone": zone,
                                      "maintain_map": maintain_map, "round": 1}
            if scheduled:
                self.job.update(state="waiting_patrol", next_start=scheduled.isoformat(),
                                reason="Waiting for the scheduled patrol.")
                self.run_worker()
                return self.status()
            try:
                if presentation:
                    self.job.update(presentation=presentation, run_id=uuid4().hex)
                    if presentation != "hallway":
                        camera = self.presentation_camera
                        already_running = camera.enabled.is_set()
                        camera.start(["head_stereo"], False, presentation == "prop", presentation == "prop")
                        self.owns_camera = not already_running
                self._submit(stops[0])
            except ActionRejected as exc:
                self._finish("failed", str(exc))
                if kind == "single":
                    raise
            except MotionUnconfirmed as exc:
                self._end_patrol()
                self.job.update(state="stop_unconfirmed", reason=str(exc))
                raise
            except Exception as exc:
                self._finish("failed", str(exc))
                raise
            if kind == "route" and self.goal is not None and maintain_map and self.patrol_map is not None:
                self.patrol_recording = self.patrol_map.start(map_name)
                self.job["maintain_map"] = self.patrol_recording
            self.run_worker()
            return self.status()

    def start_auto(self, name, duration, launch):
        with self.lock:
            self.require_idle()
            self.interrupt_auto.clear()
            self.robot.acknowledge_runstop()
            launch()
            self.job = {"kind": "auto", "state": "starting", "map_name": name,
                        "remaining_seconds": duration, "results": [], "goal": None,
                        "startup_until": self.clock() + 90.0}
            self.run_worker()
            return self.status()

    def _submit(self, stop):
        self.job["goal"] = {"target": deepcopy(stop), "state": "submitting"}
        try:
            self.goal = self.robot.send(stop)
        except ActionRejected as exc:
            self._record({"state": "rejected", "status": None, "error_msg": str(exc)})
            raise
        except Exception as exc:
            self._record({"state": "unavailable", "status": None, "error_msg": str(exc)})
            raise
        self.goal_started = self.last_progress = self.clock()
        self.progress_pose = self.robot.position()
        self.job["goal"].update(id=self.goal.id, state="accepted")

    def _record(self, result):
        entry = {**self.job["goal"], **result}
        self.job["goal"] = entry
        results = self.job["results"]
        if entry.get("id") and results and results[-1].get("id") == entry["id"]:
            results[-1] = entry
        else:
            self.job["results"] = (results + [entry])[-100:]
        if entry.get("id"):
            self.history[entry["id"]] = entry
            if len(self.history) > 100:
                self.history.pop(next(iter(self.history)))
        log.info("NavigateToPose result %s", entry)
        self.goal = None

    def _cancel(self, reason):
        self.robot.disarm()
        scan = getattr(self.robot, "arm_scan", None) if self.job["kind"] == "auto" else None
        if scan is not None:
            try:
                scan.stop()
            except RuntimeError:
                log.exception("Arm scan stop unconfirmed")
                self.robot.emergency_stop()
                self.job.update(state="stop_unconfirmed", reason="Arm stop unconfirmed. Runstop requested.")
                return False
        if self.goal is None:
            if self.job["state"] != "stop_unconfirmed":
                return True
            try:
                self.robot.confirm_idle()
            except RuntimeError:
                return False
            return True
        try:
            result = self.goal.cancel()
        except Exception:
            log.exception("Nav2 cancellation unconfirmed")
            self.robot.emergency_stop()
            self.job.update(state="stop_unconfirmed", reason="Nav2 did not confirm stop. Runstop requested.")
            return False
        self._record({**result, "stop_reason": reason})
        return True

    def _end_patrol(self, completed=False):
        if self.owns_camera:
            self.presentation_camera.stop()
            self.owns_camera = False
        if self.patrol_recording:
            self.patrol_map.finish(completed)
            self.patrol_recording = False

    def _finish(self, state, reason):
        stopped = self._cancel(reason)
        self._end_patrol(stopped and state == "completed")
        if stopped:
            self.job.update(state=state, reason=reason)

    def cancel(self):
        with self.lock:
            if self.job["kind"] == "auto" and self.busy:
                return self.stop_save()
            if self.busy:
                self._finish("cancelled", "Cancelled by the operator.")
            return self.status()

    def _freeze(self):
        if self.job["state"] == "exploring":
            self.job["remaining_seconds"] = max(0, self.job["deadline"] - self.clock())

    def pause(self, seconds):
        if self.job["kind"] == "auto" and self.busy:
            self.interrupt_auto.set()
            self.robot.disarm()
        with self.lock:
            if self.job["kind"] != "auto" or self.job["state"] not in {"starting", "exploring", "paused"}:
                raise RuntimeError("There is no active Auto Map session to pause.")
            self._freeze()
            if self._cancel("Auto Map paused."):
                self.job.update(state="paused", pause_until=self.clock() + seconds,
                                reason="Paused by the operator.")
            return self.status()

    def resume(self):
        with self.lock:
            if self.job["kind"] != "auto" or self.job["state"] != "paused":
                raise RuntimeError("There is no paused Auto Map session.")
            if self.clock() < self.job["pause_until"]:
                raise RuntimeError("The pause timer is still running.")
            self.robot.acknowledge_runstop()
            issue = self.robot.issue("auto")
            if issue:
                raise RuntimeError(issue)
            self.job.update(state="exploring", reason=None,
                            deadline=self.clock() + self.job["remaining_seconds"])
            self.interrupt_auto.clear()
            return self.status()

    def stop_save(self, reason="Stop & Save requested."):
        if self.job["kind"] == "auto" and self.busy:
            self.interrupt_auto.set()
            self.robot.disarm()
        with self.lock:
            if self.job["kind"] != "auto" or not self.busy:
                raise RuntimeError("There is no Auto Map session to save.")
            self._freeze()
            if not self._cancel(reason):
                return self.status()
            if self.job["state"] != "save_failed":
                self.job["reason"] = reason
            self.job["state"] = "saving"
            try:
                self.job["saved_map"] = self.save(self.job["map_name"])
            except Exception as exc:
                self.job.update(state="save_failed", save_error=str(exc))
                log.exception("Auto Map save failed")
            else:
                self.job.pop("save_error", None)
                self.job["state"] = "saved"
                scan = getattr(self.robot, "arm_scan", None)
                if scan is not None:
                    self.job["arm_scan"] = scan.status()
                self.stop_stack()
            return self.status()

    def release_mode(self):
        with self.lock:
            if self.job["kind"] == "auto" and self.busy:
                raise RuntimeError("Use Auto Map Stop & Save before switching modes.")
            if self.busy:
                self._finish("cancelled", "Navigation mode ended.")
                self.require_idle()

    def navigation_stopped(self):
        with self.lock:
            if not self.busy or self.job["kind"] not in {"single", "route"}:
                return
            self._end_patrol()
            self.goal = None
            self.job.update(state="cancelled", goal=None, reason="Navigation was shut down with Runstop engaged.")

    def discard(self):
        with self.lock:
            if self.job["kind"] != "auto" or self.job["state"] not in {"save_failed", "paused", "stop_unconfirmed"}:
                raise RuntimeError("Pause Auto Map or retry saving before discarding the session.")
            if self._cancel("Auto Map discarded."):
                self.stop_stack()
                self.job.update(state="cancelled", reason="Auto Map discarded.")
            return self.status()

    def _start_waiting_patrol(self):
        due = datetime.fromisoformat(self.job["next_start"])
        now = self.wall_clock()
        issue = self.robot.issue("navigation")
        if issue:
            self._finish("failed", issue)
            return
        if now < due:
            return
        if now - due > timedelta(minutes=1):
            self._finish("failed", "Scheduled patrol was missed. Arm it again to resume.")
            return
        if self.patrol_map is not None and self.patrol_map.thread is not None and self.patrol_map.thread.is_alive():
            return
        repeat = self.job["repeat"]
        self.job.update(state="driving", index=0, results=[], goal=None, reason=None)
        self.job.pop("next_start", None)
        try:
            self._submit(self.job["stops"][0])
        except MotionUnconfirmed as exc:
            self.job.update(state="stop_unconfirmed", reason=str(exc))
            return
        except (ActionRejected, RuntimeError) as exc:
            self._finish("failed", str(exc))
            return
        if repeat["maintain_map"] and self.patrol_map is not None:
            self.patrol_recording = self.patrol_map.start(self.job["map_name"])
            self.job["maintain_map"] = self.patrol_recording

    def tick(self):
        with self.lock:
            state = self.job["state"]
            kind = self.job["kind"]
            if state == "waiting_patrol":
                self._start_waiting_patrol()
                return
            if state not in {"starting", "exploring", "driving"}:
                return
            now = self.clock()
            if self.goal is not None:
                result = self.goal.result()
                if result is not None:
                    target = self.job["goal"]["target"]
                    pose = self.robot.position()
                    if result["state"] == "reached" and (
                        pose is None or math.dist(pose, (target["x"], target["y"])) > 0.30
                    ):
                        result.update(state="aborted", stop_reason="Nav2 reported success outside the position tolerance.")
                    self.robot.disarm()
                    try:
                        self.goal.confirm_stop()
                    except RuntimeError:
                        self.robot.emergency_stop()
                        handle = self.goal
                        self._record({**result, "stop_confirmed": False})
                        self.goal = handle
                        self._end_patrol()
                        self.job.update(state="stop_unconfirmed", reason="Odometry did not confirm stop. Runstop requested.")
                        return
                    result["stop_confirmed"] = True
                    self._record(result)
                    if kind != "auto":
                        if result["state"] != "reached":
                            self._finish("failed", result.get("stop_reason") or result["error_msg"])
                            return
                        self.job["index"] += 1
                        if self.job.get("presentation") in {"face", "prop"} and self.job["index"] == 1:
                            self.job.update(inspection_started=now, reason="Checking the RESTRICTED area.")
                        if self.job["index"] == len(self.job["stops"]):
                            self._finish("completed", "Destination reached." if kind == "single" else "Route completed.")
                            repeat = self.job.get("repeat")
                            if repeat and self.job["state"] == "completed" and (repeat["loop"] or repeat["daily"]):
                                when = (next_patrol_start(repeat["at"], repeat["zone"], self.wall_clock())
                                        if repeat["daily"] else self.wall_clock() + timedelta(seconds=3))
                                self.job.update(state="waiting_patrol", next_start=when.isoformat(),
                                                reason="Waiting for the next patrol.")
                                repeat["round"] += 1
                            return
            issue = self.robot.issue("auto" if kind == "auto" else "navigation")
            if state == "starting":
                if issue and now < self.job["startup_until"]:
                    self.job["reason"] = issue
                elif issue:
                    self.stop_save("Auto Map could not start. " + issue)
                else:
                    self.job.update(state="exploring", reason=None, deadline=now + self.job["remaining_seconds"])
                return
            if issue:
                if kind == "auto":
                    self._freeze()
                    if self._cancel(issue):
                        self.job.update(state="paused", reason=issue, pause_until=now)
                else:
                    self._finish("failed", issue)
                return
            if kind == "auto" and now >= self.job["deadline"]:
                self.stop_save("Active mapping time elapsed.")
                return
            if self.goal is not None:
                self._monitor_goal(now)
            elif kind == "auto":
                if not self._scan_arm():
                    self._explore()
            else:
                try:
                    if "inspection_started" in self.job and self._inspection_wait(now):
                        return
                    self._submit(self.job["stops"][self.job["index"]])
                except MotionUnconfirmed as exc:
                    self._end_patrol()
                    self.job.update(state="stop_unconfirmed", reason=str(exc))
                except (ActionRejected, RuntimeError) as exc:
                    self._finish("failed", str(exc))

    def _inspection_wait(self, now):
        elapsed = now - self.job["inspection_started"]
        # The perception service retains observations for 2.5 seconds.
        if elapsed < 2.5:
            return True
        if "alert" not in self.job:
            face = self.job["presentation"] == "face"
            status = self.presentation_camera.status(private=False)
            observations = status["observations"]
            lane = status.get("workers", {}).get("faces" if face else "weapon review", "")
            fault = status.get("error") or (lane if lane.startswith("Error:") else None)
            if any(o.get("zone") == "RESTRICTED" and o.get("enabled") and
                   (o.get("label") == "face presence" if face else o.get("kind") == "prop")
                   for o in observations):
                self.job["alert"] = "Face detected in RESTRICTED." if face else "Floor prop detected in RESTRICTED. Operator review requested."
                self.job["return_after"] = now + 9
            elif fault:
                self.job["inspection_result"] = "Camera check unavailable: " + fault
            elif elapsed < 30:
                return True
            else:
                self.job["inspection_result"] = "No confirmed detection in RESTRICTED."
        if now < self.job.get("return_after", 0):
            return True
        del self.job["inspection_started"]
        self.job["reason"] = "Returning to the front of class."
        return False

    def _scan_arm(self):
        scan = getattr(self.robot, "arm_scan", None)
        if scan is None:
            return False
        self.robot.disarm()
        try:
            return scan.step(self.robot.position())
        except MotionUnconfirmed as exc:
            self._freeze()
            self.robot.emergency_stop()
            self.job.update(state="stop_unconfirmed", reason=str(exc) + " Runstop requested.")
        except (OSError, RuntimeError) as exc:
            self._freeze()
            if self._cancel(str(exc)):
                self.job.update(state="paused", reason=str(exc), pause_until=self.clock())
        return True

    def _monitor_goal(self, now):
        pose = self.robot.position()
        target = self.job["goal"]["target"]
        reason = None
        if pose is None:
            reason = "Localization was lost."
        else:
            if self.progress_pose is None or math.dist(pose, self.progress_pose) >= 0.10:
                self.progress_pose, self.last_progress = pose, now
            if now - self.last_progress >= 18 and math.dist(pose, (target["x"], target["y"])) > 0.30:
                reason = "No positional progress for 18 seconds while translation was still required."
        if now - self.goal_started >= 120:
            reason = "Goal exceeded 120 seconds. The route may be blocked."
        if reason:
            if self.job["kind"] == "auto":
                self._cancel(reason)
            else:
                self._finish("failed", reason)
        elif self.job["kind"] == "auto" and not self.interrupt_auto.is_set():
            self.robot.renew_motion()

    def _explore(self):
        if self.interrupt_auto.is_set():
            return
        try:
            target = self.robot.frontier(self.job["results"], self.job["deadline"], self.interrupt_auto)
            if self.interrupt_auto.is_set():
                return
            if self.clock() >= self.job["deadline"]:
                self.stop_save("Active mapping time elapsed.")
                return
            if target is None:
                self.stop_save("No more reachable frontiers within the exploration area.")
                return
            self._submit(target)
            if self.clock() >= self.job["deadline"]:
                self.stop_save("Active mapping time elapsed.")
            elif not self.interrupt_auto.is_set():
                self.robot.renew_motion()
        except ActionRejected:
            pass
        except MotionUnconfirmed as exc:
            self.job.update(state="stop_unconfirmed", reason=str(exc))
        except RuntimeError as exc:
            self.job.update(state="paused", reason=str(exc), pause_until=self.clock())
