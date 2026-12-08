#!/usr/bin/env bash
set -eo pipefail
dashboard_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
unit=stretch-monitor-teleop.service
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
node_path="$(command -v node)"
ros_setup="${STRETCH_ROS_SETUP:-$HOME/ament_ws/install/setup.bash}"
teleop_dir="${STRETCH_WEB_TELEOP:-$HOME/ament_ws/src/stretch4_web_teleop}"

[[ -r "$ros_setup" && -f "$teleop_dir/server.js" && -x "$node_path" ]] || {
  echo "Install the Stretch ROS workspace, official Web Teleoperation, and Node.js first." >&2
  exit 1
}
systemctl --user show-environment >/dev/null
state="$(systemctl --user show -P ActiveState "$unit")"
case "$state" in
  inactive|failed) ;;
  *) echo "Stop the dashboard and $unit before running setup (state: $state)." >&2; exit 1 ;;
esac

# Quote systemd values, including spaces and literal percent signs.
unit_value() {
  local value="${1//\\/\\\\}"
  value="${value//\"/\\\"}"
  printf '"%s"' "${value//%/%%}"
}
mkdir -p -- "$unit_dir"
temp="$(mktemp "$unit_dir/.stretch-monitor-teleop.XXXXXX")"
trap 'rm -f -- "$temp"' EXIT
cat > "$temp" <<UNIT
[Unit]
Description=Stretch Dashboard Web Teleoperation

[Service]
Type=notify
NotifyAccess=all
ExecStart=/bin/bash $(unit_value "$dashboard_dir/start-managed-teleop.sh")
Environment=$(unit_value "STRETCH_WEB_TELEOP=$teleop_dir")
Environment=$(unit_value "STRETCH_ROS_SETUP=$ros_setup")
Environment=$(unit_value "DASHBOARD_NODE=$node_path")
KillMode=control-group
KillSignal=SIGINT
Restart=no
TimeoutStartSec=120
TimeoutStopSec=30
UNIT
if ! cmp -s -- "$temp" "$unit_dir/$unit"; then
  chmod 644 "$temp"
  mv -f -- "$temp" "$unit_dir/$unit"
fi
systemctl --user daemon-reload
echo "Installed $unit. The dashboard starts it when you choose Teleoperate."
