# Dashboard 2 dependencies

Run commands from `~/robotics-dashboard2/dashboard2` on Stretch as the normal desktop user. Stop active robot tasks and the dashboard before updating. See the [README](README.md) for launch and service instructions.

## Laptop simulation only

Use Git, Node.js 22, npm and a modern browser. From the repository root run `cd dashboard2/dashboard`, then `npm ci --include=dev` and `npm run simulate`. This uses Vite, React and the ws package on loopback ports 5194 and 9194. The [simulation and controller test](README.md#preview-connected-controls-on-a-laptop) run without ROS, Docker, Ollama or a robot. No physical gamepad is required for scripted tests.

## Before setup on Stretch

- Ubuntu 24.04 with Bash, system Python 3, standard GNU tools (including tar, timeout and sha256sum), apt, HTTPS certificates and sudo access for missing OS packages. Git is needed to clone the repository.
- ROS 2 Jazzy at `/opt/ros/jazzy/setup.bash` and the [Stretch workspace](https://docs.hello-robot.com/stretch4_install/docs/ros_workspace) at `~/ament_ws/install/setup.bash`. Set `STRETCH_ROS_SETUP` to another setup file if needed. Setup checks `rclpy` and `stretch_nav2`. It does not build the vendor driver, Nav2 stack or hardware configuration.
- A logged-in user with systemd user services for managed launch and the bundled chat service. Use a modern browser with WebRTC, WebSocket and canvas support. Browser gamepad input requires a compatible controller and a secure browser context.
- First installation needs network access for Ubuntu and ROS repositories, GitHub, npm, PyPI, the CPU PyTorch index and the Ollama model registry as applicable. Allow disk space for archives, extracted libraries, models and caches.

## Choose an installation

```bash
# Dashboard and local chat, preserving saved vision settings
bash setup-robot.sh

# Dashboard, local chat, general vision, face matching and robot audio
bash setup-robot.sh --general-models --face-id --audio

# Skip chat installation for this invocation
STRETCH_CHAT_MODEL=off bash setup-robot.sh
```

Choose one command. Passing vision flags rewrites `dashboard/.robot-vision.env`. Supply the full desired selection together. An audio-only or base update keeps the existing vision configuration.

## What setup manages

| Component | Packages and locations |
| --- | --- |
| Base OS | git, curl, python3-venv. Missing packages are installed through apt. |
| ROS additions | ros-jazzy-rosbridge-server, ros-jazzy-slam-toolbox, ros-jazzy-nav2-collision-monitor and ros-jazzy-nav2-msgs when their ROS packages are absent. |
| JavaScript | Node.js 22 and npm. If needed, setup uses nvm under `~/.nvm` (new clone v0.41.0). npm ci installs the [lockfile](dashboard/package-lock.json) including Vite and its React plugin. Runtime packages are React, React DOM, Inter, lucide-react, roslib, socket.io-client, Three.js and urdf-loader. See [package.json](dashboard/package.json). |
| Navigation API | `dashboard/.venv-robot` inherits system ROS packages. The editable [navigation package](deprecated/stretch4_nav_webapp/pyproject.toml) uses setuptools >=77 and wheel to build. Direct requirements are FastAPI >=0.110, Uvicorn standard >=0.27, Pydantic >=2, PyYAML >=6, HTTPX >=0.27 and Pillow >=10. Keep the vendored directory in place. |
| Chat | [Ollama Linux](https://docs.ollama.com/linux), zstd for new archive installs, and the model in [chat-model.txt](dashboard/chat-model.txt), currently qwen2.5:1.5b. |
| Audio | `--audio` installs ffmpeg for ffplay and espeak-ng for speech. Playback needs a working audio device in the robot desktop session. |
| Vision | libgl1, NumPy >=1.26 and <2, OpenCV Python >=4.8 and <4.12. Downloaded vision weights are hash-checked under `~/stretch-vision-models`. |
| Face presence | `--face-presence` adds YuNet. `--face-id` adds YuNet and SFace and enables stereo. Enrollments and camera calibration are separate from setup. |
| General detection | `--general-models` adds YOLO11s, YuNet and stereo. Object inference uses CPU torch 2.9.1, torchvision 0.24.1 and ultralytics 8.4.177. Custom ONNX object models also use onnx and onnxruntime. The optional legacy model environment also lists open_clip_torch 3.2.0 and timm 1.0.30. Local custom files are not included. |

## Local chat behavior

Setup reuses a working Ollama server on 127.0.0.1 port 11434. If installed but stopped, it tries the existing user or system ollama.service. For a new installation it verifies the SHA-256 of the [pinned Linux release](https://github.com/ollama/ollama/releases/tag/v0.40.22) for amd64 or arm64, extracts into `~/.local/share/dashboard2/ollama` and links the executable under `~/.local/bin` if available. With no existing service, it enables `stretch-dashboard2-ollama.service` for the current user. The server manages its own model cache.

Setup pulls only a missing model. Startup and the optional Git hook can retry downloads but do not install software or start services. A chat failure prints a warning and leaves the dashboard usable. To override the tag or disable chat consistently, set `STRETCH_CHAT_MODEL` in the setup shell and the dashboard launch environment, including any systemd unit. Setting it to `off` does not uninstall an existing service.

```bash
# Retry just chat setup and confirm model availability
bash dashboard/ensure-chat.sh --setup
curl -fsS http://127.0.0.1:11434/api/tags

# Inspect the new user service if setup created it
systemctl --user status stretch-dashboard2-ollama.service
```

## Separate services and tests

- The UI uses port 5185, the robot API uses 8081, and the project ROSBridge uses 9092. The offline sample proxy uses 8094. A second dashboard must not own the same driver.
- Managed teleoperation uses the [vendor Web Teleop installation](deprecated/stretch4_web_teleop/README.md), PM2, a trusted HTTPS certificate, its browser peer and the separate `stretch-monitor-teleop.service` described in the README. Managed HTTPS uses 8443. Dashboard setup does not install the vendor launcher, certificates or dashboard service.
- Live mapping and perception need the Stretch drivers, LiDAR, camera topics, calibration and transforms. Saved robot maps are normally under `~/stretch_user/maps`. Setup does not import maps or alter calibration.
- Development tests use Python pytest and Node's test runner. ROS loopbacks require a sourced Jazzy environment. Docker is optional. The pickup experiment uses MuJoCo 3.3.7 in its own virtual environment. The offline HTML replay only needs a browser.

## Check the installed environment

```bash
source /opt/ros/jazzy/setup.bash
source "${STRETCH_ROS_SETUP:-$HOME/ament_ws/install/setup.bash}"
for pkg in stretch_nav2 rosbridge_server slam_toolbox nav2_collision_monitor nav2_msgs; do
  ros2 pkg prefix "$pkg"
done
dashboard/.venv-robot/bin/python -c 'import rclpy, stretch4_nav_webapp.cli'
dashboard/.venv-robot/bin/python -m pip list
if [ -s "$HOME/.nvm/nvm.sh" ]; then source "$HOME/.nvm/nvm.sh" && nvm use 22; fi
node --version
npm --prefix dashboard ls --depth=0
# For the audio option
command -v ffplay espeak-ng
```
