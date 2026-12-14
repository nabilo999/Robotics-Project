#!/usr/bin/env bash
# No network, privileged operations, real services or host model files.
set -euo pipefail
script=$(realpath "$(dirname "$0")/../ensure-chat.sh")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export HOME="$work/home" XDG_CONFIG_HOME="$work/config"
tools="$work/tools"
mkdir -p "$tools" "$HOME"
for tool in bash cat chmod dirname ln mkdir mktemp mv realpath rm timeout touch; do
  ln -s "$(command -v "$tool")" "$tools/$tool"
done
cat > "$tools/uname" <<'FAKE'
#!/bin/bash
echo x86_64
FAKE
cat > "$tools/curl" <<'FAKE'
#!/bin/bash
echo "download $*" >> "$HOME/log"
while [[ $1 != --output ]]; do shift; done
touch "$2"
FAKE
cat > "$tools/sha256sum" <<'FAKE'
#!/bin/bash
read -r digest path
[[ "$digest" == 6145ff43ff5238ad5ff4ddec271f45ab87e6f068dd6be8c288b95417e78c4bc2 && -e "$path" && ${HASH_OK:-} == yes ]]
FAKE
cat > "$tools/sudo" <<'FAKE'
#!/bin/bash
echo "sudo $*" >> "$HOME/log"
case "$*" in
  'systemctl start ollama.service') touch "$HOME/up" ;;
  'apt-get update'|'apt-get install -y zstd') ;;
  *) exit 4 ;;
esac
FAKE
cat > "$tools/tar" <<'FAKE'
#!/bin/bash
mkdir -p "$5/bin"
cat > "$5/bin/ollama" <<'CLI'
#!/bin/bash
[[ $OLLAMA_HOST == http://127.0.0.1:11434 ]] || exit 3
case $1 in
  list) test -f "$HOME/up" ;;
  show) test -f "$HOME/$2" ;;
  pull) echo "pull $2" >> "$HOME/log"; touch "$HOME/$2" ;;
  *) exit 1 ;;
esac
CLI
chmod +x "$5/bin/ollama"
FAKE
cat > "$tools/systemctl" <<'FAKE'
#!/bin/bash
case "$*" in
  '--user cat ollama.service') test "${UNIT:-}" = user ;;
  'cat ollama.service') test "${UNIT:-}" = system ;;
  '--user daemon-reload') ;;
  '--user enable --now stretch-dashboard2-ollama.service'|'--user start ollama.service')
    echo "$*" >> "$HOME/log"
    touch "$HOME/up" ;;
  *) exit 4 ;;
esac
FAKE
chmod +x "$tools"/{curl,sha256sum,sudo,systemctl,tar,uname}
setup() { PATH="$tools" bash "$script" --setup; }

STRETCH_CHAT_MODEL=off setup
if STRETCH_CHAT_MODEL=bad setup; then exit 1; fi
if PATH="$tools" bash "$script"; then exit 1; fi
test ! -f "$HOME/log"
if setup; then exit 1; fi
test ! -e "$HOME/.local/share/dashboard2/ollama"
test ! -e "$HOME/up"
export HASH_OK=yes
setup
grep -q 'sudo apt-get install -y zstd' "$HOME/log"
grep -q '^Environment=OLLAMA_HOST=127.0.0.1:11434' "$XDG_CONFIG_HOME/systemd/user/stretch-dashboard2-ollama.service"
test -x "$HOME/.local/bin/ollama"
test -e "$HOME/qwen2.5:1.5b"
before=$(cat "$HOME/log")
setup
test "$before" = "$(cat "$HOME/log")"
rm "$HOME/up"
UNIT=system STRETCH_CHAT_MODEL=custom:3b setup
test -e "$HOME/custom:3b"
grep -q '^sudo systemctl start ollama.service' "$HOME/log"
rm "$HOME/up"
UNIT=user setup
grep -q '^--user start ollama.service' "$HOME/log"
echo 'Offline Ollama setup checks passed'
