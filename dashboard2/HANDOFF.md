# Stretch Dashboard 2 handoff

Updated December 10, 2026 after testing on Stretch.

## Highest priorities

1. **Finish and test object, person, and face detection.** Verify fresh frames from the intended cameras, model loading, inference, and overlay alignment in both Patrol and Teleoperate. Test object and person detection with representative lab footage. Test face matching separately with consenting enrolled and unenrolled people, including an unknown face. For labels on the map, check calibrated depth, a current map transform, and the position of a known object. The two YOLO model files were tested for CPU inference on Stretch. Live general-object inference, face matching, and map labels still need end-to-end hardware tests.
2. **Clean up the Dashboard 2 UI.** Start with Control and Mapping. Make the current mode, camera and operator connection, Runstop, and the next valid action easy to see. In mapping preflight, explain that Runstop must be released before stowing and make blocked or failed stows visible. Verify manual mapping, saved maps, Patrol, Teleoperate, and Reset modes in the browser. Measure camera delay and how long feeds take to recover after a mode switch.
3. **Get sounds to start reliably.** Test a manual clip through **Control → Other Controls → Soundboard** after a fresh dashboard start. Then enable **Quip Mode** on a supervised Patrol and verify the first automatic clip starts on the robot speaker, manual playback takes priority, and automatic playback pauses when the route ends or Runstop engages. One manual clip played on Stretch and the scheduler passed automated tests. Automatic playback during a real patrol still needs verification.

## Verified on Stretch

- Dashboard 2 completed the green hallway round trip on `test_1_G_lab` using the original turnaround at `(-0.83, -6.18)`. Nav2 confirmed both waypoints with collision monitoring active.
- The operator switched to Teleoperate in Dashboard 2, turned the base about 9°, engaged Runstop, and switched back to Patrol standby. LiDAR and the map pose updated in both modes. The UI briefly showed “No live position” after the turn and recovered. All five camera feeds returned with **All cameras** still selected. Camera latency has not been measured.
- The ROS driver now publishes the installed SG4 gripper’s measured finger joint states even when ROS trajectory control omits its command group. This supplies the transforms needed by the LiDAR self-filter. The final Patrol readiness sample measured a worst scan age of 0.38 seconds with the one-second collision-monitor limit still in force.
- Manual mapping produced `big_map`, saved from the physical controller session.

## Saved maps and robot setup

- [Map folders](dashboard/maps) include `big_map`, `Test2GLab_Hallway`, `better_work_ts_time`, `test_1_G_lab`, and `test_1_G_lab-live-patrol`. Each snapshot includes occupancy, keepout, speed, binary, and semantic layers plus saved locations. Copy the desired named folder into `~/stretch_user/maps` to load it on another Stretch. Preserve any newer copy already on the robot.
- `test_1_G_lab-live-patrol` is the separate map used for testing patrol updates. **Update saved LiDAR map** collects evidence and saves structural changes only after completed patrols and repeated observations. The saved hallway run collected evidence without confirming structural changes.
- The [Stretch ROS patch](patches/stretch4-ros2-navigation-timing.patch) preserves the separately committed driver and AMCL changes from `a697856` on Stretch’s `jazzy` checkout. Apply it in the Stretch ROS source checkout on a compatible revision if needed. Rebuild or reload the affected ROS packages according to the workspace’s install layout.
- On this robot, the Dashboard 2 checkout is `~/robotics-dashboard2/dashboard2`. The user service is `stretch-project-dashboard2.service` and the launcher is `dashboard/start-dashboard.sh`. The UI listens on `5185`, the API on `8081`, and ROSBridge on `9092`. The launcher uses `stretch-monitor-teleop.service` when installed. Keep Dashboard 1 stopped while Dashboard 2 owns the drive stack.

## Checks

- Robot state is available through `GET /api/monitoring`, `GET /api/robot/readiness`, and `GET /api/automation` on port `8081`. The Dashboard 2 and Teleoperate service logs are available through `journalctl --user`. Navigation logs are in `/tmp/stretch4_nav_webapp_mode_navigation.log`.
- From the `dashboard` directory, run `.venv-robot/bin/python -m unittest -q test_monitoring`, `node --test tests/*.test.mjs`, and `npm run build`. The backend field and sound-context tests are under `deprecated/stretch4_nav_webapp/stretch4_nav_webapp/tests/`.
