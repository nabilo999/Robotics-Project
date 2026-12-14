#!/usr/bin/env bash
# Run in a disposable container. Only the temporary clone receives a hook.
set -euo pipefail
src=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
export HOME="$work" PATH="$work:$PATH" GIT_CONFIG_NOSYSTEM=1
cat > "$work/ollama" <<'FAKE'
#!/usr/bin/env bash
[[ "$OLLAMA_HOST" == http://127.0.0.1:11434 ]] || exit 3
case $1 in
  list) exit 0 ;;
  show) test -f "$HOME/$2" ;;
  pull) echo "$2" >> "$HOME/pulls"; touch "$HOME/$2" ;;
  *) exit 4 ;;
esac
FAKE
chmod +x "$work/ollama"
cd "$work"
git init -q -b dashboard2 base
git config --global user.email test@example.invalid
git config --global user.name tester
mkdir -p base/dashboard2/dashboard
cp "$src"/{install-chat-hook,update-robot}.sh base/dashboard2/
cp "$src"/dashboard/{ensure-chat.sh,chat-model.txt} base/dashboard2/dashboard/
echo 'bash dashboard/ensure-chat.sh' > base/dashboard2/setup-robot.sh
git -C base add .
git -C base commit -qm first
git clone -q base robot
cd robot
bash dashboard2/install-chat-hook.sh
if bash dashboard2/install-chat-hook.sh; then exit 1; fi
git -C ../base commit -qm next --allow-empty
git pull --ff-only
bash dashboard2/dashboard/ensure-chat.sh
test "$(cat "$HOME/pulls")" = qwen2.5:1.5b
git -C ../base commit -qm update --allow-empty
STRETCH_CHAT_MODEL=example:1 bash dashboard2/update-robot.sh
STRETCH_CHAT_MODEL=off bash dashboard2/dashboard/ensure-chat.sh
test "$(wc -l < "$HOME/pulls")" = 2
test -f "$HOME/example:1"
echo 'Chat setup passed'
