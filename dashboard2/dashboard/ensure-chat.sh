#!/usr/bin/env bash
# Keep the same default for setup, post-merge and the dashboard process.
set -eo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
model=${STRETCH_CHAT_MODEL-$(cat chat-model.txt)}
if [[ "$model" == off || -z "$model" ]]; then exit 0; fi
[[ "$model" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*:[A-Za-z0-9._-]+$ && "$model" != *cloud* ]] ||
  { echo 'Use a tagged local Ollama model.' >&2; exit 2; }
export OLLAMA_HOST=http://127.0.0.1:11434
if ! command -v ollama >/dev/null; then
  echo 'Install Ollama on Stretch first. See dashboard2/README.md.' >&2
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
echo 'Ollama is unavailable on localhost. Start it and retry bash dashboard/ensure-chat.sh.' >&2
exit 1
