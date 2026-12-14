#!/usr/bin/env bash
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
  echo "Usage: bash dashboard/start-dashboard.sh"
  exit 0
fi
[[ $# == 0 ]] || { echo "Run bash dashboard/start-dashboard.sh (uses the managed Web Teleoperation service)." >&2; exit 2; }

fail() { echo "Dashboard: $*" >&2; exit 1; }
[[ "$(uname -s)" == Linux ]] || fail "Run this launcher on Stretch's Ubuntu desktop."
command -v node >/dev/null || fail "Install Node.js 22 before starting the dashboard."
command -v curl >/dev/null || fail "Install curl before starting the dashboard."
[[ -f node_modules/vite/bin/vite.js ]] || fail "Run npm ci in the dashboard folder first."
[[ -f /opt/ros/jazzy/setup.bash ]] || fail "ROS 2 Jazzy was not found in /opt/ros/jazzy."
source /opt/ros/jazzy/setup.bash
if [[ -f "${STRETCH_ROS_SETUP:-$HOME/ament_ws/install/setup.bash}" ]]; then
  source "${STRETCH_ROS_SETUP:-$HOME/ament_ws/install/setup.bash}"
fi
if [[ -z "${HELLO_FLEET_ID:-}" && -r /etc/hello-robot/hello-robot.conf ]]; then
  source /etc/hello-robot/hello-robot.conf
fi
export HELLO_FLEET_ID HELLO_FLEET_PATH="${HELLO_FLEET_PATH:-$HOME/stretch_user}"
ros2 pkg prefix stretch_nav2 >/dev/null || fail "Source the installed Stretch ROS workspace or set STRETCH_ROS_SETUP."
ros2 pkg prefix rosbridge_server >/dev/null || fail "Install ros-jazzy-rosbridge-server."

robot_python="${DASHBOARD_ROBOT_PYTHON:-.venv-robot/bin/python}"
[[ -x "$robot_python" ]] || fail "Set up .venv-robot using dashboard/ROBOT-QUICKSTART.md."
"$robot_python" -c 'import rclpy; import stretch4_nav_webapp.cli' ||
  fail "The dashboard Python must see ROS Jazzy and the pinned Navigation package."

"$robot_python" -c 'from robot_lifecycle import listening; raise SystemExit(listening(5184))' ||
  fail "Port 5184 is occupied. Use ss -ltnp to identify and stop the previous frontend."

backend_pid=
ui_pid=
cleanup() {
  trap - EXIT
  for pid in "$ui_pid" "$backend_pid"; do
    [[ -z "$pid" ]] || kill -TERM "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

export VITE_LOCAL_STRETCH=1
"$robot_python" monitoring_robot.py --host 127.0.0.1 --port 8080 &
backend_pid=$!
for ((attempt = 0; attempt < 30; attempt++)); do
  kill -0 "$backend_pid" 2>/dev/null || fail "The robot API exited. Check its terminal output above."
  if curl --silent --fail --max-time 1 http://127.0.0.1:8080/api/monitoring >/dev/null; then
    break
  fi
  sleep 1
done
(( attempt < 30 )) || fail "The robot API did not expose Monitoring on port 8080."

node node_modules/vite/bin/vite.js &
ui_pid=$!
echo "Open http://127.0.0.1:5184/ in Stretch's browser. Press Ctrl+C here to stop."
wait -n "$backend_pid" "$ui_pid"
