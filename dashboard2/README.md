# Stretch 4 Dashboard 2

[Update Stretch](#update-an-existing-robot) · [First installation](#install-and-start) · [Dependencies](DEPENDENCIES.md) · [Laptop simulation](#preview-connected-controls-on-a-laptop) · [Gamepad controls](#stretch-4-gamepad) · [Switch chat models](#chat-in-the-terminal-or-switch-the-dashboard-model)

## Preview connected controls on a laptop

Use Node.js 22 and npm. From the repository root, run these commands in a laptop terminal. Skip the first line if you are already in the dashboard2 directory.

```bash
cd dashboard2
cd dashboard
npm ci --include=dev
npm run simulate
```

Open [the simulator](http://127.0.0.1:5194/) and choose Control. Ports 5194 and 9194 are local only. Five synthetic cameras, example boxes, a lab map, battery and Runstop state exercise the interface. This preview cannot drive Stretch or test physical stops, real detections, the robot speaker, navigation or Ollama. Press Ctrl+C to exit.

[Classroom rehearsal](http://127.0.0.1:5194/?rehearse) runs the Dashboard 3 classroom loop and two scripted inspections on a bundled image. Toggle simulated detections before a run. Audio is opt-in and plays on this computer. The page does not load live maps or issue robot commands.

### Stretch 4 gamepad

In Control → Teleoperate select **Stretch 4 gamepad (joint space)** on a secure browser origin with a standard gamepad. The original Browser gamepad remains available. Use the operator connection and enable controls. Center both sticks and release all buttons before holding LT. Release LT to stop. Recenter after disconnecting or changing windows. The preview has no driver lease.

| Input while holding LT | Command |
|---|---|
| Left stick | Forward, reverse or strafe |
| LB or RB | Turn left or right |
| LB and RB plus right stick horizontal | Variable turn |
| D-pad up/down, left/right | Raise/lower lift, retract/extend arm |
| Right stick | Wrist yaw or pitch |
| RT plus LB or RB | Roll wrist |
| RT plus left stick | Constrain translation to one axis |
| A or B | Close or open gripper |

This browser profile follows [Hello Robot joint space](https://github.com/hello-robot/stretch4_body/blob/main/stretch4_body/core/gamepad_control_mappings.py) with a separate LT enable, limited speeds and one action at a time. [Check controller input](http://127.0.0.1:5194/tests/controller.html) with the simulator running. The tester displays commands locally without a robot connection. The profile uses fixed WebRTC pitch direction (no automatic roll inversion), the dominant wrist axis and omits flying-gripper IK and system shortcuts. Do not run native gamepad teleop concurrently. Run `node --test tests/connected.test.mjs` from the dashboard folder to test synthetic input and route playback math.

## Update an existing robot

Finish any patrol, park Stretch, and stop manual launchers first. For a managed dashboard, run the following on the robot. Setup installs Ollama if missing, starts its local service and downloads the configured model. The first download requires internet.

```bash
cd ~/robotics-dashboard2/dashboard2
systemctl --user stop stretch-project-dashboard2.service &&
  git switch dashboard2 &&
  git pull --ff-only origin dashboard2 &&
  bash setup-robot.sh &&
  systemctl --user start stretch-project-dashboard2.service
systemctl --user is-active stretch-project-dashboard2.service
curl -fsS http://127.0.0.1:11434/api/tags
```

If you normally launch by hand, stop the old launcher with Ctrl+C and use this sequence instead.

```bash
cd ~/robotics-dashboard2/dashboard2
git switch dashboard2 &&
  git pull --ff-only origin dashboard2 &&
  bash setup-robot.sh &&
  bash dashboard/start-dashboard.sh
```

Keep any launch arguments you normally use. Open [Dashboard 2](http://127.0.0.1:5185/) on Stretch. A plain update preserves saved vision settings. If Git reports a conflict, resolve it before restarting. If only chat setup fails, the dashboard can still start.

Run `bash install-chat-hook.sh` once if you want the optional Git hook. It runs after a successful merge or fast-forward on dashboard2 in this trusted checkout. It leaves existing hooks alone. Git cannot install a hook just by pulling files. An already up-to-date pull does not fire the hook. The installer and launcher also check the cache independently. A failed download leaves the code in place. Retry installation, startup and model sync with `bash dashboard/ensure-chat.sh --setup`.

For subsequent updates, use the wrapper to pull and refresh dependencies together. It also works without the hook.

```bash
cd ~/robotics-dashboard2/dashboard2
systemctl --user stop stretch-project-dashboard2.service
bash update-robot.sh && systemctl --user start stretch-project-dashboard2.service
```

## Install and start

Run these commands on Stretch's Ubuntu desktop. The installer expects Ubuntu 24.04, ROS 2 Jazzy, and Hello Robot's installed Stretch ROS workspace. For a robot that still needs its vendor workspace, use [Hello Robot's workspace setup](https://docs.hello-robot.com/stretch4_install/docs/ros_workspace). Use the commands below as the normal Stretch user. If `git` is missing, run `sudo apt update && sudo apt install git` before cloning.

```bash
git clone --branch dashboard2 https://github.com/nabilo999/Robotics-Project.git ~/robotics-dashboard2
cd ~/robotics-dashboard2/dashboard2
bash setup-robot.sh
```

For an existing Dashboard 2 checkout, start with `cd ~/robotics-dashboard2/dashboard2`. The installer checks ROS and the Stretch workspace, installs missing Ubuntu packages and Node.js 22, checks the frontend against its lockfile, and prepares the system-Python virtual environment and Navigation backend. Run the same command after pulling updates. If you installed Stretch's ROS workspace somewhere other than `~/ament_ws/install`, export its setup path when installing and launching.

```bash
export STRETCH_ROS_SETUP="$HOME/path-to-stretch-workspace/install/setup.bash"
```

### Install camera detection

Run the installer with the options for your robot. Camera video is included with the base setup. Basic face detection needs OpenCV, Face ID uses YuNet and SFace, and the two object models need local weights.

```bash
# YuNet face detection only
bash setup-robot.sh --face-presence

# Face ID and calibrated stereo
bash setup-robot.sh --face-id
```

For all camera detection features, copy your v5.2 bundle to `~/RoboticsFall2026_Model_v5.2_github` with the files below. If you use SSH to copy files, run `scp -r /path/to/RoboticsFall2026_Model_v5.2_github ROBOT_USER@ROBOT_HOST:~/` from the computer with the files.

```text
RoboticsFall2026_Model_v5.2_github/
├── config.json
├── prompts.json
└── models/
    ├── gun_knife_yolo11n.pt
    └── mobileclip2_s0.safetensors
```

```bash
bash setup-robot.sh --face-id --general-models --audio \
  --weapon-bundle "$HOME/RoboticsFall2026_Model_v5.2_github"
```

For people, objects, face detection, and audio, run `bash setup-robot.sh --general-models --face-id --audio`. The installer checks the model hashes. General detection uses YOLO11s at 640 pixels, face detection uses YuNet, and face matching uses SFace. Re-run the installer with the desired options to upgrade an existing model configuration. To use your own trusted models with other classes, replace `--general-models` with `--object-model /path/to/primary.onnx --extra-object-model /path/to/secondary.pt`. Face detection, general objects, and weapon review run in separate latest-frame workers. The detection panel reports each worker's processing time. [YOLO11 model documentation](https://docs.ultralytics.com/models/yolo11/). Pass all the detection options you want to use together when changing the selection. Running `bash setup-robot.sh` with no options keeps your saved vision configuration. The launcher reads it automatically. The [YuNet license](https://github.com/opencv/opencv_zoo/blob/main/models/face_detection_yunet/LICENSE) and [SFace license](https://github.com/opencv/opencv_zoo/blob/main/models/face_recognition_sface/LICENSE) apply to the downloaded models.

### Launch on Stretch

From `~/robotics-dashboard2/dashboard2`, check the body server and start the dashboard. If the status check reports it stopped, run `stretch_body_server --launch` before starting Dashboard 2. Stop active motion modes in Dashboard 1 and any standalone driver first.

```bash
stretch_body_server --status
bash dashboard/start-dashboard.sh
```

Open [Dashboard 2](http://127.0.0.1:5185/) on Stretch. The Navigation API is `http://127.0.0.1:8081` and rosbridge uses port `9092`. Use a second terminal in the same folder for the commands below. Run `python3 dashboard/stretchctl.py --help` for the full CLI.

### Check ROS on the robot

Run these from the Dashboard 2 folder if setup reports missing ROS tools or to check the launch files before commissioning.

```bash
source /opt/ros/jazzy/setup.bash
source "${STRETCH_ROS_SETUP:-$HOME/ament_ws/install/setup.bash}"
ros2 launch stretch_nav2 offline_mapping.launch.py --show-args
ros2 launch stretch_nav2 navigation_mppi.launch.py --show-args
ros2 launch stretch_nav2 navigation_mppi_nav2_filters.launch.py --show-args
ros2 launch "$PWD/deprecated/stretch4_nav_webapp/stretch4_nav_webapp/config/auto_mapping.launch.py" --show-args
ros2 interface show nav2_msgs/action/NavigateToPose
ros2 pkg prefix slam_toolbox
ros2 pkg prefix nav2_collision_monitor
```

## Start and map

From the repository root, run:

```bash
bash dashboard/start-dashboard.sh
```

1. Open [the dashboard](http://127.0.0.1:5185/) in the browser on Stretch. Open **Home → Connect Robot → Navigation** and use **http://127.0.0.1:8081**. Continue through **Connect** and wait for **Robot connected**. If the browser has a saved workspace, you can also set that address under **Settings → Robot · Navigation**.
2. For a new room, choose **Create New Map**, name it and complete preflight. Start mapping and check that the live map updates. With the area clear and the physical Runstop accessible, use the gamepad to map the room. Choose **Save map → Stop mapping**.
3. Use **Load Existing Map** to open the saved room. In **Control → Navigation setup**, choose the filters for your map, start Navigation and set the robot's pose. Confirm the map and LiDAR overlay agree with the room before requesting a goal.
4. Stop the active mode from the dashboard before shutting it down. Press **Ctrl+C** in the launcher terminal to stop the web processes.

Nav2 drives **Set goal**, checkpoint routes, and **Auto Map** through the Stretch ROS driver. The controller and its USB dongle can be unplugged for these modes. Save and stop Manual Mapping before switching to Navigation. If you started a separate gamepad teleoperation program, stop it in its terminal before starting an automated mode. The dashboard blocks starting its gamepad service during Navigation or Auto Map and cancels active automated movement if the gamepad teleoperation program appears.

### Open maps made in Dashboard 1

Both dashboards use the same saved-map format and default robot library at `$HELLO_FLEET_PATH/maps` (or `~/stretch_user/maps` if that variable is unset). In Dashboard 2, choose **Load Existing Map**. If your earlier dashboard used a separate library, copy the whole named map folder into Dashboard 2's library to keep its checkpoints, rooms, keepouts, and speed zones together. To keep an independent original in Dashboard 1, copy the map under a new folder name before enabling patrol updates on it.

## Terminal connection and manual mapping

The terminal tool uses the same local API and active task as the browser. Run these examples from the Dashboard 2 folder in a second terminal. The dashboard launcher must already be running. Connecting through either interface applies to both.

```bash
python3 dashboard/stretchctl.py robot connect
python3 dashboard/stretchctl.py robot readiness
python3 dashboard/stretchctl.py mode status
python3 dashboard/stretchctl.py map list
```

For a manual map, start the mapping mode, drive with the gamepad, and save a new map. The saved name appears in **Load Existing Map**.

```bash
python3 dashboard/stretchctl.py mode manual-map
python3 dashboard/stretchctl.py map save one-room-manual
python3 dashboard/stretchctl.py mode stop
python3 dashboard/stretchctl.py map list
```

## Timed Auto Map

Choose **Create New Map → Auto Map** for timed exploration. Home and stow the robot, release Runstop, and stop previous gamepad and Teleoperation processes. Choose a new map name, a duration, and an exploration rectangle in the live SLAM `map` frame. At a fresh SLAM start, measure and enter limits relative to the robot's starting position and heading. Both the starting point and allowed route need clearance from the bounds and any keepouts. Keepout rectangles entered for this run use the same frame. Existing saved maps can have different origins.

```bash
python3 dashboard/stretchctl.py robot home
python3 dashboard/stretchctl.py robot stow
python3 dashboard/stretchctl.py auto start one-room-test --minutes 3 --bounds -1 -1 3 3 --keepout 2 1.8 3 3
python3 dashboard/stretchctl.py auto status
python3 dashboard/stretchctl.py auto watch
python3 dashboard/stretchctl.py auto pause 1
python3 dashboard/stretchctl.py auto resume
python3 dashboard/stretchctl.py auto stop
python3 dashboard/stretchctl.py auto retry-save
```

Run Home and Stow only as needed, and allow each to finish before proceeding. Pause freezes active time and requests Nav2 cancellation. When the pause ends, select **Resume** or run the terminal command to allow motion. **Stop & Save** keeps a partial map. If saving fails, the existing SLAM session stays available for **Retry save**. Use `auto discard` only to abandon an unsaved session. Ctrl+C exits the terminal status watcher. Use `auto stop` or the dashboard to stop the robot's session.

### Scan with the arm during Auto Map

On the Auto Map form, enable **Scan with the wrist camera at stops**, or add `--arm-scan` when starting from the terminal.

```bash
python3 dashboard/stretchctl.py auto start one-room-scan --minutes 3 --bounds -1 -1 3 3 --arm-scan
```

The base stops for each sweep. With clear LiDAR, current joint telemetry, and the arm retracted, Stretch takes wrist-camera snapshots using small wrist yaw and lift motions. It returns to the initial arm pose before Nav2 drives. **Stop & Save** stores the JPEGs in `arm-scan/` inside the saved map folder. LiDAR still builds the occupancy grid. Use the Auto Map status to see the scan and image count.

## Draw a repeating patrol

Open **Control → Navigation setup → Draw patrol → Draw waypoints**. Click each waypoint in order, or drag from a waypoint to set its final heading. The line shows waypoint order. Save the route, choose the lap count, and start after localization. Nav2 plans each leg using the active keepouts, speed layers, and live obstacle data. A lap limit of 10 and a total of 50 waypoint visits apply. Use **Cancel motion** or **Cancel route** to stop the run.

```bash
python3 dashboard/stretchctl.py route drawn one-room-test
python3 dashboard/stretchctl.py route start-drawn one-room-test --laps 2
python3 dashboard/stretchctl.py route watch
python3 dashboard/stretchctl.py route cancel
```

### Schedule a drawn patrol

Save the waypoints and localize Stretch. Select **Loop until cancelled** for continuous rounds, or enter **Start at** for the next occurrence in the time zone shown. Select **Repeat daily** for a finite patrol at that time each day. The waypoint limit applies to each round. Keep the Navigation service running and ready. Cancel, Runstop, a mode change, a failure, or a service restart ends the schedule. Use **Cancel motion** to disarm a pending start.

```bash
python3 dashboard/stretchctl.py route start-drawn one-room-test --start-at 09:00 --zone America/New_York --daily
python3 dashboard/stretchctl.py route status
python3 dashboard/stretchctl.py route cancel
python3 dashboard/stretchctl.py route start-drawn one-room-test --loop
```

### Keep the saved LiDAR map current

Managed Teleoperate automatically collects LiDAR evidence on the selected saved map while controls are enabled and localization is fresh. Stop or switch out of Teleoperate to finish the session. Two completed sessions or patrols must confirm the same structural change. Both modes display live calibrated object estimates and saved landmarks. People and faces are transient.

Leave **Update saved LiDAR map** selected on a drawn or saved-location route. Use `--keep-map` with either terminal route command to opt out. Dashboard 2 takes LiDAR samples in the existing map frame during the patrol and commits changes after a successfully completed route. A structural change must be seen repeatedly from different positions on at least two completed patrol runs. Multiple laps count as one run. Contradictory readings, isolated returns in open floor, and failed or cancelled routes are excluded. The original map geometry and annotations stay aligned. Dashboard 2 keeps the original occupancy image from before the first patrol update as `map.before-patrol.pgm`.

Nav2 uses the live LiDAR costmaps for immediate obstacle avoidance. After a patrol saves an occupancy revision, stop and restart Navigation to load it. Calibrated stereo landmarks continue to appear as a separate visual layer.

## Set checkpoints and run a patrol route

1. Open **Load Existing Map** and choose the map. In **Control → Navigation setup**, enable any keepout or speed layers you need and select **Start navigation**. Use **Set pose** on the map to enter Stretch's actual location and heading. Confirm the scan lines up with mapped walls.
2. Under **Places**, select **＋ Place on map**. Click where Stretch should stop and drag in the direction it should face there. Enter a name and select **Save**. **＋ Robot's spot** saves the robot's current pose if you have already driven it to the checkpoint. Repeat for each checkpoint.
3. Open **Saved-location route**, select each saved place and click **Add stop**. Use the arrow buttons to change the order. Click **Start route** and watch the current stop and results. Click **Cancel route** to stop.
4. The route ends at the last checkpoint. To finish where you started, add the first checkpoint again at the end. Use intermediate checkpoints at doorways or intersections to specify which areas the route should visit. The saved locations remain with the map. You can rerun the same order with the same terminal command.

Nav2 computes the path between checkpoints from the occupancy map and enabled keepout layer. To mark an area off-limits, draw it in **Edit Map → Keepout**, save the layer, and enable it when starting Navigation. Nav2 uses live LiDAR for local obstacle avoidance and replans around a newly blocked path when it finds a safe alternative. Use **Layers → Planned path**, **Global costmap**, and **Local costmap** to see what Nav2 is using. A blocked checkpoint can end the route, and the dashboard reports which stop failed. This behavior passed the Jazzy simulation. Verify it in a clear, supervised area on the physical Stretch before relying on it for a patrol.

To set a checkpoint from the terminal, use `map checkpoint-add` with coordinates in the saved map frame and heading in radians. To drive the route, localize Stretch and copy the checkpoint IDs from `map locations`. Replace the examples below with the actual map, poses, and IDs. With the optional supervisor, select **Patrol** and choose **Enable controls** first, then use the route commands against the same running Navigation API.

```bash
python3 dashboard/stretchctl.py mode navigate one-room-test --keepout --speed
python3 dashboard/stretchctl.py goal initial-pose 0 0 --yaw 0
python3 dashboard/stretchctl.py map checkpoint-add one-room-test "Door" 1.2 0.4 --yaw 1.57
python3 dashboard/stretchctl.py map locations one-room-test
python3 dashboard/stretchctl.py route start one-room-test FIRST_LOCATION_ID SECOND_LOCATION_ID
python3 dashboard/stretchctl.py route status
python3 dashboard/stretchctl.py route watch
python3 dashboard/stretchctl.py route cancel
```

## Adjust automated driving clearance

Open **Automated driving clearance** in Navigation or on the Auto Map setup screen. Select **Use custom clearance**, enter the requested distance from the edge of Stretch to a person and to another robot, and save. Enter values from 0.10 to 2.00 meters. Use the settings between automated jobs. A saved profile applies to the next single goal, ordered route, or Auto Map run and survives a dashboard restart.

```bash
python3 dashboard/stretchctl.py clearance show
python3 dashboard/stretchctl.py clearance set --person 0.75 --robot 0.60
python3 dashboard/stretchctl.py clearance reset
```

The example uses the class lab's 0.75 m person clearance. LiDAR uses the larger of the two requests for all visible obstacles. In this example it uses 0.75 m. This can limit movement through narrow doors and corridors. Nav2 increases planning costs near obstacles. If filtered LiDAR reports a smaller gap than the requested distance plus a braking margin, the dashboard cancels the goal or pauses Auto Map, then checks that the robot stopped. Camera detections and face-presence settings stay informative. The installed Nav2 settings are the default. The terminal reset restores them for subsequent automated driving.

### Single goals and stopped-goal results

```bash
python3 dashboard/stretchctl.py goal send 0.8 0.0 --yaw 0
python3 dashboard/stretchctl.py goal watch GOAL_ID_FROM_SEND
python3 dashboard/stretchctl.py goal cancel
```

Use the `--keepout` and `--speed` flags for the layers you intend to enforce. The example coordinates must describe the actual initial pose and a clear, reachable destination on the selected map. Once an unreachable route stop fails, the dashboard shows its saved location name and the submitted action's result. A readiness rejection returns HTTP 409, and a single goal declined by Nav2 returns HTTP 422 with `action_rejected`. An accepted goal returns a Nav2 UUID. Its result preserves the numeric ROS action status, Nav2 error fields when available, and the odometry stop check. The robot log contains the same result.

The dashboard uses the Nav2 stack's progress checker and recovery tree. While translation remains necessary, 18 seconds without 10 cm of positional progress requests cancellation. Each goal has a 120-second limit, and the backend checks current filtered LiDAR, localization and odometry while driving. Cancellation waits up to three seconds for a terminal action response plus two seconds for stopped odometry. If the stop cannot be confirmed, the dashboard requests Runstop and blocks another motion request. Use the physical Runstop if needed.

## Live camera views

With Navigation or Mapping active, select **Camera** in **Live Camera** or in the map viewer. The default camera launcher starts the left, center, and right head feeds and both gripper feeds. Select an individual camera or **All cameras**. The grid requests frames at a reduced rate. Minimizing the panel releases the browser's video subscriptions. **Stop cameras** shuts down the camera processes, including streams used for detection.

In Patrol or managed Teleoperate, open **Control → Alerts → Camera detections**, select the camera sources and click **Start detection**. Leave **Show detection overlay** on for green boxes. Popups group sightings by label and camera. Select **Head stereo pair** for map estimates where calibrated depth and localization are available. Each tile draws boxes, labels, and weapon or barred-face highlights from its own feed. **Alerts** lists current weapon and room-policy alerts. With `STRETCH_HEAD_STEREO=1`, choose **Calibrated head stereo** to view the rectified feed used for room placement. Its detections use those image coordinates, so they appear on the calibrated view.

The WebRTC Teleoperate view can show its head and gripper tracks side by side with **All cameras**. Use **Head camera angle** to select Left, Center, or Right for the WebRTC head track. Use the Navigation camera panel for simultaneous individual head and gripper feeds.

```bash
python3 dashboard/stretchctl.py camera start
python3 dashboard/stretchctl.py camera status
ros2 topic list -t
python3 dashboard/stretchctl.py camera stop
```

## Optional passive detections

Follow [Install camera detection](#install-camera-detection) above. A COCO-trained object model can report people, chairs, laptops, bottles, and its other trained classes. The dashboard runs the configured object model on the selected feeds.

`STRETCH_HEAD_STEREO=1` adds calibrated rectified pairs to the regular head and gripper streams. With mapping or navigation active, start the camera using the camera panel or the terminal, then choose sources under **Camera detections**. The live view and detection sources are independent.

```bash
python3 dashboard/stretchctl.py camera start
ros2 topic list -t
ros2 topic hz /cameras_head/stereo/left/image_rect
python3 dashboard/stretchctl.py detect start --source head_stereo
python3 dashboard/stretchctl.py detect status
python3 dashboard/stretchctl.py detect watch
python3 dashboard/stretchctl.py detect stop
python3 dashboard/stretchctl.py camera stop
```

For **Edit Map → Rooms**, add a room, draw with Polygon or paint with Brush, and save the layer. Use **Split room** and click two points across the selected room, then rename its new half and save the room layer. The face-presence switch is saved with the room. It can also be read and changed from the terminal.

```bash
python3 dashboard/stretchctl.py map rooms one-room-test
python3 dashboard/stretchctl.py map room-detection one-room-test 1 on
```

Face-presence hits inside assigned disabled rooms are suppressed. Unknown or ambiguous assignment shows **Zone unknown**. The right camera provides a 2D result. The stereo pair adds time-aligned depth and map-frame projection when correspondence and camera transforms are valid. Detections expire and never drive Stretch.

### Face ID and room access review

Open the dashboard on Stretch, connect, then start Navigation on a saved map. Use **Camera detections → Face enrollment** with one consenting person. Choose a JPEG or PNG, or select an active detection camera and click **Capture a frame**. Check the preview, enter the person's label, and confirm consent before enrolling. Stop Navigation and open **Edit Map → Rooms**. Select the room, open **Face access**, choose **Allow selected faces** or **Bar selected faces**, select enrollments, and save. Restart Navigation, localize Stretch, select **Head stereo pair** and **Identify enrolled faces**, then start detection. Use the **Alerts** card to review barred matches or unverified access. The room and face must both be reliably assigned for an allowed or barred label. An unmatched face in a known policy room needs review.

```bash
python3 dashboard/stretchctl.py faces enroll LabMember /absolute/path/to/consenting-photo.jpg --consent
python3 dashboard/stretchctl.py faces list
python3 dashboard/stretchctl.py map room-access one-room-test 1 allow_list --identity FACE_ID
python3 dashboard/stretchctl.py camera start
python3 dashboard/stretchctl.py detect start --source head_stereo --face-id
python3 dashboard/stretchctl.py detect watch
python3 dashboard/stretchctl.py detect stop
python3 dashboard/stretchctl.py faces remove FACE_ID
```

Face ID stores labels and face embeddings locally in `.dashboard-private/faces.json` under the robot's map library. Enrollment photos are processed in memory. The browser and CLI accept enrollment on the robot's loopback API. Room access labels are for operator review. Face similarity does not establish liveness.

### Multi-camera weapon review

With the supplied v5.2 bundle installed, open the camera panel or start the cameras from the terminal. In **Camera detections**, select the available head cameras and **Review possible weapons**. To identify enrolled faces in the same scan, also enable Face ID and select the stereo source. For the terminal command below, add `--face-id --source head_stereo`.

```bash
python3 dashboard/stretchctl.py camera start
python3 dashboard/stretchctl.py detect start --weapon-alerts \
  --source left_head --source center_head --source right_head \
  --source left_gripper --source right_gripper
python3 dashboard/stretchctl.py detect status
python3 dashboard/stretchctl.py detect watch
python3 dashboard/stretchctl.py detect stop
```

The supplied weapon model reviews gun and knife candidates. Each alert names its source. A candidate must pass the crop verifier and appear in two successive, overlapping observations from that camera. The worker checks selected feeds in rotation, with more feeds and models increasing the interval between checks on each camera. The **Alerts** card shows current weapon and room policy alerts. The **Camera detections** panel lists ordinary object and person observations. Use the calibrated head stereo source for room placement. To see the alert format with sample data, open the local demo's **Control** page and click **Preview alerts**.

## Field checks from the robot

The hardware screenshot shows action status 6, Nav2 error 102, and an odometry-confirmed stop. Error 102 is `FollowPath.TF_ERROR` in Jazzy. Dashboard 2 reports the controller and costmap warnings, the latest transforms it can see, and the same stop result. If NavigateToPose aborts with FollowPath still active, Dashboard 2 cancels the controller action before checking odometry. See the underlying controller log to identify the missing frame or timestamp. [Nav2 Jazzy FollowPath](https://raw.githubusercontent.com/ros-navigation/navigation2/jazzy/nav2_msgs/action/FollowPath.action)

```bash
python3 dashboard/stretchctl.py goal status 22f61e5c566544cfb5481a2a3f1c0882
grep -Ein 'transform|extrapolat|controller_server|costmap' /tmp/stretch4_nav_webapp_mode_navigation.log
ros2 param get /local_costmap/local_costmap global_frame
ros2 run tf2_ros tf2_echo map base_link
ros2 run tf2_ros tf2_echo wheel_odom base_link
```

Goal status is available for recent goals in the running backend. Substitute the local costmap frame reported by the robot if it uses another name. Run these checks in a sourced Jazzy terminal. The checked navigation settings and simulation results are in [the verification notes](dashboard/IMPLEMENTATION.md).

If the head views fail while the wrist cameras work, inspect the head launcher log and measure the source directly. When the standard all-head launch exits or no right-head frames arrive, the dashboard retries the right head camera alone. `STRETCH_HEAD_CAMERAS=right` uses that compatible profile directly. Restart the dashboard to change profiles. The single compressed view requests up to about 15 fps and the grid up to 8 fps per stream. Actual video rates depend on the publisher, browser, and transport.

```bash
python3 dashboard/stretchctl.py camera status
ros2 topic list -t | grep -E 'cameras_(head|gripper)'
ros2 topic hz /cameras_head/right/image_raw/compressed
tail -n 80 /tmp/stretch4_nav_webapp_camera.log
```

## Physical commissioning sequence

1. Create a manual map with a new name, toggle **Laser scan**, save, stop and reload. Preserve this baseline map for comparison.
2. On the saved baseline map, test a short straight goal and one that must turn before translating. If it turns without driving, save the goal UUID, request time, action status, error text/code and odometry stop confirmation. The backend log and mode log are usually under `/tmp/stretch4_nav_webapp_mode_navigation.log` for the launch and the launcher terminal for the API.
3. In a clear area, supervise one-room Auto Map with conservative bounds. Pause and verify the robot stops, the grid stays live and the active timer freezes. Wait for pause expiry, explicitly resume, then **Stop & Save**. Reload the saved map.
4. Check a mapped obstacle, an introduced obstacle with a clear alternate route, a fully blocked destination and an explicit cancel. In separate terminals, check **both** costmap sources and scan freshness. Watch the actual plan and odometry along with the action result.
5. Start a two-stop saved route. Repeat with an unreachable second stop and confirm the route stops there. With a consenting volunteer, check detection at a room boundary and across a doorway, and compare latency and host load with mapping active.

```bash
ros2 topic hz /scan_filtered
ros2 param get /global_costmap/global_costmap obstacle_layer.scan.topic
ros2 param get /global_costmap/global_costmap obstacle_layer.scan.marking
ros2 param get /global_costmap/global_costmap obstacle_layer.scan.clearing
ros2 param get /local_costmap/local_costmap voxel_layer.scan.topic
ros2 param get /local_costmap/local_costmap voxel_layer.scan.marking
ros2 param get /local_costmap/local_costmap voxel_layer.scan.clearing
ros2 param get /bt_navigator default_nav_to_pose_bt_xml
ros2 topic info -v /cmd_vel
ros2 topic echo /wheel_odom --field twist.twist
```

If the installed tree uses different plugin names, obtain them from the costmap `plugins` parameters. Check the active tree and `/plan`, then watch the local and global maps mark and clear the test obstruction. If a plan exists but translation fails, compare `/cmd_vel_nav`, filtered `/cmd_vel`, and wheel odometry. Compare the results with the [Set goal simulation record](dashboard/IMPLEMENTATION.md#set-goal-regression).

## Add Teleoperate / Patrol

Dashboard 2 automatically uses the installed `stretch-monitor-teleop.service`. The managed service from `main` opens the operator connection at `https://localhost:8443` when you select **Teleoperate**. Use **Enable controls** after the live camera connects and the area is clear.

The optional Teleoperate / Patrol switch also needs the [upstream Teleoperation dependencies and HTTPS setup](deprecated/stretch4_web_teleop/README.md#setup--installation). Make sure the robot browser trusts the Teleoperation certificate. Then run the following from the Dashboard 2 folder to create the supervisor's local systemd unit.

```bash
teleop_dir="$PWD/deprecated/stretch4_web_teleop"
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/stretch-monitor-teleop.service" <<EOF
[Unit]
Description=Stretch Monitoring Teleoperation

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory="$teleop_dir"
ExecStart=/usr/bin/bash "$teleop_dir/launch_interface.sh" --local
Environment=PM2_HOME=%h/.pm2-stretch-monitor
KillMode=control-group
KillSignal=SIGINT
Restart=no
TimeoutStartSec=85
TimeoutStopSec=45
EOF
systemctl --user daemon-reload
```

Leave the unit inactive so Dashboard 2 can start it. Stop any standalone Teleoperation or Navigation driver before starting the supervisor.

```bash
bash dashboard/start-dashboard.sh --teleop-unit stretch-monitor-teleop.service
```

In **Settings → Robot · Navigation**, keep the Navigation service at **http://127.0.0.1:8081** and set **Teleoperation HTTPS address** to the trusted origin, usually **https://localhost** on Stretch. In **Control**, choose **Teleoperate → Connect operator** to check video. To check Patrol, load the actual room map, switch to **Patrol** and confirm localization under **Navigation setup**.

Keep driving locked until you have commissioned both handoffs, confirmed the physical Runstop, and measured the robot's stop behavior when the link or odometry drops. The dashboard checks state and sends zero on release while connected. Safe stopping after a lost link depends on the installed driver.

## Experimental automatic pickup

Open [the pickup replay](dashboard/pickup-viewer/index.html) from the local checkout in a browser. The three recorded trials work offline. To regenerate them after installing MuJoCo, run `~/.venvs/stretch-pickup/bin/python dashboard/pickup-viewer/record.py`.

From the dashboard2 folder run the bench simulation in its own environment, separate from ROS.

```bash
python3 -m venv ~/.venvs/stretch-pickup
~/.venvs/stretch-pickup/bin/python -m pip install mujoco==3.3.7
~/.venvs/stretch-pickup/bin/python dashboard/stretchctl.py pickup simulate --offset-mm 15 --mass-g 40
```

The simulation uses the known pose of a cylindrical cup and a simplified parallel gripper. It approaches, lowers, closes, checks both contacts, lifts 30 mm and checks for slip during a one-second hold. Try `--mass-g 400` or `--offset-mm 60` for expected failure cases. These are simulation parameters only. No physical motion commands are available in this prototype.

For a separate read-only alignment test with the dashboard running and general detection installed, place a single empty cup in the gripper camera view.

```bash
python3 dashboard/stretchctl.py camera start
python3 dashboard/stretchctl.py detect start --source left_gripper
python3 dashboard/stretchctl.py pickup check --source left_gripper
```

The check looks for three distinct recent frames with a stable cup near image center. This cannot establish depth or physical reachability. Physical pickup still uses manual Precision pickup.

## Teleoperation controls, soundboard, and assistant

Open **Control → Teleoperation → Control mode**. Basic arrows use forward/reverse translation and in-place yaw. **Advanced** adds lateral translation (strafing), vertical lift, telescoping arm extension and retraction, wrist yaw, pitch and roll, and gripper control. The base uses robot-relative axes. Forward is +X, left is +Y, and positive yaw turns counterclockwise. For **Stretch 4 gamepad (joint space)**, see the [LT controls](#stretch-4-gamepad). For the original **Browser gamepad** mode, pair a standard USB or Bluetooth controller with the computer running the dashboard. Hold its right trigger, use the left stick for translation, and use the right stick for yaw. With the left bumper also held, the left stick changes lift and arm extension, and the right stick changes wrist yaw and pitch. The factory gamepad plugs into Stretch and runs through its native teleoperation workflow.

The managed Web Teleoperation service from `main` uses the trusted `https://localhost:8443` endpoint. If the standalone or supervisor-managed service uses port 443, use `https://localhost` instead. The driver timeout must be commissioned before enabling live dashboard motion. Clear the work area before testing arm or wrist travel.

Select **Precision pickup** for smaller hold-to-move arm, lift, wrist and finger controls. Use the gripper view to align the fingers, close around a lightweight object, and raise it. Release the button to stop. The controls require fresh gripper video.

Use **Robot tools → Soundboard** for manual clips. For speaker announcements, run the installer with `--audio` and open **Local assistant and announcements**. Typing and playing an announcement works independently of the language model. Setup starts Ollama and downloads the missing model named in `dashboard/chat-model.txt`. Startup retries in the background. A cached tag is reused. To refresh an existing tag manually, run `ollama pull qwen2.5:1.5b`. Set `STRETCH_CHAT_MODEL` to a different tagged local model or `off` in the environment of setup, Git and the dashboard service to override the default consistently.

```bash
bash setup-robot.sh --audio
curl -fsS http://127.0.0.1:11434/api/tags
bash dashboard/start-dashboard.sh
```

Use the usual `--teleop-unit` argument if running the motion supervisor. Choose **Summarize status** for a local report that works without Ollama. Questions to the local model include a fresh snapshot of dashboard state, navigation results and estimated labels by camera. Photos and face identities are excluded. The model has no motion controls. You can copy the reply into the announcement field and edit it before playing it on Stretch. Camera alerts, motion, and announcements are independent. [Ollama Linux installation](https://ollama.com/download/linux) · [Qwen 2.5 1.5B model](https://ollama.com/library/qwen2.5:1.5b)

### Stanley Quips

Open **Control → Robot tools → Soundboard → Presentation** to play Stanley’s introduction or browse the other clip categories. Install the audio tools with `bash setup-robot.sh --audio` if `ffplay` is missing. Presentation and incident clips play manually.

Open **Quip Mode** under **Robot status** to set the approximate interval between attempts and minimum distance from wheel odometry. Auto quips run on Stretch during Dashboard 2’s drawn patrols and saved-location routes, including when the browser is closed. They pause when a route ends or Runstop engages. Enable **Ask for space** and start calibrated stereo person detection to hear a courtesy clip when a person repeatedly appears on the near section of the planned path while Stretch is stationary. The prompt requires at least 4.5 seconds of evidence and has a 45-second cooldown. Manual soundboard clips take priority. Restarting the dashboard restores the defaults and turns automatic speech off.

Add recordings to `dashboard/Stanley_quips/` and register them in `dashboard/stanley-clips.json`. `dashboard/quip-policy.js` controls timing, selection weights, event categories, and repeat avoidance.

### Command console

Open **Control → Robot tools → Command console** and enter `help`. This panel uses the same Dashboard API as `stretchctl.py`. It accepts dashboard commands such as `robot readiness`, `goal status UUID`, `route start-drawn`, and `auto start lab-extension 3 -1 -1 3 3`. Enter surveyed exploration bounds before starting Auto Map. It can drive into reachable unknown space inside those bounds and save the resulting occupancy map. Use Advanced Teleoperation for operator-controlled arm positioning.

## Stop the stack

Finish or cancel the active route. Use **Stop & Save** to close Auto Map, and stop optional detection before shutting down the camera. Then stop Navigation or manual mapping. If the Monitoring supervisor owns a motion mode, stop it from the Monitoring panel.

```bash
python3 dashboard/stretchctl.py detect stop
python3 dashboard/stretchctl.py camera stop
python3 dashboard/stretchctl.py mode stop
```

Press **Ctrl+C** in the launcher terminal to stop the dashboard and its backend.

[Local demo and development](dashboard/README.md) · [Implementation and verification](dashboard/IMPLEMENTATION.md)

## Chat in the terminal or switch the dashboard model

After setup on Stretch, use the robot terminal. Exit a chat with `/bye`.

```bash
export PATH="$HOME/.local/bin:$PATH"
ollama list
ollama run qwen2.5:1.5b
```

To try another [local model](https://ollama.com/library), run `ollama run llama3.2:3b`. To keep this choice for the dashboard service, park Stretch and finish any active tasks. Run the following.

```bash
ollama pull llama3.2:3b
systemctl --user edit stretch-project-dashboard2.service
```

Add these lines above the editor's cutoff, then save and exit.

```ini
[Service]
Environment="STRETCH_CHAT_MODEL=llama3.2:3b"
```

Run `systemctl --user restart stretch-project-dashboard2.service`, refresh the page and open **Control → Robot tools → Local assistant**. To switch back, remove that override and restart the service. For a manual launch with the service stopped, run `STRETCH_CHAT_MODEL=llama3.2:3b bash dashboard/start-dashboard.sh` from the dashboard2 directory.
