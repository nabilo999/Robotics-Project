# Run the dashboard on Stretch 4 over HDMI

## First-time setup

Use Ubuntu 24.04, ROS 2 Jazzy, the installed Stretch workspace, and Node.js 22. Web Teleoperation needs the official checkout with its npm and Firefox dependencies, robot `.env`, and certificates. The dashboard uses the checkout at `~/ament_ws/src/stretch4_web_teleop` and ROS setup at `~/ament_ws/install/setup.bash` by default. Set `STRETCH_WEB_TELEOP` and `STRETCH_ROS_SETUP` when running setup if those paths differ. Use the same `STRETCH_ROS_SETUP` when starting the dashboard.

From the updated checkout, run:

```bash
cd ~/Robotics-Project
git submodule update --init -- deprecated/stretch4_nav_webapp
cd dashboard
npm ci
/usr/bin/python3 -m venv --system-site-packages .venv-robot
.venv-robot/bin/python -m pip install -e ../deprecated/stretch4_nav_webapp
cd ..
bash dashboard/setup-teleop-service.sh
```

If the dashboard dependencies are already installed, run only the service setup command. Run it from Stretch's desktop account. It installs or updates `stretch-monitor-teleop.service` in the user systemd directory and reloads systemd. Rerun setup after moving the checkout or changing the dependency paths. Check that the body is available with `stretch_body_server --status`. If ROSBridge is missing, install `ros-jazzy-rosbridge-server`.

## Start and connect

```bash
cd ~/Robotics-Project
bash dashboard/start-dashboard.sh
```

1. Open [the dashboard](http://127.0.0.1:5184/). Choose **Home → Connect Robot → Navigation** and enter `http://127.0.0.1:8080`. Wait for **Robot connected**. Use **Settings → Robot · Navigation** if the browser has saved another service.
2. Load a saved map for the room and open **Control**. For a new room, use **Create New Map**, complete preflight, start mapping, then use the gamepad with the area clear and the physical Runstop accessible. Choose **Save map → Stop mapping** before selecting a drive mode.
3. In **Control**, choose **Teleoperate** or **Patrol**. The dashboard engages Runstop, cancels any active Navigation goal, and checks that the previous motion stack has exited before launching the next one.

### Teleoperate

The dashboard joins the operator session when Web Teleoperation is ready. Its local HTTPS origin is `https://localhost:8443`. The browser must trust the upstream robot CA for this origin. With Teleoperation active, visit `https://localhost:8443/operator` if you need to diagnose TLS, then close the operator tab before reconnecting in the dashboard. Only one operator can hold the session.

Check that live video and the operator connection are present. Choose **Enable controls** to request Runstop release. On this robot the dashboard reads the three wheel velocity watchdog settings at startup. With all three enabled, hold a direction arrow to drive and release it to stop.

### Patrol

Select the actual room map. Open **Navigation setup**, use **Set pose** if needed, and check that the map, LiDAR, and robot pose agree. **Enable patrol** requests Runstop release after driver, odometry, readiness, and localization checks. Save at least two distinct locations using **Navigation setup** and choose **Start patrol route**. The route visits all saved locations in their saved order and repeats. **Stop patrol**, **Emergency Stop**, or switching modes ends the route. A failed goal or lost localization or odometry stops the route and requests Runstop. Single Navigation goals remain available when the route is idle.

## Conflicts and logs

The dashboard owns ROSBridge on port `9091`. The managed Web Teleoperation service uses its upstream TLS ROSBridge on `9090` and serves HTTPS on `8443` so the user service can run without elevated privileges. The service runs the official ROS launch, Node server and robot Firefox process directly. The installed upstream `launch_interface.sh` defaults to local signaling, starts detached Screen and PM2 processes, and exits. Do not run that script alongside the dashboard. Its stop script can affect unrelated Screen sessions and PM2 apps.

If Monitoring reports an external launcher or a port conflict, keep Runstop engaged and stop the named process through its own launcher. For the factory gamepad, stop its autostart service for this session if it is running, then close its own terminal if the process remains:

```bash
systemctl --user stop app-stretch_gamepad_teleop@autostart.service
pgrep -af 'stretch_gamepad_teleop|navigation_mppi|stretch_driver|web_interface.launch.py|rosbridge_websocket'
ss -ltnp '( sport = :5184 or sport = :8080 or sport = :8443 or sport = :9090 or sport = :9091 )'
journalctl --user -u stretch-monitor-teleop.service -n 80 --no-pager
```

For an earlier standalone Web Teleoperation launch, use `screen -ls` and `pm2 list` to identify its own ROS session and three PM2 apps. Stop only those entries. The Navigation log is `/tmp/stretch4_nav_webapp_mode_navigation.log`. Keep the body server and any existing Zenoh router running.

## Hardware validation

Open a separate terminal for diagnostics and match the installed robot's ROS environment:

```bash
source /opt/ros/jazzy/setup.bash
source ~/ament_ws/install/setup.bash
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
```

1. With a clear area and the physical Runstop within reach, run the launcher and confirm `curl -f http://127.0.0.1:8080/api/monitoring` returns a JSON status.
2. Choose **Teleoperate**. Verify Runstop stays engaged, no Ubuntu terminal opens, and live camera video appears. In a ROS-sourced diagnostic terminal, check `ros2 node list --no-daemon` and `ros2 topic info /wheel_odom -v --no-daemon`. Confirm exactly one `/stretch_driver` and one odometry publisher, owned by that driver.
3. Use the team's commissioning procedure to verify that a lost command link stops the base within the expected time and distance. Explicitly enable controls and test press/release and Emergency Stop.
4. Switch to **Patrol**. Confirm the Web Teleoperation unit becomes inactive and port `9090` is released. Verify exactly one driver and odometry publisher. Confirm localization, enable Patrol explicitly, then start a route and watch it complete more than one loop.
5. While a patrol goal is active, switch back to **Teleoperate**. Confirm Runstop engages and the goal cancels before Navigation exits. Verify the Web Teleoperation camera returns, and manual driving still requires explicit enable.
6. Stop the active mode with **Emergency Stop**, then press **Ctrl+C** in the launcher. Verify that its Web Teleoperation unit, Navigation driver and dashboard ROSBridge have exited and that the factory body server is still running.

## Stanley's Quip Mode

On Stretch, install the robot audio player with `sudo apt install ffmpeg` if `ffplay` is missing. Open **Monitoring → Other → Soundboard → Presentation → Full presentation introduction** to check the speaker before the demonstration. The introduction and incident announcements are manual.

Open **Quip Mode** beside Patrol Status, enable it, adjust the interval and distance, and save. The interval is the approximate time between attempts. Distance uses wheel odometry along the path. The scheduler runs on Stretch while the dashboard server is running, including when you close the browser. Restarting the server restores the defaults and turns automatic speech off. Manual soundboard playback takes priority.

Edit `quip-policy.js` for timing, selection probabilities, category weights and recent-clip history. Add recordings to `Stanley_quips/` and register them in `stanley-clips.json`. Categories outside the weighted pool need a matching event to play automatically.

## Compare Original patrol and Patrol 2.0

Save a manual map and at least two named locations in visit order. In Edit Map, open the semantic layer, add Restricted and Unrestricted, paint each area, and save the layer. These labels classify observations. Use the separate keepout layer for places the robot must avoid.

Load that map in Monitoring, select Patrol, set the robot pose and confirm the map and LiDAR align. Pick the patrol version next to Patrol Status. Original patrol uses the existing enable and start buttons. For Patrol 2.0, choose **Enable and start Patrol 2.0**. Both use the same checkpoint list. Stop the current run before changing versions.

Patrol 2.0 asks Nav2 to reach each checkpoint in order and loops to the first. Nav2 handles local obstacles and replanning. A terminal navigation failure ends the run and shows the reason. Physical Runstop and stop/mode handoff still apply.

For a supervised alert test without cameras, get the active run ID from `GET /api/monitoring` (field `patrol2.run_id`). From Stretch, submit a test observation to the local robot API, replacing the ID and coordinates with the observed object's position in the loaded map frame, in meters.

```bash
curl -X POST http://127.0.0.1:8080/api/monitoring/patrol2/observations \
  -H 'Content-Type: application/json' \
  -d '{"run_id":"REPLACE_WITH_ACTIVE_RUN_ID","event_id":"demo-1","kind":"person","x":1.2,"y":0.8}'
```

A person in an unrestricted zone or a weapon observation in any zone produces a Monitoring alert. Use a distinct event ID per incident so repeated camera frames can be deduplicated. The patrol cancels its active goal, confirms the base has stopped, and resumes the interrupted checkpoint after the three-second alert window. Emergency Stop ends the run. Live vision integration is pending.
