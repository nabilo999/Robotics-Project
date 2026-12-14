#!/usr/bin/env bash
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if git config --get core.hooksPath >/dev/null; then
  echo 'Custom hooks path detected. Use update-robot.sh instead.' >&2
  exit 1
fi
hook=$(git rev-parse --git-path hooks/post-merge)
mkdir -p -- "$(dirname -- "$hook")"
if [[ -e "$hook" || -L "$hook" ]]; then
  echo "Preserving existing $hook. Use update-robot.sh instead." >&2
  exit 1
fi
set -C
cat > "$hook" <<'HOOK'
#!/usr/bin/env bash
# Dashboard 2 local model sync
[[ ${STRETCH_SKIP_MERGE_CHAT:-} != 1 && $(git branch --show-current) == dashboard2 ]] || exit 0
[[ -f dashboard2/dashboard/ensure-chat.sh ]] || exit 0
bash dashboard2/dashboard/ensure-chat.sh || echo 'Git has updated the code. Retry model setup separately.' >&2
HOOK
chmod u+x "$hook"
echo "Installed $hook"
