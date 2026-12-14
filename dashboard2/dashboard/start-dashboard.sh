#!/usr/bin/env bash
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

usage() {
  echo "Usage: bash start-dashboard.sh [--presentation] [--teleop-unit NAME.service]"
}

map_args=()
if [[ ${1:-} == --presentation ]]; then
  map_args=(--maps-dir "$PWD/maps")
  export STRETCH_HEAD_STEREO=1 STRETCH_HEAD_CAMERAS=all
  shift
fi
teleop_unit=
case "${1:-}" in
  "") ;;
  -h|--help) usage; exit 0 ;;
  --teleop-unit)
    [[ $# == 2 && $2 != -* && $2 == *.service ]] || { usage >&2; exit 2; }
    teleop_unit=$2
    ;;
  *) usage >&2; exit 2 ;;
esac

fail() { echo "Dashboard 2: $*" >&2; exit 1; }
[[ "$(uname -s)" == Linux ]] || fail "Run this launcher on Stretch's Ubuntu desktop."
if [[ "$(node --version 2>/dev/null)" != v22.* ]]; then
  export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
  if [[ -s "$NVM_DIR/nvm.sh" ]]; then
    source "$NVM_DIR/nvm.sh" --no-use
    nvm use --silent 22 || fail "Run bash setup-robot.sh from the Dashboard 2 folder."
  fi
fi
[[ "$(node --version 2>/dev/null)" == v22.* ]] || fail "Run bash setup-robot.sh to install Node.js 22."
command -v curl >/dev/null || fail "Install curl before starting the dashboard."
[[ -f node_modules/vite/bin/vite.js ]] || fail "Run bash setup-robot.sh from the Dashboard 2 folder."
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
[[ -x "$robot_python" ]] || fail "Run bash setup-robot.sh to create the robot Python environment."
"$robot_python" -c 'import rclpy; import stretch4_nav_webapp.cli' ||
  fail "The dashboard Python must see ROS Jazzy and the pinned Navigation package."

for port in 5185 8081; do
  if curl --silent --output /dev/null --max-time 2 "http://127.0.0.1:$port/"; then
    fail "Port $port already has a web service. Stop the previous dashboard or Navigation launcher first."
  fi
done

backend_pid=
ui_pid=
chat_pid=
cleanup() {
  trap - EXIT
  for pid in "$ui_pid" "$backend_pid" "$chat_pid"; do
    [[ -z "$pid" ]] || kill -TERM "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -r .robot-vision.env ]]; then
  while IFS='=' read -r key value; do
    case "$key" in
      STRETCH_FACE_YUNET|STRETCH_FACE_SFACE|STRETCH_HEAD_STEREO|STRETCH_DETECTOR_WEIGHTS|STRETCH_DETECTOR_EXTRA_WEIGHTS|STRETCH_WEAPON_BUNDLE)
        [[ -v "$key" ]] || export "$key=$value"
        ;;
    esac
  done < .robot-vision.env
fi

export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-2}"
export VITE_LOCAL_STRETCH=1
export STRETCH_CHAT_MODEL="${STRETCH_CHAT_MODEL-$(cat chat-model.txt)}"
if [[ "$STRETCH_CHAT_MODEL" == off ]]; then
  unset STRETCH_CHAT_MODEL
elif [[ -n "$STRETCH_CHAT_MODEL" ]]; then
  bash ensure-chat.sh &
  chat_pid=$!
fi
managed_unit=stretch-monitor-teleop.service
if [[ -z "$teleop_unit" ]] &&
   [[ "$(systemctl --user show -p LoadState --value "$managed_unit" 2>/dev/null)" == loaded ]]; then
  teleop_unit=$managed_unit
fi
if [[ "$teleop_unit" == "$managed_unit" ]] &&
   [[ "$(systemctl --user show -p Type --value "$managed_unit" 2>/dev/null)" == notify ]]; then
  export VITE_MANAGED_TELEOP_ORIGIN=https://localhost:8443
  if "$robot_python" -c 'from stretch4_body.core.robot_params import RobotParams as P; params = P.get_params()[1]; raise SystemExit(not (P.are_params_valid() and all(params[f"hello-motor-omni-{i}"]["gains"]["enable_vel_watchdog"] == 1 for i in range(3))))'; then
    export VITE_LOCAL_WHEEL_WATCHDOGS=1
  fi
fi
if [[ -n "$teleop_unit" ]]; then
  "$robot_python" monitoring_robot.py --host 127.0.0.1 --port 8081 --rosbridge-port 9092 --teleop-unit "$teleop_unit" "${map_args[@]}" &
else
  "$robot_python" -m stretch4_nav_webapp.cli --disconnected --host 127.0.0.1 --port 8081 --rosbridge-port 9092 "${map_args[@]}" &
fi
backend_pid=$!
for ((attempt = 0; attempt < 30; attempt++)); do
  kill -0 "$backend_pid" 2>/dev/null || fail "The robot API exited. Check its terminal output above."
  if curl --silent --fail --max-time 1 http://127.0.0.1:8081/api/health >/dev/null; then
    break
  fi
  sleep 1
done
(( attempt < 30 )) || fail "The robot API did not become ready on port 8081."

node node_modules/vite/bin/vite.js &
ui_pid=$!
echo "Open Dashboard 2 at http://127.0.0.1:5185/ in Stretch's browser. Press Ctrl+C here to stop."
wait -n "$backend_pid" "$ui_pid"
