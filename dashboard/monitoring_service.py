"""Serialize drive-mode ownership and keep the Runstop latched during handoff."""

from threading import Lock, Thread
from time import monotonic, sleep

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Literal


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

    def snapshot(self):
        with self.lock:
            return dict(version=1, mode=self.mode, target=self.target,
                        phase=self.phase, detail=self.detail, stopped=self.stopped)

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
            if self.phase in ("switching", "enabling"):
                raise HTTPException(409, "A mode change is already in progress.")
            self.phase = "switching"
            self.target = request.mode
            self.detail = "Applying Runstop and checking the base is still…"
            generation = self.stop_generation
        Thread(target=self._switch, args=(request, generation), daemon=True).start()
        return self.snapshot()

    def _switch(self, request, generation):
        try:
            self._latched()
            source = self.robot.source()
            if source:
                self.robot.cancel_motion(source)
                self._still(generation)
                self.robot.stop_source(source)
                with self.lock:
                    self.mode = None
            self.robot.wait_for_driver_exit()
            self._check_generation(generation)
            with self.lock:
                self.detail = "Starting the selected service with motion stopped…"
            self.robot.start_source(request.mode, request.map_name)
            # Reconfirm the physical interlock after bringing up the new driver.
            self._latched()
            with self.lock:
                self.mode = request.mode
                self.map_name = request.map_name
                self.target = None
                self.phase = "waiting"
                self.detail = ("Confirm the map position, then enable controls."
                               if self.mode == "patrol" else "Connect the operator, then enable controls.")
        except Exception as error:
            with self.lock:
                self.target = None
                self.phase = "fault"
                self.detail = str(error)

    def stop(self):
        with self.lock:
            self.stop_generation += 1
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
            if self.phase != "waiting" or not self.mode or not self.stopped:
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


def register_monitoring(app, controller):
    router = APIRouter(prefix="/api/monitoring")
    router.get("")(controller.snapshot)
    router.post("/mode", status_code=202)(controller.switch)
    router.post("/stop")(controller.stop)
    router.post("/enable")(controller.enable)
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

    def wait_for_driver_exit(self):
        pass

    def start_source(self, mode, map_name):
        sleep(0.65)
        self.mode = mode

    def check_ready(self, mode, map_name):
        pass
