#!/usr/bin/env bash
set -euo pipefail

project_directory="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$project_directory"

required_files=(
  detector.py
  camera.py
  core.py
  model.py
  verifier.py
  tracking.py
  references.py
  review_captures.py
  config.json
  prompts.json
  requirements.txt
)

for required_file in "${required_files[@]}"; do
  if [[ ! -f "$required_file" ]]; then
    echo "Missing required file: $required_file" >&2
    exit 1
  fi
done

mkdir -p captures
if [[ ! -f "captures/.gitignore" ]]; then
  printf '*\n!.gitignore\n' > captures/.gitignore
fi

if [[ -n "${PYTHON_EXECUTABLE:-}" ]]; then
  python_executable="$PYTHON_EXECUTABLE"
elif command -v py.exe >/dev/null 2>&1 || [[ -x ".venv-win/Scripts/python.exe" ]]; then
  if command -v py.exe >/dev/null 2>&1; then
    windows_python=(py.exe -3.12)
  else
    windows_python=("$project_directory/.venv-win/Scripts/python.exe")
  fi
  environment_windows_path="$("${windows_python[@]}" -c 'import hashlib, os; from pathlib import Path; key=hashlib.sha256(Path("requirements.txt").read_bytes()).hexdigest()[:12]; print(Path(os.environ["LOCALAPPDATA"]) / "rd" / key)')"
  environment_windows_path="${environment_windows_path//$'\r'/}"
  if command -v wslpath >/dev/null 2>&1; then
    environment_directory="$(wslpath -u "$environment_windows_path")"
  elif command -v cygpath >/dev/null 2>&1; then
    environment_directory="$(cygpath -u "$environment_windows_path")"
  else
    environment_directory="${environment_windows_path//\\//}"
  fi
  python_executable="$environment_directory/Scripts/python.exe"
  if [[ ! -x "$python_executable" ]]; then
    echo "Creating a Windows Python environment outside the project folder..."
    MSYS2_ARG_CONV_EXCL='*' "${windows_python[@]}" -m venv "$environment_windows_path"
  fi
elif [[ -x ".venv/bin/python" ]]; then
  python_executable="$project_directory/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  echo "Creating a Python environment..."
  python3 -m venv .venv
  python_executable="$project_directory/.venv/bin/python"
else
  echo "Python was not found. Install Windows Python 3.12 or Python 3.12 with venv support." >&2
  exit 1
fi

if [[ ! -x "$python_executable" ]]; then
  echo "Python environment is incomplete: $python_executable" >&2
  exit 1
fi

python_version="$("$python_executable" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
if ! "$python_executable" -c 'import sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] < (3, 14) else 1)'; then
  echo "Python $python_version is unsupported. Use Python 3.10 through 3.13." >&2
  exit 1
fi

requirements_hash="$("$python_executable" -c 'import hashlib; print(hashlib.sha256(open("requirements.txt", "rb").read()).hexdigest())')"
requirements_hash="${requirements_hash//$'\r'/}"
setup_marker="$(dirname "$python_executable")/.detector-setup"
setup_required=false

if [[ ! -f "$setup_marker" ]] || [[ "$(cat "$setup_marker")" != "$requirements_hash" ]]; then
  setup_required=true
elif ! "$python_executable" -c 'import cv2, open_clip, PIL, safetensors, timm, tkinter, torch, torchvision, ultralytics' >/dev/null 2>&1; then
  setup_required=true
fi

if [[ "$setup_required" == true ]]; then
  echo "Installing detector dependencies with Python $python_version..."
  "$python_executable" -m pip install --upgrade pip
  torch_index_url="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cpu}"
  "$python_executable" -m pip install torch==2.9.1 torchvision==0.24.1 --index-url "$torch_index_url"
  "$python_executable" -m pip install -r requirements.txt
  "$python_executable" -m pip check
  "$python_executable" -c 'import cv2, open_clip, PIL, safetensors, timm, tkinter, torch, torchvision, ultralytics'
  printf '%s\n' "$requirements_hash" > "$setup_marker"
else
  echo "Python dependencies are ready."
fi

if [[ "${1:-}" == "--review" ]]; then
  shift
  exec "$python_executable" review_captures.py "$@"
fi

echo "Checking model files..."
"$python_executable" detector.py --download-models

if [[ "$#" -eq 0 ]]; then
  set -- --camera 0 --recognition both
fi

echo "Starting detector with Python $python_version..."
exec "$python_executable" detector.py "$@"
