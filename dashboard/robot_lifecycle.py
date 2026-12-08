"""Ownership and conflict checks for dashboard-managed processes."""

import os
import socket
import subprocess
from pathlib import Path

TELEOP_UNIT = "stretch-monitor-teleop.service"
TELEOP_LOG = f"journalctl --user -u {TELEOP_UNIT} -n 80"
MOTION_NODES = {"stretch_driver", "bt_navigator", "controller_server", "planner_server",
                "behavior_server", "velocity_smoother", "nav2_container"}
MOTION_EXECUTABLES = MOTION_NODES | {"stretch_gamepad_teleop", "web_interface.launch.py",
                                    "navigation_mppi.launch.py", "navigation_mppi_nav2_filters.launch.py",
                                    "ros2_traj_controller", "gamepad_teleop.launch.py"}


def motion_processes(proc_root=Path("/proc")):
    matches = []
    for proc in proc_root.iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            args = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        names = {Path(arg).name for arg in args} & MOTION_EXECUTABLES
        if names:
            matches.append(f"{', '.join(sorted(names))} (PID {proc.name})")
    return sorted(matches)


def listening(port, hosts=("127.0.0.1", "::1")):
    # Wildcard listeners also answer on loopback.
    for host in hosts:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return True
        except OSError:
            continue
    return False


def require_free_ports(*ports):
    busy = [str(port) for port in ports if listening(port)]
    if busy:
        raise RuntimeError(
            f"Port(s) {', '.join(busy)} already in use. Inspect listeners with ss -ltnp "
            "and stop the owning launcher before retrying."
        )


class TeleopService:
    def __init__(self):
        self.owned = False

    @property
    def owner_file(self):
        return Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "stretch-dashboard-teleop.owner"

    def _systemctl(self, *args, timeout=5):
        try:
            result = subprocess.run(["systemctl", "--user", *args, TELEOP_UNIT],
                                    timeout=timeout, capture_output=True, text=True)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"Cannot manage {TELEOP_UNIT}: {error}. See {TELEOP_LOG}.") from error
        if result.returncode:
            raise RuntimeError(f"{TELEOP_UNIT}: {result.stderr.strip()}. See {TELEOP_LOG}.")
        return result.stdout

    def properties(self, *names):
        args = [option for name in names for option in ("-p", name)]
        data = self._systemctl("show", *args)
        return dict(line.split("=", 1) for line in data.splitlines() if "=" in line)

    def validate(self):
        required = {"LoadState": "loaded", "KillMode": "control-group",
                    "Restart": "no", "Type": "notify"}
        if self.properties(*required) != required:
            raise RuntimeError("Install the managed Web Teleoperation service with "
                               "bash dashboard/setup-teleop-service.sh.")

    def state(self):
        return self.properties("ActiveState").get("ActiveState")

    def assert_inactive(self):
        if self.state() not in ("inactive", "failed"):
            raise RuntimeError(
                f"{TELEOP_UNIT} is running outside this dashboard or in an unknown state. "
                "Close the previous dashboard or stop that unit from its owning session."
            )

    def start(self):
        self.validate()
        self.assert_inactive()
        require_free_ports(9090, 8443)
        start_time = Path("/proc/self/stat").read_text().rsplit(") ", 1)[1].split()[19]
        owner = self.owner_file
        pending = owner.with_name(f"{owner.name}.{os.getpid()}")
        pending.write_text(f"{os.getpid()} {start_time}\n")
        pending.replace(owner)
        self.owned = True
        self._systemctl("start", timeout=130)
        if self.state() != "active":
            raise RuntimeError(f"Web Teleoperation did not become active. See {TELEOP_LOG}.")

    def stop(self):
        if not self.owned:
            return
        self._systemctl("stop", timeout=40)
        if self.state() not in ("inactive", "failed"):
            raise RuntimeError(f"Web Teleoperation is still running. See {TELEOP_LOG}.")
        self.owned = False
        self.owner_file.unlink(missing_ok=True)
