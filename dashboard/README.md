# Stretch 4 Security Robot dashboard

The checkpoint dashboard runs on the Windows laptop at **http://127.0.0.1:5184**. It opens in a local demo workspace. Home, Mapping & Setup, Control, and Settings share one React application.

## Run on this laptop

Double-click **Start Dashboard.bat** from this folder. When the services are already running, open the address above directly. The launcher starts the map service on loopback port 8093, a synthetic WebRTC robot on 4194, and Vite on 5184. Close the two helper consoles and stop Vite with Ctrl+C after a launcher session.

For a fresh checkout, use Node 22.19 or compatible, Python 3.10+, Microsoft Edge, and the two reference clones under the sibling `deprecated` directory. From PowerShell in `dashboard` run:

```powershell
npm.cmd ci
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ..\deprecated\stretch4_nav_webapp
npm.cmd ci --prefix ..\deprecated\stretch4_web_teleop --legacy-peer-deps --ignore-scripts --no-audit
& '.\Start Dashboard.bat'
```

The launcher also recognizes the existing `deprecated/.nav-venv`. The demo peer loads Express, Socket.IO and Playwright from the Teleop clone and uses installed Edge. The robot launcher's Playwright postinstall is unnecessary for this Windows demo. For separate terminal sessions, run `python demo.py` with that environment, `node demo-peer.cjs`, and `npm run dev` from this folder. To serve a production build locally, use `npm run build` followed by `npm run preview` with the same two helper services.

## Checkpoint walkthrough

1. On Home, choose **View Saved Maps**, then **Edit** on **square-slowdown**. Choose **Speed** to see the band across the room. The brush percentage is the speed the robot retains. Paint and save a different value, then reopen the map to see the saved pixels.
2. The editor also supports occupancy cleanup, keepout, named rooms, crop/rotate and undo using the upstream implementation. **sample-floor** provides a more detailed environment. Demo edits persist under `dashboard/maps/<name>` in Hello Robot's PGM/PNG, YAML and JSON layout. Each map service has its own library.
3. From Home, choose **Load Existing Map** and select a map to enter Control. The selected environment persists for this browser and service. **Connect demo peer** opens a real WebRTC connection to a synthetic camera and sample telemetry. Press and release a direction to exercise the actual command encoding. The peer discards motion. Seeing a speed band here verifies map editing. Measuring the robot's speed requires a running Nav2 speed filter.
4. **Create New Map** begins the first-time workflow. On hardware, enter the environment name, complete preflight, start mapping, drive with the physical gamepad, save the map, then stop mapping. Choose **Edit Map** to define areas. Returning operators can load that map directly.

## Robot operation on a trusted LAN

The laptop UI stays bound to loopback. Its browser calls the configured robot service directly. Use a robot address reachable from the laptop, keep the laptop and robot on the trusted LAN, and avoid port forwarding. Settings takes a service origin, such as `http://stretch.local:8080` or `https://stretch.local`. Use the actual hostname or IP for the robot.

**One robot launcher at a time.** Navigation starts ROS launch processes with the Stretch driver, and Teleop's `launch/web_interface.launch.py` also starts that driver. The dashboard selects exactly one robot service per page session. Switching Settings changes the browser destination. It cannot stop a launcher on the robot or reserve its driver against another operator. Stop active robot modes, close other control sessions and complete the on-robot handoff first.

### Mapping, navigation and head camera

On the Stretch 4 with Ubuntu 24.04, source ROS 2 Jazzy and the Stretch workspace. Install the navigation app using its README, with `stretch_nav2`, `rclpy` and `rosbridge_server` available. If Teleop was running, stop it with `./stop_interface.sh` in its repository. Then run:

```bash
stretch_nav_webapp --disconnected --host <robot-lan-ip> --port 8080
```

Choose **Robot · Navigation** and apply the HTTP address in Settings. Test the connection, then choose **Connect navigation backend**. The API's connected flag means it may manage robot resources. The dashboard also polls body-server readiness before reporting the robot connected. Robot pages use the rosbridge port advertised by the backend, commonly 9090. Allow this WebSocket and the HTTP port on the trusted LAN.

Load a map of the actual environment. In Control, choose the existing navigation filters, start navigation, and use **Set pose** to place and orient the robot. Localization and the displayed pose use real TF/AMCL messages. Select a goal on the map or choose a saved location. Goal submission requires a reported localization, recent joint telemetry and a released runstop. Use the upstream cancel or stop actions to interrupt navigation. Dock commands require dock configuration and a running docking companion. The upstream right-head-camera viewer starts the camera on demand and receives compressed ROS images. Stop camera and active modes, disconnect the backend, then exit the robot launcher before handing over to Teleop.

### Teleoperation and WebRTC camera

With Navigation stopped, use the upstream Teleop installation for ROS 2 Jazzy. On the robot run:

```bash
colcon_cd stretch4_web_teleop
./launch_interface.sh --local
```

The launcher starts its ROS stack, local HTTPS signaling and robot-side browser. Use a robot certificate trusted by the laptop for its exact hostname. Choose **Robot · Teleoperation** in Settings, apply the HTTPS origin, open Control and select **Connect operator**. Only one operator may occupy the upstream seat. The dashboard uses Socket.IO over WebSocket and the robot browser's WebRTC navigation-camera track. It uses the original data channel and driver lease for base commands.

Real camera and telemetry can be commissioned before enabling live base commands. **Live base drive is gated until the robot-side velocity timeout is verified.** On release, pointer cancellation, page hide, blur, session loss or component unmount, the UI ends its held command. While a link is usable it also sends zero velocity. A broken radio link cannot carry a final zero command. Verify the installed driver's independent command timeout and stop distance using the team's hardware commissioning procedure. Once verified, set `VITE_VERIFIED_BASE_TIMEOUT=1` in the laptop process environment and restart Vite (or rebuild a production bundle). The demo exercises the controls without this setting. Release the operator session and use `./stop_interface.sh` on the robot before returning to Navigation.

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

The replacement battery is needed to verify actual camera orientation and latency, gamepad and homing checks, live SLAM/map saving, the localization transform, goal execution and cancellation, speed/keepout filter behavior, docking at a configured dock, LAN handoff, and loss-of-link stopping on the installed firmware. Confirm voltage, runstop and driver-lease telemetry against the robot during commissioning. The synthetic peer demonstrates browser behavior only.

