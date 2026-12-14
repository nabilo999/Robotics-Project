#!/usr/bin/env bash
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ $(git branch --show-current) == dashboard2 ]] || { echo 'Switch to dashboard2 first.' >&2; exit 2; }
if command -v systemctl >/dev/null && systemctl --user is-active --quiet stretch-project-dashboard2.service; then
  echo 'Finish the current task and stop the dashboard service before updating.' >&2
  exit 1
fi
STRETCH_SKIP_MERGE_CHAT=1 git pull --ff-only origin dashboard2
exec bash setup-robot.sh "$@"
