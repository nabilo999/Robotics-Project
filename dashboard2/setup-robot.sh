#!/usr/bin/env bash
set -eo pipefail

usage() {
  cat <<'HELP'
Usage: bash setup-robot.sh [--face-presence] [--face-id]
                           [--object-model PATH] [--extra-object-model PATH]
                           [--general-models] [--weapon-bundle DIRECTORY] [--audio]

Run on Stretch 4 with Ubuntu 24.04, ROS 2 Jazzy, and the installed Stretch
ROS workspace. With no options, install the base dashboard and keep any
saved vision configuration. Setup also installs Ollama and caches the local
chat model unless STRETCH_CHAT_MODEL=off. Set STRETCH_CHAT_MODEL to a
local model tag to override the default. Supply all desired vision options together
when updating that configuration. See README.md for the model files.

--face-presence         Install OpenCV and YuNet for face detection
--face-id               Install Face ID models and enable calibrated stereo
--general-models        Download YOLO11s and YuNet for general objects, people, and faces
--object-model PATH     Use a trusted local Ultralytics .onnx or .pt model
--extra-object-model PATH  Alternate with a second trusted model at higher resolution
--weapon-bundle DIR     Use your local RoboticsFall2026 v5.2 review bundle
--audio                 Install the soundboard and speech playback tools
HELP
}

fail() { printf 'Dashboard 2 setup: %s\n' "$*" >&2; exit 1; }

face_presence=0
face_id=0
general_models=0
audio=0
object_model=
extra_model=
weapon_bundle=
while (( $# )); do
  case "$1" in
    --face-presence) face_presence=1 ;;
    --face-id) face_id=1 ;;
    --general-models) general_models=1 ;;
    --audio) audio=1 ;;
    --object-model|--extra-object-model|--weapon-bundle)
      [[ $# -ge 2 && -n "$2" && "$2" != -* ]] || fail "$1 requires a path."
      if [[ "$1" == --object-model ]]; then
        object_model=$(realpath -- "$2") || fail "Cannot resolve object model path."
      elif [[ "$1" == --extra-object-model ]]; then
        extra_model=$(realpath -- "$2") || fail "Cannot resolve extra object model path."
      else
        weapon_bundle=$(realpath -- "$2") || fail "Cannot resolve detector bundle directory."
      fi
      shift
      ;;
    -h|--help) usage; exit 0 ;;
    *) fail "Unknown option $1. See --help." ;;
  esac
  shift
done

[[ "$(uname -s)" == Linux && -r /etc/os-release ]] || fail "Run this on Stretch's Ubuntu desktop."
source /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 ]] || fail "Ubuntu 24.04 is required."
[[ $EUID -ne 0 ]] || fail "Run as your normal Stretch user. Setup may use sudo for Ubuntu packages and to start an existing system Ollama service."

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
dashboard="$root/dashboard"
nav_package="$root/deprecated/stretch4_nav_webapp"
[[ -f "$dashboard/package-lock.json" && -f "$nav_package/pyproject.toml" ]] ||
  fail "Dashboard source is missing. Run this from the complete Dashboard 2 checkout."
ros_setup=/opt/ros/jazzy/setup.bash
stretch_setup="${STRETCH_ROS_SETUP:-$HOME/ament_ws/install/setup.bash}"
[[ -r "$ros_setup" ]] || fail "Install ROS 2 Jazzy using the Stretch setup instructions in README.md."
[[ -r "$stretch_setup" ]] || fail "Install the Stretch ROS workspace or set STRETCH_ROS_SETUP to its setup.bash."
source "$ros_setup"
source "$stretch_setup"
ros2 pkg prefix stretch_nav2 >/dev/null 2>&1 ||
  fail "ROS package stretch_nav2 is unavailable. Check the installed Stretch ROS workspace."
/usr/bin/python3 -c 'import rclpy' ||
  fail "System Python cannot import ROS Jazzy rclpy. Check the installed ROS environment."

if (( general_models )) && [[ -n "$object_model" || -n "$extra_model" ]]; then
  fail "Choose --general-models or supply your own object weights."
fi
for model in "$object_model" "$extra_model"; do
  if [[ -n "$model" ]]; then
    [[ -s "$model" && ( "$model" == *.onnx || "$model" == *.pt ) ]] ||
      fail "Provide an existing .onnx or .pt object model."
  fi
done
if [[ -n "$weapon_bundle" ]]; then
  /usr/bin/python3 - "$nav_package/stretch4_nav_webapp/weapon_detection.py" "$weapon_bundle" <<'PY' ||
import json
from pathlib import Path
import runpy
import sys

review = runpy.run_path(sys.argv[1])
bundle = Path(sys.argv[2])
for name in ("config.json", "prompts.json"):
    json.loads((bundle / name).read_text(encoding="utf-8"))
for name in review["MODELS"]:
    review["verified_weights"](bundle, name)
PY
    fail "Copy the four verified v5.2 detector bundle files listed in README.md."
fi
for path in "$object_model" "$extra_model" "$weapon_bundle"; do
  [[ "$path" != *$'\n'* && "$path" != *$'\r'* ]] ||
    fail "Model paths must fit on one line."
done

apt_packages=()
utilities=(git curl python3-venv)
if (( audio )); then utilities+=(ffmpeg espeak-ng); fi
for package in "${utilities[@]}"; do
  if ! dpkg-query -W -f='${db:Status-Status}\n' "$package" 2>/dev/null | grep -qx installed; then
    apt_packages+=("$package")
  fi
done
ros_packages=(rosbridge_server slam_toolbox nav2_collision_monitor nav2_msgs)
for package in "${ros_packages[@]}"; do
  if ! ros2 pkg prefix "$package" >/dev/null 2>&1; then
    apt_packages+=("ros-jazzy-${package//_/-}")
  fi
done
if (( face_presence || face_id || general_models )) || [[ -n "$object_model" || -n "$extra_model" || -n "$weapon_bundle" ]]; then
  if ! dpkg-query -W -f='${db:Status-Status}\n' libgl1 2>/dev/null | grep -qx installed; then
    apt_packages+=(libgl1)
  fi
fi
if (( ${#apt_packages[@]} )); then
  sudo apt-get update
  sudo apt-get install -y "${apt_packages[@]}"
fi

for package in "${ros_packages[@]}"; do
  ros2 pkg prefix "$package" >/dev/null 2>&1 ||
    fail "ROS package $package is unavailable. Check the Jazzy installation."
done

model_dir="$HOME/stretch-vision-models"
fetch_model() {
  local url="$1" target="$2" sha="$3"
  if printf '%s  %s\n' "$sha" "$target" | sha256sum --check --status; then
    return
  fi
  local downloaded
  downloaded=$(mktemp "$target.part.XXXXXX")
  if ! curl --fail --location --retry 3 --output "$downloaded" "$url" ||
     ! printf '%s  %s\n' "$sha" "$downloaded" | sha256sum --check --status; then
    rm -f -- "$downloaded"
    fail "Download or checksum failed for $url."
  fi
  mv -- "$downloaded" "$target"
}
if (( general_models )); then
  mkdir -p -- "$model_dir"
  release=https://github.com/ultralytics/assets/releases/download/v8.3.0
  fetch_model "$release/yolo11s.pt" "$model_dir/yolo11s.pt" \
    85a76fe86dd8afe384648546b56a7a78580c7cb7b404fc595f97969322d502d5
  object_model="$model_dir/yolo11s.pt"
fi

if ! command -v npm >/dev/null || [[ "$(node --version 2>/dev/null)" != v22.* ]]; then
  export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
  if [[ ! -s "$NVM_DIR/nvm.sh" ]]; then
    git clone --depth 1 --branch v0.41.0 https://github.com/nvm-sh/nvm.git "$NVM_DIR"
  fi
  source "$NVM_DIR/nvm.sh" --no-use
  nvm use 22 || nvm install 22
fi

cd -- "$dashboard"
lock_hash=$(sha256sum package-lock.json)
if [[ ! -f node_modules/vite/bin/vite.js ||
      ! -f node_modules/.dashboard2-lock ||
      "$(cat node_modules/.dashboard2-lock)" != "$lock_hash" ]] ||
   ! npm ls --depth=0 --silent >/dev/null; then
  npm ci --include=dev
  printf '%s\n' "$lock_hash" > node_modules/.dashboard2-lock
fi

python="$dashboard/.venv-robot/bin/python"
if [[ ! -x "$python" ]]; then
  /usr/bin/python3 -m venv --system-site-packages "$dashboard/.venv-robot"
fi
check_navigation() {
  "$python" - "$nav_package" <<'PY'
from pathlib import Path
import sys
import rclpy
import stretch4_nav_webapp.cli as cli

if Path(cli.__file__).resolve().parent.parent != Path(sys.argv[1]).resolve():
    raise SystemExit("Dashboard Python is importing Navigation from a different checkout.")
PY
}
if ! check_navigation >/dev/null 2>&1; then
  "$python" -m pip install -e "$nav_package"
  check_navigation
fi

if (( face_presence || face_id )) || [[ -n "$object_model" || -n "$extra_model" || -n "$weapon_bundle" ]]; then
  # Keep the distro’s Jazzy and SciPy extensions compatible with NumPy 1.x.
  requirements=('numpy>=1.26,<2' 'opencv-python>=4.8,<4.12')
  if [[ -n "$object_model" || -n "$extra_model" || -n "$weapon_bundle" ]]; then
    "$python" -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.9.1 torchvision==0.24.1
    requirements+=(ultralytics==8.4.177)
  fi
  if [[ "$object_model" == *.onnx || "$extra_model" == *.onnx ]]; then
    requirements+=(onnx onnxruntime)
  fi
  if [[ -n "$weapon_bundle" ]]; then
    requirements+=(open_clip_torch==3.2.0 timm==1.0.30)
  fi
  "$python" -m pip install "${requirements[@]}"
  "$python" -c 'import cv2; assert hasattr(cv2, "CascadeClassifier")'
  opt_config=$(mktemp "$dashboard/.robot-vision.env.XXXXXX")
  trap 'rm -f -- "$opt_config"' EXIT
  if (( face_id || face_presence || general_models )); then
    "$python" -c 'import cv2; assert hasattr(cv2, "FaceDetectorYN")'
    mkdir -p -- "$model_dir"
    zoo=https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models
    fetch_model "$zoo/face_detection_yunet/face_detection_yunet_2023mar.onnx" "$model_dir/yunet.onnx" \
      8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
    printf 'STRETCH_FACE_YUNET=%s\n' "$model_dir/yunet.onnx" >> "$opt_config"
  fi
  if (( general_models || face_id )); then
    printf 'STRETCH_HEAD_STEREO=1\n' >> "$opt_config"
  fi
  if (( face_id )); then
    "$python" -c 'import cv2; assert hasattr(cv2, "FaceRecognizerSF")'
    fetch_model "$zoo/face_recognition_sface/face_recognition_sface_2021dec.onnx" "$model_dir/sface.onnx" \
      0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79
    printf 'STRETCH_FACE_SFACE=%s\n' "$model_dir/sface.onnx" >> "$opt_config"
  fi
  if [[ -n "$object_model" ]]; then
    "$python" -c 'import ultralytics'
    if [[ "$object_model" == *.onnx || "$extra_model" == *.onnx ]]; then
      "$python" -c 'import onnxruntime'
    fi
    printf 'STRETCH_DETECTOR_WEIGHTS=%s\n' "$object_model" >> "$opt_config"
  fi
  if [[ -n "$extra_model" ]]; then
    "$python" -c 'import ultralytics'
    if [[ "$extra_model" == *.onnx && "$object_model" != *.onnx ]]; then
      "$python" -c 'import onnxruntime'
    fi
    printf 'STRETCH_DETECTOR_EXTRA_WEIGHTS=%s\n' "$extra_model" >> "$opt_config"
  fi
  if [[ -n "$weapon_bundle" ]]; then
    "$python" -c 'import open_clip; import timm; import ultralytics'
    printf 'STRETCH_WEAPON_BUNDLE=%s\n' "$weapon_bundle" >> "$opt_config"
  fi
  mv -- "$opt_config" "$dashboard/.robot-vision.env"
  trap - EXIT
fi

if ! bash "$root/dashboard/ensure-chat.sh" --setup; then
  echo 'Local chat setup failed. Retry with bash dashboard/ensure-chat.sh --setup. Other dashboard features remain available.' >&2
fi
printf '\nSetup complete. From %s, start Dashboard 2 with:\n  bash dashboard/start-dashboard.sh\n' "$root"
