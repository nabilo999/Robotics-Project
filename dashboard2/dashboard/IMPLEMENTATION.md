# Stretch 4 navigation and mapping implementation

The starting point is the handoff's expanded snapshot at `911b35a`. The working copy has the changed dashboard and Navigation package under `Robotics-Project`. The source snapshot has no Git history. The original handoff's `course/robotics-fall2026.zip` has SHA-256 `79b854e4854a1d742820cfebae64b25d8def1eac057f01342a52c6ea4eeb8e0f`.

## Runtime and data

| Area | Implementation and interfaces |
| --- | --- |
| Manual mapping | `MappingPage.jsx` retains the gamepad preflight and the original `offline_mapping.launch.py`, the live `/map` and LiDAR toggle. Manual and autonomous saving use the existing `save_map_from_slam` and `/map_saver/save_map`. `map.yaml` and `map.pgm` still open from the same map library. |
| Single goals and routes | `automation.py` owns one job. `automation_ros.py` sends `/navigate_to_pose`, polls planner, controller and navigator lifecycle state, and records each goal's real UUID and action result. Route stops use `locations.json` for the active map and are sent in sequence after a successful stop. Older locations with absent IDs get a `legacy-N` selector based on the file order. |
| Navigation safety | Stored-map navigation runs the existing Stretch MPPI launch and optional filters, retaining its footprint and the stock progress checker and recovery tree. Active jobs require recent `/scan_filtered`, `/wheel_odom`, map-to-base TF, both costmaps, and `/is_runstopped`. A goal always has a time limit, and a goal that still needs translation has a separate positional-progress limit. Cancellation waits for the action result and fresh stopped odometry. An unconfirmed result requests `/runstop_the_robot` and locks further motion. Navigation and Auto Map use the ROS driver with the controller disconnected. The API blocks controller teleoperation during automated modes and the motion supervisor stops an active task if the gamepad process appears. |
| Optional driving clearance | `GET/PUT/DELETE /api/navigation/clearance`, the dashboard's **Automated driving clearance** panel, and `stretchctl.py clearance` share a robot-side profile saved as `.dashboard-clearance.json` in the map library. Enabled profiles increase the inflation preference in both costmaps and compare current filtered LiDAR range against the published footprint radius, the larger requested gap, and a braking margin. The guard uses the existing goal cancellation and stop-confirmation path and also gates Auto Map velocity. The initial person value comes from `week09_planning_navigation/assets/scenarios/people.json`. |
| Auto Map | `config/auto_mapping.launch.py` includes the vendor's offline mapping launch once, adds the vendor footprint and standalone Nav2 servers, and uses the installed Stretch MPPI YAMLs plus `auto_mapping.yaml`. It runs SLAM Toolbox and the existing map saver without starting AMCL or a second driver. `exploration.py` selects free approaches near unknown cells and checks operator bounds, keepouts and retry history. It validates candidates through `/compute_path_to_pose`, then uses the same goal client and monitoring as routes. Six nearby unplannable candidates defer to the operator if other candidates remain. |
| Auto Map bounds and time | A temporary trinary Nav2 mask covers the permitted rectangle and any exclusion rectangles in the live SLAM frame. Both costmaps subscribe to `/auto_keepout_info` and `/auto_keepout_mask`. The collision monitor sends to `/dashboard/auto_cmd_vel`. A robot-side lease gates forwarding to `/cmd_vel` and falls to zero within 0.8 seconds without renewal while the process is alive. The driver timeout covers process exit. Pause, previous misses, and elapsed active time live on the backend. Reconnect reads the job. Restart begins idle. Existing keepouts and speed filters are retained in saved-map navigation. Auto Map uses the bounds and keepouts entered for its live map origin. |
| Rooms | `SemanticRegionBar.jsx`, `MapLayerEditor.jsx` and `splitRoom.js` keep the brush, shape editor and raster undo. The split line partitions pixels of the selected room and assigns a new ID to one side. `semantic.json` stores the room ID, label, color and optional `detection_enabled`. Legacy files default to disabled. The existing semantic raster and its transformations keep geometry registered through save, crop, rotation and transform undo. |
| Perception | `perception.py` uses isolated CPU work at up to 2 Hz. Direct head streams read `/cameras_head/{left,center,right}/image_raw/compressed`. `head_stereo` uses the pair under `/cameras_head/stereo/{left,right}` with timed `image_rect` and `camera_info`. It estimates range only where disparity is consistent, projects with the left camera's optical frame and image timestamp, and uses the observed map point to look up the room. Boundary ambiguity, unreliable depth and missing transform produce **Zone unknown**. The dashboard expires old observations after 2.5 seconds. |
| Entry points | `MotionTasks.jsx` and `PerceptionControls.jsx` use the same API as `stretchctl.py`. `GET /api/automation` and `GET /api/navigation/goals/{id}` provide current state and per-goal results. Start endpoints are `/api/mapping/auto/start`, `/api/navigation/route`, `/api/navigation/goal` and `/api/perception/start`. The optional supervisor continues to guard mode ownership and allows routes when Patrol is ready. |

The vendor Jazzy source checked was [hello-robot/stretch4_ros2 at beaf1d1](https://github.com/hello-robot/stretch4_ros2/tree/beaf1d1796c18d2d41a20614ec5af046bd014e11). Confirm the actual installed version and active parameters on Stretch. See the [Jazzy NavigateToPose action](https://api.nav2.org/actions/jazzy/navigatetopose.html) and [Nav2's default replanning tree](https://docs.nav2.org/jazzy/getting_started/nav2_behavior_trees/trees/nav_to_pose_recovery/).

## Camera and room security additions

The live panel can show the left, center, and right head feeds and both gripper feeds separately or together. Each visible tile uses its own compressed ROS subscription. The grid requests fewer frames per feed. The WebRTC view supports the head and gripper tracks provided by Teleoperation.

Live detection boxes use the declared camera source, image dimensions, and ROS capture timestamp. The browser rotates the boxes into the same view as the video and drops stale observations. Calibrated stereo uses its own rectified view. The Alerts panel continues to report weapons and room-policy decisions.

The perception worker supports the same five color topics plus the calibrated head stereo pair. It samples recent frames round-robin and reports which source produced each observation. The optional general-object model reports its trained classes, including people when present in the model. Color observations carry their source, and synchronized stereo observations can also carry a map point. Results expire after 2.5 seconds. No detection modifies the active route.

`weapon_detection.py` reuses the supplied v5.2 YOLO11n and MobileCLIP2-S0 weights, model checksum records, prompt categories, and crop preprocessing. The dashboard verifies the candidate class with the text prompt margins and requires a second overlapping verified candidate from the same camera. A toy/background verification or a mismatched class clears the candidate from the alert path. The original detector, references, and capture directories remain in the supplied bundle.

`face_access.py` enrolls local 128-element face embeddings using YuNet and SFace and assigns names only for high, unambiguous matches. Existing room IDs retain optional allow or deny policies in `semantic.json`. The pending review state covers uncertain identity in a known access-controlled room. Enrollment and policy changes use the local API. The Monitoring alerts are operator-facing.

I reviewed **Implement Multi Camera Detection**, **Branch · Implement Multi Camera Detection**, and **Branch · Branch · Implement Multi Camera Detection**, plus the repository's [DetectionModel](https://github.com/nabilo999/Robotics-Project/tree/e1cb1dc0addadff97e1474f9b5591349fd956d14) and [AnomalyDetection](https://github.com/nabilo999/Robotics-Project/tree/57bf783d06c7992c552c1c2333aca188e349a79a) branches. DetectionModel contains the standalone detector, and AnomalyDetection contains the older ROS simulation project. The earlier branch discussion reported comparisons with a separate YOLOv8m bundle. This integration uses the checksummed v5.2 files supplied with this task.

## Course reference

Paths here are relative to the archive's `robotics-fall2026/` directory. The integration reimplements the relevant interfaces for Stretch. The course archive and source functions were used as references.

| Source | Application and check |
| --- | --- |
| `week06_slam_localization/analysis/map_metrics.py` (`read_pgm`, `analyze_pixels`, `quality_score`), `scripts/analyze_map.py`, and `ros2_ws/src/course_slam_tools/launch/{mapping,localization}.launch.py` | Use the archive's analyzer directly when comparing the two physical maps. Its PGM metrics measure known-cell fraction, fragmentation and clipping. The Stretch launch uses its own driver, TF, map saver and SLAM configuration. Map-save and transform tests exercise compatibility with those output files. |
| `week08_vision_perception/evaluation/metrics.py` (`evaluate_rows`, `threshold_sweep`), `evaluation/behavior.py` (`decide`), and `ros2_ws/src/week08_perception/week08_perception/learned_detector.py` (`detections`, `on_image`) | Adapt the per-condition metrics, identical inputs and freshness checks. `tests/benchmark_perception.py` matches same-label bounding boxes and measures misses, false detections, latency, FPS and process CPU. The passive dashboard discards old observations and has no velocity output. |
| `week09_planning_navigation/ros2_ws/src/week09_nav_tools/week09_nav_tools/{plan_probe,navigate_probe}.py` (`PlanProbe.run`, `NavigateProbe.run`, `NavigateProbe.on_odom`, `NavigateProbe.on_scan`), `evaluation/metrics.py` (`path_length`, `summarize_trials`) and `config/human_aware_costmap_fragment.yaml` | Adapt the planning and navigation probes into the Jazzy adapter and the kinematic loopback test. The installed Stretch Nav2 manages trajectories and checks dynamic obstacles. Tests evaluate results on the same goal UUID and compare local/global costmap marks and clearing, path changes, and odometry. |

## Verification

| Environment | Checks |
| --- | --- |
| Windows backend and frontend | 115 backend tests, two supervisor tests, five CLI tests, the room split test and the production build passed. The browser contract switched between individual views and the five-camera grid. The WebRTC smoke test displayed both synthetic tracks and switched to the gripper view. |
| Real Nav2 in an isolated Jazzy container | `tests/jazzy_loopback.py` passed straight and turn-then-drive goals, avoidance of a mapped obstacle, a newly blocked path with an alternate route, marking and clearing in both costmaps, a fully blocked destination, explicit cancel, and a two-stop route with no controller. Injecting a gamepad process conflict cancelled the active goal and confirmed stopped odometry. The base, LiDAR, and gamepad process signal are simulated. |
| Auto Map in the Jazzy container | `tests/auto_mapping_loopback.py` drove a frontier goal with no controller using real Nav2 and the keepout filters, paused with stopped odometry, froze active time, resumed explicitly, then saved through the real Nav2 map saver. The map reopened with the production map loader. The test supplies a simulated exploration grid. |
| Custom clearance in the Jazzy container | A newly introduced obstacle interrupted a single goal with a 0.65 m requested gap and the action confirmed stopped odometry. After resetting the profile, the same stack restored its inflation parameters and completed another goal. With a 0.45 m requested gap, Auto Map paused for a newly introduced obstacle, confirmed stopped odometry, and saved the partial map. |
| Camera subscriptions in Jazzy | `tests/perception_loopback.py` sent synthetic compressed images on the three head and two gripper topics. The production worker attributed all five observations correctly and expired the center observation when its feed stopped. The other four continued updating. |
| Physical Stretch 4 | Manual mapping, the hallway round trip and a Teleoperate handoff passed on hardware. See [handoff](../HANDOFF.md). Continue testing one-room timed mapping and reload, obstacle insertion and clearing, cancellation, and room detection using the commands in the [robot quickstart](../README.md#physical-commissioning-sequence). |

Run the focused tests from the repository root after installing the Navigation package and pytest:

```bash
python -m pytest -q deprecated/stretch4_nav_webapp/stretch4_nav_webapp/tests
cd dashboard
python -m unittest -v test_monitoring
python -m unittest discover -s tests -p test_stretchctl.py
node --test tests/split-room.test.mjs
npm run build
```

With a sourced Jazzy stack and no robot on the selected ROS domains, run the navigation simulations with `ROS_DOMAIN_ID=189 python dashboard/tests/jazzy_loopback.py` and `ROS_DOMAIN_ID=193 python dashboard/tests/auto_mapping_loopback.py`. Each script uses the installed Nav2 package and terminates its own launch at the end. Check the camera subscriptions with `ROS_DOMAIN_ID=194 python dashboard/tests/perception_loopback.py`.

### Physical feedback follow-up

The hardware report recorded action status 6, FollowPath TF error 102, and an odometry-confirmed stop. Dashboard 2 now checks the advertised local costmap frame and includes transform diagnostics in that result. One later Jazzy simulation also showed a navigator abort with FollowPath still moving. Cancellation now covers the owned controller action before verifying stopped odometry. The subsequent isolated Jazzy run passed straight and turning goals, dynamic replanning, cancel and stopped-odometry checks, the blocked destination, the waypoint route, and controller-free Auto Map.

The browser tests use synthetic camera and alert observations. A ROS Jazzy fixture verified attribution and expiry on the five camera topics, plus a JPEG capture for enrollment. The two downloaded YOLO11 models independently found the bus and four people in Ultralytics' sample image in a CPU-only Docker run. The dashboard assistant generated a reply through a real CPU-only Ollama container using Qwen 2.5 0.5B. All five feeds returned after a mode switch and one manual clip played on Stretch. Camera latency, automatic playback and hardware TF failure still need robot checks.

### Patrol occupancy and arm scanning

The patrol mapper aligns timestamped LaserScan returns with the saved map and checks live map geometry before collecting evidence. It keeps a separate change history and replaces the PGM atomically when structure-adjacent returns repeat across two completed patrols. Conflicting clear rays invalidate a candidate. Previously added cells can be removed with repeated clear observations. Original occupied cells are preserved.

Optional Auto Map wrist scanning gates base velocity while the trajectory runs. It verifies a retracted, stationary arm and current clearance, then uses the ROS joint trajectory action for small wrist and lift moves. It confirms the requested poses with joint telemetry before taking images and restores the session's initial position before restarting base motion. Pause cancels the arm action and checks fresh stopped joint telemetry.

Docker Jazzy fixtures exercise timestamped LiDAR and TF, a moving cart, a cancelled patrol, and the saved Dashboard 1 map from `main`. The Auto Map test uses live Nav2, a simulated arm action server and wrist images, and verifies pause, restore, base motion interlock, and saved JPEGs. Physical tests on Stretch are pending.

## Set goal regression

The simulation turned while translation was disabled. Nav2's controller logged `Failed to make progress`. In the latest run, the application cancelled goal `16949607feaf47f28b9d9ab2a949c04c` after 18 seconds without positional progress. The outer action returned status 5 and error code 0, and the same goal record retained the controller messages. The odometry check confirmed zero motion within the configured tolerances. A physical trial is needed to identify the cause of the team's original symptom.

### Passive detection candidates

The supplied v5.2 detector loaded both checksummed weights on the workstation CPU. It produced three verified gun candidates across eight supplied capture images and none across three neutral images. Warm inference took 113–134 ms per supplied image. The captures were not independently labeled for this test. Alert logic was tested separately for toy and background rejection, distinct frames and camera attribution. YuNet and SFace loaded on the workstation and matched a repeated portrait while separating a different sample portrait.

OpenCV 4 with its bundled Haar cascade provides the CPU face-presence path. For optional object models, Ultralytics publishes 640-pixel ONNX CPU times of 53.3 ms for YOLO26n-seg and 118.4 ms for YOLO26s-seg and respective mask mAP of 33.9 and 40.0 on its benchmark. These are vendor results. The smaller candidate is the first one to try on Stretch for CPU load. Run the same labeled frames against local exports in an environment whose licensing is appropriate. This snapshot ships no Ultralytics weights or runtime. [Ultralytics model results](https://docs.ultralytics.com/models/yolo26/) · [Ultralytics license terms](https://www.ultralytics.com/license)

The offline comparison used five frames, two public portraits, a dimmed/downscaled version of each, and one negative equipment crop. The default Haar cascade had 4 matches, 0 misses and 0 false detections, with median/p95 latency of 27.67/58.49 ms and 1.74 mean CPU cores under continuous test load. The alt2 cascade had the same counts, 61.57/123.21 ms and 1.82 cores. The small fixture covers a basic regression across identical inputs. [NASA portrait distributed by scikit-image](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut) · [Matplotlib sample portrait](https://github.com/matplotlib/matplotlib/blob/v3.10.0/lib/matplotlib/mpl-data/sample_data/grace_hopper.jpg)

With real Jazzy SLAM Toolbox mapping simulated scans in the Docker image, both cascades again had 4 matches, 0 misses and 0 false detections. Default median/p95 latency was 27.60/51.85 ms at 1.91 mean CPU cores. Alt2 was 29.09/54.95 ms at 1.90 cores. SLAM published eight grid updates while the matching frames were processed. Run this check with `ROS_DOMAIN_ID=192 python dashboard/tests/benchmark_slam.py DIRECTORY/frames.json`; use `STRETCH_CASCADE_DIR` if the XML files are installed separately from OpenCV.

To reproduce that fixture, save the pinned [scikit-image file](https://raw.githubusercontent.com/scikit-image/scikit-image/v0.25.2/skimage/data/astronaut.png) as `astronaut.png` and the [Matplotlib file](https://raw.githubusercontent.com/matplotlib/matplotlib/v3.10.0/lib/matplotlib/mpl-data/sample_data/grace_hopper.jpg) as `hopper.jpg` in the same directory. Run `python dashboard/tests/make_perception_fixture.py DIRECTORY`, then `python dashboard/tests/benchmark_perception.py DIRECTORY/frames.json --setting offline --repeat 18`.

```bash
dashboard/.venv-robot/bin/python dashboard/tests/benchmark_perception.py frames.json --setting stretch-mapping \
  --weights /absolute/path/to/yolo26n-seg.onnx --weights /absolute/path/to/yolo26s-seg.onnx
```

Each frame record has an `image` filename relative to the manifest and `annotations` entries with `label` and `box` coordinates `[x0, y0, x1, y1]`. Include comparable face, person and furniture examples and negative frames. Compare the same files with `--setting stretch-idle`. Record the camera source, model exports, map/scan cadence and CPU use while mapping. Measurements of Stretch compute, live RGB-D synchronization and real-room misses and false detections are pending.
