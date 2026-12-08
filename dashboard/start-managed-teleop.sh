#!/usr/bin/env bash
# Executed only inside the dashboard's systemd user service.
set -eo pipefail
dashboard_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
fail() { echo "Web Teleoperation: $*" >&2; exit 1; }
owner_file="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/stretch-dashboard-teleop.owner"
read -r owner_pid owner_start < "$owner_file" || fail "Start this service through the dashboard."
owner_alive() {
  local stat
  read -r stat 2>/dev/null < "/proc/$owner_pid/stat" || return 1
  local fields
  read -ra fields <<< "${stat##*) }"
  [[ "${fields[0]}" != Z && "${fields[19]}" == "$owner_start" ]]
}
owner_alive || fail "The dashboard that requested this service has exited."
main_pid=$BASHPID
(
  while owner_alive; do sleep 1; done
  echo "Dashboard supervisor exited. Stopping its Web Teleoperation service." >&2
  kill -TERM "$main_pid"
) &
source /opt/ros/jazzy/setup.bash
source "$STRETCH_ROS_SETUP"
source /etc/hello-robot/hello-robot.conf
export HELLO_FLEET_PATH="${HELLO_FLEET_PATH:-$HOME/stretch_user}"
export HELLO_FLEET_ID RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_zenoh_cpp}"

cd -- "$STRETCH_WEB_TELEOP" || fail "Cannot open the installed Web Teleoperation checkout."
[[ -n "$HELLO_FLEET_ID" && -r .env ]] || fail "Check HELLO_FLEET_ID and the upstream .env file."
[[ -r certificates/rootCA.pem && -r "certificates/$HELLO_FLEET_ID+6.pem" &&
   -r "certificates/$HELLO_FLEET_ID+6-key.pem" ]] || fail "Install the upstream Web Teleoperation certificates."
[[ -x node_modules/.bin/webpack ]] || fail "Install the upstream npm and Playwright dependencies."
"$DASHBOARD_NODE" -e '
  const env = require("dotenv").parse(require("fs").readFileSync(".env"));
  const id = process.env.HELLO_FLEET_ID;
  if (env.certfile !== id + "+6.pem" || env.keyfile !== id + "+6-key.pem")
    throw Error("Check certfile and keyfile in the upstream .env file");
' || fail "Validate the upstream .env and npm dependencies."
export NODE_EXTRA_CA_CERTS="$PWD/certificates/rootCA.pem"

# Compile once per start. The upstream npm script uses webpack watch mode.
"$DASHBOARD_NODE" node_modules/webpack/bin/webpack.js --mode development --env storage=localstorage --no-watch
[[ -f dist/robot/index.html && -f dist/operator/index.html ]] || fail "Webpack did not produce both pages."

ros2 launch stretch4_web_teleop web_interface.launch.py &
ros_pid=$!
"$DASHBOARD_NODE" "$dashboard_dir/teleop-server.cjs" &
server_pid=$!
"$DASHBOARD_NODE" start_robot_browser.js localhost:8443 &
browser_pid=$!

until "$DASHBOARD_NODE" "$dashboard_dir/teleop-ready.cjs"; do
  for pid in "$ros_pid" "$server_pid" "$browser_pid"; do
    kill -0 "$pid" 2>/dev/null || fail "A component exited during startup. See the preceding journal output."
  done
  sleep 1
done
systemd-notify --ready
wait -n "$ros_pid" "$server_pid" "$browser_pid" || true
fail "A Web Teleoperation component exited. systemd will stop the remaining processes."
