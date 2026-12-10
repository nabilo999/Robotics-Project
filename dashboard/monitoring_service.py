"""Serialize drive-mode ownership and keep the Runstop latched during handoff."""

from threading import Event, Lock, Thread
from time import monotonic, sleep

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Literal


from patrol2 import Observation, Patrol2


class ModeRequest(BaseModel):
    mode: Literal["teleoperate", "patrol"]
    map_name: str | None = None


class Monitoring:
    def __init__(self, robot, initial_mode=None):
        self.robot = robot
        self.lock = Lock()
        self.runstop_lock = Lock()
        self.mode = initial_mode
        self.target = None
        self.phase = "ready" if initial_mode else "idle"
        self.stopped = False
        self.stop_generation = 0
        self.detail = ""
        self.map_name = None
        self.handoff = None
        self.closing = False
        self.patrol_stop = Event()
        self.patrol_thread = None
        self.destination = None
        self.patrol2 = None

    def snapshot(self):
        with self.lock:
            return dict(version=1, mode=self.mode, target=self.target,
                        phase=self.phase, detail=self.detail, stopped=self.stopped,
                        lease=self.robot.driver_lease() if self.mode == "teleoperate" else None,
                        localized=self.robot.patrol_localized() if self.mode == "patrol" else None,
                        destination=self.destination,
                        patrol2=self.patrol2.snapshot() if self.patrol2 else None,
                        route_active=bool(self.patrol_thread and self.patrol_thread.is_alive()))

    def _latched(self):
        with self.runstop_lock:
            with self.lock:
                self.stopped = False
            self.robot.runstop(True)
            with self.lock:
                self.stopped = True

    def _still(self, generation, timeout=12):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            self._check_generation(generation)
            if self.robot.stationary():
                return
            sleep(0.1)
        raise RuntimeError("Stretch did not confirm a stationary base with fresh odometry.")

    def _check_generation(self, generation):
        with self.lock:
            if generation != self.stop_generation:
                raise RuntimeError("Handoff interrupted by Emergency Stop.")

    def switch(self, request: ModeRequest):
        self.robot.validate_target(request.mode, request.map_name)
        with self.lock:
            if self.closing or self.phase in ("switching", "enabling"):
                raise HTTPException(409, "A mode change is already in progress.")
            self.phase = "switching"
            self.target = request.mode
            self.detail = "Applying Runstop and checking the base is still…"
            self.patrol_stop.set()
            generation = self.stop_generation
            self.handoff = Thread(target=self._switch, args=(request, generation), daemon=True)
            self.handoff.start()
        return self.snapshot()

    def stop_navigation(self):
        with self.lock:
            if self.mode != "patrol" or self.phase in ("switching", "enabling") or self.closing:
                raise HTTPException(409, "Wait for the patrol mode change to finish.")
            self.phase = "switching"
            self.detail = "Stopping navigation…"
            self.patrol_stop.set()
            generation = self.stop_generation
        self._switch(None, generation)
        status = self.snapshot()
        if status["phase"] != "idle":
            raise HTTPException(409, status["detail"])
        return {"ok": True, "stopped": True}

    def _switch(self, request, generation):
        starting = False
        try:
            self._latched()
            if self.patrol_thread:
                self.patrol_thread.join()
            self._check_generation(generation)
            source = self.robot.source()
            if source:
                self.robot.cancel_motion(source)
                self._still(generation)
                self.robot.stop_source(source)
                with self.lock:
                    self.mode = None
            self.robot.prepare_handoff()
            self.robot.wait_for_driver_exit()
            self._check_generation(generation)
            with self.lock:
                self.detail = "Starting the selected service with motion stopped…"
            if request is None:
                with self.lock:
                    self.phase = "idle"
                    self.map_name = None
                    self.detail = ""
                return
            starting = True
            self.robot.start_source(request.mode, request.map_name)
            # Reconfirm the physical interlock after bringing up the new driver.
            self._latched()
            self.robot.wait_for_start(request.mode, lambda: self._check_generation(generation))
            with self.lock:
                if generation != self.stop_generation:
                    raise RuntimeError("Handoff interrupted by Emergency Stop.")
                self.mode = request.mode
                self.map_name = request.map_name
                self.target = None
                self.phase = "waiting"
                self.detail = ("Confirm the map position, then enable controls."
                               if self.mode == "patrol" else "Connect the operator, then enable controls.")
        except Exception as error:
            detail = str(error)
            if starting:
                try:
                    self._latched()
                except Exception as stop_error:
                    detail += f" Runstop unconfirmed. Use Stretch’s physical Runstop. {stop_error}"
                try:
                    self.robot.cleanup_failed_start(request.mode)
                except Exception as cleanup_error:
                    detail += f" Cleanup also failed: {cleanup_error}"
            with self.lock:
                self.target = None
                self.phase = "fault"
                self.detail = detail

    def shutdown(self):
        with self.lock:
            self.closing = True
            self.stop_generation += 1
            self.patrol_stop.set()
            handoff, patrol = self.handoff, self.patrol_thread
        # Latch before waiting for any pending process start or goal.
        try:
            if self.snapshot()["phase"] != "idle":
                self._latched()
        finally:
            for worker in (handoff, patrol):
                if worker:
                    worker.join()

    def stop(self):
        with self.lock:
            self.stop_generation += 1
            self.patrol_stop.set()
            if self.phase not in ("switching", "enabling"):
                self.phase = "waiting" if self.mode else "idle"
            self.detail = "Emergency Stop requested…"
        try:
            self._latched()
        except Exception as error:
            with self.lock:
                self.detail = "Stop unconfirmed. Use Stretch’s physical Runstop."
            raise HTTPException(503, self.detail) from error
        with self.lock:
            self.detail = "Runstop engaged."
        # The physical stop is already latched. Goal cancellation must not delay it.
        Thread(target=self.robot.cancel_after_stop, daemon=True).start()
        return self.snapshot()

    def enable(self):
        with self.lock:
            if self.closing or self.phase != "waiting" or not self.mode or not self.stopped:
                raise HTTPException(409, "The robot has no stopped mode ready to enable.")
            mode, map_name = self.mode, self.map_name
            self.phase = "enabling"
            generation = self.stop_generation
        try:
            self.robot.check_ready(mode, map_name)
            with self.runstop_lock:
                self._check_generation(generation)
                self.robot.runstop(False)
                with self.lock:
                    if generation != self.stop_generation:
                        raise RuntimeError("Emergency Stop interrupted enabling controls.")
                    self.stopped = False
                    self.phase = "ready"
                    self.detail = ""
        except Exception as error:
            try:
                self._latched()
            except Exception:
                with self.lock:
                    self.phase = "fault"
                    self.detail = "Stop unconfirmed. Use Stretch’s physical Runstop."
                raise HTTPException(503, self.detail) from error
            with self.lock:
                self.phase = "waiting"
                self.detail = str(error)
            raise HTTPException(409, str(error)) from error
        return self.snapshot()


    def start_patrol(self):
        return self._start_route(None)

    def start_patrol2(self):
        return self._start_route(Patrol2())

    def observation(self, event: Observation):
        with self.lock:
            mission = self.patrol2
            if (not mission or event.run_id != mission.id or self.patrol_stop.is_set()
                    or not self.patrol_thread or not self.patrol_thread.is_alive()):
                raise HTTPException(409, "No matching active Patrol 2.0 run.")
            if mission.zones is None:
                raise HTTPException(409, "Patrol zones are still loading. Retry the observation.")
            return {"alert": mission.observe(event)}

    def _start_route(self, mission):
        with self.lock:
            if self.closing or self.mode != "patrol" or self.phase != "ready" or self.stopped:
                raise HTTPException(409, "Enable controls in Patrol before starting the route.")
            if self.patrol_thread and self.patrol_thread.is_alive():
                raise HTTPException(409, "A patrol route is already running.")
            try:
                route = self.robot.patrol_route(self.map_name)
            except (ValueError, OSError) as error:
                raise HTTPException(400, str(error)) from error
            self.patrol2 = mission
            self.patrol_stop.clear()
            self.patrol_thread = Thread(target=self._patrol, args=(route,), daemon=True)
            self.patrol_thread.start()
        return self.snapshot()

    def _destination(self, name):
        with self.lock:
            self.destination = name

    def _patrol(self, route):
        from itertools import cycle

        try:
            if self.patrol2:
                self.patrol2.run(self.robot, self.map_name, route, self.patrol_stop, self._destination)
                return
            self.robot.check_patrol_entry()
            for location in cycle(route):
                with self.lock:
                    if self.patrol_stop.is_set():
                        return
                    self.destination = location["name"]
                self.robot.patrol_leg(location, self.patrol_stop)
        except Exception as error:
            with self.lock:
                interrupted = self.patrol_stop.is_set()
            if not interrupted:
                try:
                    self.stop()
                    detail = f"Patrol stopped: {error}"
                except HTTPException as stop_error:
                    detail = f"Patrol failed: {error}. {stop_error.detail}"
                with self.lock:
                    self.detail = detail
        finally:
            with self.lock:
                self.destination = None


def register_monitoring(app, controller):
    router = APIRouter(prefix="/api/monitoring")
    router.get("")(controller.snapshot)
    router.post("/mode", status_code=202)(controller.switch)
    router.post("/stop")(controller.stop)
    router.post("/enable")(controller.enable)
    router.post("/patrol", status_code=202)(controller.start_patrol)
    router.post("/patrol2", status_code=202)(controller.start_patrol2)
    router.post("/patrol2/observations")(controller.observation)
    # Precede the upstream navigation app's catch-all UI route.
    app.router.routes[:0] = router.routes


class DemoRobot:
    """The demo peer discards motion. Simulate the handoff, never send robot commands."""
    mode = "teleoperate"

    def validate_target(self, mode, map_name):
        pass

    def runstop(self, engaged):
        pass

    def source(self):
        return self.mode

    def stationary(self):
        return True

    def cancel_motion(self, source):
        pass

    def cancel_after_stop(self):
        pass

    def stop_source(self, source):
        self.mode = None

    def prepare_handoff(self):
        pass

    def wait_for_driver_exit(self):
        pass

    def wait_for_start(self, mode, check_interrupted):
        pass

    def cleanup_failed_start(self, mode):
        self.mode = None

    def driver_lease(self):
        return None

    def patrol_localized(self):
        return None

    def patrol_route(self, map_name):
        raise ValueError("Patrol routes require a robot and a saved map.")

    def start_source(self, mode, map_name):
        sleep(0.65)
        self.mode = mode

    def check_ready(self, mode, map_name):
        pass
