#!/usr/bin/env bash
# Keep the same default for setup, post-merge and the dashboard process.
set -eo pipefail
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --setup ) ]]; then
  echo 'Usage: bash dashboard/ensure-chat.sh [--setup]' >&2
  exit 2
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
model=${STRETCH_CHAT_MODEL-$(cat chat-model.txt)}
if [[ "$model" == off || -z "$model" ]]; then exit 0; fi
[[ "$model" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*:[A-Za-z0-9._-]+$ && "$model" != *cloud* ]] ||
  { echo 'Use a tagged local Ollama model.' >&2; exit 2; }
export OLLAMA_HOST=http://127.0.0.1:11434
# A systemd launcher and Git hooks may not inherit the interactive PATH.
install_dir="$HOME/.local/share/dashboard2/ollama"
export PATH="$PATH:$HOME/.local/bin:$install_dir/bin"

# Only an explicit setup invocation installs binaries or touches services.
install_ollama() (
  local arch digest work
  case "$(uname -m)" in
    x86_64|amd64)
      arch=amd64
      digest=6145ff43ff5238ad5ff4ddec271f45ab87e6f068dd6be8c288b95417e78c4bc2 ;;
    aarch64|arm64)
      arch=arm64
      digest=4bb660af9bfc4314f88ee6645860b95c261be56a1c8eaf1614cc97330dbaad1a ;;
    *) echo 'Ollama setup supports Linux amd64 and arm64.' >&2; exit 1 ;;
  esac
  if ! command -v zstd >/dev/null; then
    sudo apt-get update
    sudo apt-get install -y zstd
  fi
  mkdir -p -- "$HOME/.local/share/dashboard2" "$HOME/.local/bin"
  work=$(mktemp -d "$HOME/.local/share/dashboard2/.download.XXXXXXXX")
  trap 'rm -rf -- "$work"' EXIT
  echo "Installing Ollama v0.40.22 ($arch) for this user"
  curl --fail --location --proto '=https' --retry 3 --output "$work/ollama.tar.zst" \
    "https://github.com/ollama/ollama/releases/download/v0.40.22/ollama-linux-$arch.tar.zst"
  printf '%s  %s\n' "$digest" "$work/ollama.tar.zst" | sha256sum --check
  mkdir "$work/unpacked"
  tar --zstd -xf "$work/ollama.tar.zst" -C "$work/unpacked"
  test -x "$work/unpacked/bin/ollama"
  mv -T -- "$work/unpacked" "$install_dir"
  if [[ ! -e "$HOME/.local/bin/ollama" && ! -L "$HOME/.local/bin/ollama" ]]; then
    ln -s -- "$install_dir/bin/ollama" "$HOME/.local/bin/ollama"
  fi
)

start_ollama() {
  local unit=stretch-dashboard2-ollama.service
  local units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  local binary
  # Preserve existing service configuration and model storage.
  if systemctl --user cat ollama.service >/dev/null 2>&1; then
    systemctl --user start ollama.service
  elif systemctl cat ollama.service >/dev/null 2>&1; then
    sudo systemctl start ollama.service
  else
    mkdir -p -- "$units"
    if [[ ! -e "$units/$unit" && ! -L "$units/$unit" ]]; then
      binary=$(realpath -- "$(command -v ollama)")
      [[ "$binary" =~ ^/[[:alnum:]_./+-]+$ ]] || { echo 'Unsupported Ollama executable path.' >&2; return 1; }
      cat > "$units/$unit" <<UNIT
[Unit]
Description=Stretch Dashboard 2 local Ollama

[Service]
ExecStart="$binary" serve
Environment=OLLAMA_HOST=127.0.0.1:11434
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
    fi
    systemctl --user daemon-reload
    systemctl --user enable --now "$unit"
  fi
}

if [[ ${1:-} == --setup ]]; then
  if ! command -v ollama >/dev/null; then install_ollama; fi
  if ! timeout 4 ollama list >/dev/null 2>&1; then start_ollama; fi
elif ! command -v ollama >/dev/null; then
  echo 'Run bash dashboard/ensure-chat.sh --setup on Stretch to install Ollama.' >&2
  exit 1
fi
# Check the daemon before asking for a download. Never start a second server.
for attempt in {1..10}; do
  if timeout 4 ollama list >/dev/null 2>&1; then
    if timeout 20 ollama show "$model" >/dev/null 2>&1; then
      echo "Ollama already has $model"
      exit 0
    fi
    echo "Downloading $model for Dashboard 2"
    exec timeout 45m ollama pull "$model"
  fi
  sleep 1
done
echo 'Ollama is unavailable on localhost. Retry bash dashboard/ensure-chat.sh --setup.' >&2
exit 1
