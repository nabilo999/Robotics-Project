# Stretch 4 Security Robot dashboard

For the HDMI setup, run the dashboard directly on Stretch's Ubuntu desktop. Home, Mapping & Setup, Control, and Settings share one React application.

## Run on Stretch

Follow the [on-robot quickstart](ROBOT-QUICKSTART.md) for first-time dependency setup. Then run `bash dashboard/start-dashboard.sh` from the repository root and open **http://127.0.0.1:5184/** in Stretch's browser. The launcher starts the dashboard and a disconnected Navigation backend. Stop both from the launcher terminal with Ctrl+C.

Use `bash dashboard/start-dashboard.sh --teleop-unit stretch-monitor-teleop.service` after configuring the Monitoring supervisor service below. Both web processes bind to loopback. The launcher's defaults apply with fresh browser settings. If you previously saved a workspace, use **Settings → Robot · Navigation** with **http://127.0.0.1:8080**.

## Run the local demo

The demo is optional and uses a simulated robot. On Windows, initialize the two reference repositories and run these once from `dashboard`:

```powershell
git submodule update --init -- ../deprecated/stretch4_nav_webapp ../deprecated/stretch4_web_teleop
npm.cmd ci
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ..\deprecated\stretch4_nav_webapp
npm.cmd ci --prefix ..\deprecated\stretch4_web_teleop --legacy-peer-deps --ignore-scripts --no-audit
```

In three terminals from `dashboard`, run `.\.venv\Scripts\python.exe demo.py`, `node demo-peer.cjs`, and `npm.cmd run dev`. The synthetic peer uses installed Edge. Open **http://127.0.0.1:5184/** and select **Local demo** in Settings.

## Checkpoint walkthrough

1. On Home, choose **View Saved Maps**, then **Edit** on **square-slowdown**. Choose **Speed** to see the band across the room. The brush percentage is the speed the robot retains. Paint and save a different value, then reopen the map to see the saved pixels.
2. The editor also supports occupancy cleanup, keepout, named rooms, crop/rotate and undo using the upstream implementation. **sample-floor** provides a more detailed environment. Demo edits persist under `dashboard/maps/<name>` in Hello Robot's PGM/PNG, YAML and JSON layout. Each map service has its own library.
3. From Home, choose **Load Existing Map** and select a map to enter Control. The selected environment persists for this browser and service. **Connect demo peer** opens a real WebRTC connection to a synthetic camera and sample telemetry. Press and release a direction to exercise the actual command encoding. The peer discards motion. Seeing a speed band here verifies map editing. Measuring the robot's speed requires a running Nav2 speed filter.
4. **Create New Map** begins the first-time workflow. On hardware, enter the environment name, complete preflight, start mapping, drive with the physical gamepad, save the map, then stop mapping. Choose **Edit Map** to define areas. Returning operators can load that map directly.

## Robot operation on a trusted LAN

The dashboard UI stays bound to loopback. Its browser calls the configured robot service directly. For HDMI, use the loopback defaults from the quickstart. Use a robot address reachable from the laptop, keep the laptop and robot on the trusted LAN, and avoid port forwarding. Settings takes a service origin, such as `http://stretch.local:8080` or `https://stretch.local`. Use the actual hostname or IP for the robot.

**One motion stack at a time.** Navigation and Teleoperation each start a Stretch driver. With the standalone services, Settings changes the browser destination and the operator completes the handoff on Stretch. The Monitoring supervisor owns that handoff when deployed.

### Monitoring supervisor

The existing standalone launchers continue to work with Monitoring in their own modes. To enable the **Teleoperate / Patrol** switch, run `monitoring_robot.py` on Stretch in place of the standalone navigation backend. It uses the existing navigation API, map store, driver Runstop, and Teleoperation WebRTC client. The demo uses the same handoff state machine with a simulated robot. It issues no physical commands.

Configure a dedicated systemd user service on Stretch for the upstream Teleoperation launcher. Use the actual checkout path in `WorkingDirectory` and `ExecStart`. The child processes must stay in the unit's control group. Keep this unit under supervisor control, with the body server and ROS middleware running independently. Install the upstream Teleoperation dependencies and trusted HTTPS certificate first.

```ini
[Unit]
Description=Stretch Monitoring Teleoperation

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/path/to/stretch4_web_teleop
ExecStart=/path/to/stretch4_web_teleop/launch_interface.sh --local
Environment=PM2_HOME=%h/.pm2-stretch-monitor
KillMode=control-group
KillSignal=SIGINT
Restart=no
TimeoutStartSec=85
TimeoutStopSec=45
```

Save the unit as `~/.config/systemd/user/stretch-monitor-teleop.service` and run `systemctl --user daemon-reload`. Leave it inactive. Stop standalone Navigation, Teleoperation, and test drivers before starting the supervisor. From a ROS 2 Jazzy terminal on Stretch with the navigation app installed, run:

```bash
python3 monitoring_robot.py --host <robot-lan-ip> --teleop-unit stretch-monitor-teleop.service
```

When using the HDMI launcher, pass the service name with `--teleop-unit` to start the supervisor on loopback. In **Settings**, use **http://127.0.0.1:8080** for Navigation and the trusted Teleoperation HTTPS origin (typically **https://localhost** on the robot). The supervisor's ROS WebSocket uses port `9091` by default, separate from Teleoperation's local bridge. Open **Control**, which shows Monitoring, and select a saved map before choosing **Patrol**. A handoff latches Runstop, cancels autonomous goals, checks fresh stationary odometry, and shuts down the previous driver before bringing up the other service. For Patrol, use **Navigation setup** to set the robot position if needed. For Teleoperation, connect the operator session. **Enable controls** is an explicit confirmation once the new mode is ready. Checkpoint routes, Talk, Other, and alerts are reserved for future work.

Commission both handoff directions, the Runstop acknowledgment, loss of link, loss of odometry, and the driver's independent command timeout on the actual robot before using the supervisor for motion. The laptop demo and automated checks do not exercise the installed hardware.

### Mapping, navigation and head camera

On the Stretch 4 with Ubuntu 24.04, source ROS 2 Jazzy and the Stretch workspace. Install the navigation app using its README, with `stretch_nav2`, `rclpy` and `rosbridge_server` available. If Teleop was running, stop it with `./stop_interface.sh` in its repository. Then run:

```bash
stretch_nav_webapp --disconnected --host <robot-lan-ip> --port 8080
```

Choose **Robot · Navigation** and apply the HTTP address in Settings. Test the connection, then choose **Connect navigation backend**. The API's connected flag means it may manage robot resources. The dashboard also polls body-server readiness before reporting the robot connected. Robot pages use the rosbridge port advertised by the backend, commonly 9090. Allow this WebSocket and the HTTP port on the trusted LAN.

Load a map of the actual environment. In Control, choose the existing navigation filters, start navigation, and use **Set pose** to place and orient the robot. Localization and the displayed pose use real TF/AMCL messages. Select a goal on the map or choose a saved location. Goal submission and docking require localization, current driver and LiDAR telemetry, body-server readiness and a released Runstop. Use the upstream cancel or stop actions to interrupt navigation. Dock commands require dock configuration and a running docking companion. The upstream right-head-camera viewer starts the camera on demand and receives compressed ROS images. Stop camera and active modes, disconnect the backend, then exit the robot launcher before handing over to Teleop.

### Teleoperation and WebRTC camera

With Navigation stopped, use the upstream Teleop installation for ROS 2 Jazzy. On the robot run:

```bash
colcon_cd stretch4_web_teleop
./launch_interface.sh --local
```

The launcher starts its ROS stack, local HTTPS signaling and robot-side browser. Use a robot certificate trusted by the laptop for its exact hostname. Choose **Robot · Teleoperation** in Settings, apply the HTTPS origin, open Control and select **Connect operator**. Only one operator may occupy the upstream seat. The dashboard uses Socket.IO over WebSocket and the robot browser's WebRTC navigation-camera track. It uses the original data channel and driver lease for base commands.

Real camera and telemetry can be commissioned before enabling live base commands. **Live base drive is gated until the robot-side velocity timeout is verified.** On release, pointer cancellation, page hide, blur, session loss or component unmount, the UI ends its held command. While a link is usable it also sends zero velocity. A broken radio link cannot carry a final zero command. Verify the installed driver's independent command timeout and stop distance using the team's hardware commissioning procedure. Once verified, restart the dashboard with `VITE_VERIFIED_BASE_TIMEOUT=1 bash dashboard/start-dashboard.sh` (include `--teleop-unit` if using the supervisor). The demo exercises the controls without this setting. Release the operator session and use `./stop_interface.sh` on the robot before returning to Navigation.

## Implementation and attribution

| Area | Source and integration |
| --- | --- |
| Dashboard | Team React shell, pages, connection settings, occupancy thumbnails, map selection, manual controls, demo helpers and checks in this folder. |
| Mapping and navigation | Adapted React components in `src/vendor/nav` from Hello Robot's `stretch4_nav_webapp` at `2f7feaa`. The same FastAPI backend provides status, readiness, map files, mode lifecycle, goals, cancellation, docking and camera management. ROS topics feed the upstream viewers. The dashboard supplies service URLs, selected map, stricter start/goal gates and the surrounding interface. |
| Map editor | Upstream editor, canvas, room tools, masks and transforms. Offline `demo.py` embeds the existing app factory in disconnected mode with a local map-route allowlist. |
| Manual control | Adapted `RemoteRobot`, LAN signaling, WebRTC connection and message types in `src/vendor/shared` from `stretch4_web_teleop` at `d609c78`. Dashboard adaptations supply the selected operator endpoint, LAN ICE configuration, module exports and connection disposal. Drive commands retain the upstream lease check and runstop checks on the receiving robot. |
| Notices | The upstream license texts are in `licenses/`. The reference clones retain the full source history. |

The UI uses React, Vite, Three.js, roslib, Lucide icons and a locally bundled Inter font. Navigation and Teleop are integrated as components and service clients. The laptop also works independently of the project's TurtleBot Gazebo environment.

## Verification and remaining hardware checks

With the three demo services running, execute `node smoke.cjs`. It creates a temporary map, opens the editor, paints and saves a speed layer, loads the map into Control, receives synthetic video and observes a held drive command followed by zero velocity on release. It also checks Settings and mobile Home. Run `node nav-contract.cjs` to verify that preflight blocks an unready robot and that the dashboard sends the named map save and mapping/navigation start/stop requests to local HTTP fixtures. `npm run build` checks the production bundle.

Hardware commissioning is needed to verify actual camera orientation and latency, gamepad and homing checks, live SLAM/map saving, the localization transform, goal execution and cancellation, speed/keepout filter behavior, docking at a configured dock, LAN handoff, and loss-of-link stopping on the installed firmware. Confirm voltage, runstop and driver-lease telemetry against the robot during commissioning. The synthetic peer demonstrates browser behavior only.

