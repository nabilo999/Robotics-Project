# Stretch 4 Test Kit

Run these commands in the **robot's Ubuntu terminal**, reached through Remote Desktop or a monitor/keyboard attached to the robot. These files target physical **Stretch 4**, not the TurtleBot3 Docker simulation. Verified against the linked official documentation/source on 2026-11-09; the lab's installed versions still need to be checked.

## First: get this folder onto the robot

Copy the entire `Test Kit` folder into your Ubuntu home directory. If SSH is enabled, you can run this from **Windows PowerShell in the Robotics Project folder**:

```powershell
scp -r '.\Test Kit' getout@172.23.114.91:~/
```

Use the Ubuntu account password when SSH asks; the initial RDP connection password is a separate credential. If SSH is unavailable, transfer the folder using the lab's existing method. No passwords are stored in this kit.

Then, in **Ubuntu**:

```bash
cd "$HOME/Test Kit"
ls
python3 01_connect.py --help
```

Do not install a fresh Python virtual environment for these tests: use the robot's configured Python/ROS environment and its installed hardware packages.

## 1. Read-only computer and software checks

| Command | What it tells you |
| --- | --- |
| `whoami` | Current Ubuntu user (important for body-server access) |
| `hostname` | Computer name |
| `hostname -I` | Current network addresses; robot IP can change |
| `ip -br address` | Network interfaces and addresses |
| `cat /etc/os-release` | Ubuntu version |
| `uptime` | Time since boot and system load |
| `df -h` | Free disk space |
| `free -h` | Memory use |
| `python3 --version` | Python version |
| `printenv ROS_DISTRO` | ROS distribution loaded in this terminal; blank means not sourced |
| `printenv RMW_IMPLEMENTATION` | Selected ROS middleware; blank can mean the default |
| `printenv ROS_DOMAIN_ID` | ROS domain; blank can mean domain 0 |
| `command -v stretch_body_server stretch_system_check stretch_robot_home stretch_robot_stow stretch_lidar_show stretch_camera_show ros2` | Which tools are installed/on PATH |
| `python3 -c "from stretch4_body.robot.robot_client import RobotClient; print('RobotClient import OK')"` | SDK import works; does not connect or move |
| `python3 -c "from pyhesai_wrapper import stream_lidar_left; print('LiDAR import OK')"` | Direct Python LiDAR package is available; does not open LiDAR |
| `pgrep -af 'stretch_body_server\|stretch_driver\|stretch_gamepad_teleop\|hesai'` | Matching processes; a process existing does not prove health |

### Robot status

```bash
stretch_body_server --status
stretch_system_check
python3 01_connect.py
python3 01_connect.py --full
```

`01_connect.py` connects, refreshes status, prints homing/battery/base/joint information, and disconnects. It sends **no movement commands**. If startup fails, check server status and the Ubuntu user that owns the server. Do not launch a second user's server or bypass user isolation without coordinating with the lab.

To inspect available options for the installed version:

```bash
stretch_body_server --help
stretch_system_check --help
stretch_lidar_show --help
stretch_camera_show --help
```

## 2. Start the server or prepare the robot (changes state)

If the server is not running, start it once:

```bash
stretch_body_server --daemon
stretch_body_server --status
```

**The following commands physically move joints.** Clear space around the arm/wrist before running. Homing is normally needed once after power-up, rather than before every script.

```bash
stretch_robot_home
stretch_robot_stow
```

Stop other motion-control programs before testing: gamepad teleop, web teleop, navigation, and other people's scripts. For a process you launched in a terminal, use Ctrl+C in that terminal. Keep the body server running. Gamepad commands have priority over ordinary RobotClient scripts.

Have an experienced operator beside the robot with the illuminated head runstop within reach. Use level, clear floor away from stairs, remove cables that restrict travel, and keep the manipulator stowed for base tests. Closing Remote Desktop does not stop a running program. The runstop is not an industrial emergency stop. `RobotClient.stop()` disconnects the client; use an actual base-stop command or the physical runstop to stop motion.

## 3. First movement: forward 10 centimeters

Preview (no connection and no movement):

```bash
python3 02_move_10cm.py
```

After status checks, homing/stowing, and clearing the floor:

```bash
python3 02_move_10cm.py --execute
```

This requests one 0.10 m translation at at most 0.05 m/s, waits with a timeout, checks approximate odometry displacement, and sends a base hard-stop in cleanup. It does **not** use LiDAR or avoid obstacles. Wheel odometry is an estimate: measure the physical movement too. Ctrl+C requests cleanup; use the physical runstop if the robot does anything unexpected or communication fails.

## 4. Cameras and raw LiDAR, directly in Python

These commands open visualizers and do not intentionally drive the robot:

```bash
stretch_camera_show --left_right_center --rerun
stretch_camera_show --gripper --rerun
stretch_lidar_show
```

Or print 20 raw left-LiDAR frames using the included Python script:

```bash
python3 03_read_lidar_python.py
python3 03_read_lidar_python.py --frames 50
```

Run one sensor-access method at a time. Stop the raw LiDAR visualizer/reader before launching the ROS LiDAR pipeline; stop the ROS pipeline before opening the raw reader. The reader can wait indefinitely for a frame if the device is unavailable; Ctrl+C exits. Raw LiDAR points are in sensor coordinates: do not interpret raw X as robot-forward without calibrated transforms.

**Python can access LiDAR and cameras without ROS.** ROS 2 also supports Python. ROS adds standard sensor messages, coordinate transforms, filtering, mapping, and navigation components. The wall test below is a **Python ROS node** using the already-transformed filtered scan, rather than recreating that sensor pipeline.

## 5. ROS checks and LiDAR visualization

In each new Ubuntu terminal, load the installed ROS environment if the terminal has not already done so:

```bash
source /opt/ros/jazzy/setup.bash
if [ -f "$HOME/ament_ws/install/setup.bash" ]; then
    source "$HOME/ament_ws/install/setup.bash"
fi
```

If the lab uses a different workspace, source its `install/setup.bash` instead. Preserve the lab's existing middleware/domain configuration.

| Command | Meaning |
| --- | --- |
| `ros2 doctor --report` | ROS environment report (can take a while) |
| `ros2 node list` | Running ROS nodes |
| `ros2 topic list -t` | Available topics and message types |
| `ros2 service list -t` | Available services; does not call them |
| `ros2 action list -t` | Available action servers; does not send goals |
| `ros2 pkg prefix stretch_core` | Installed driver package location |
| `ros2 param get /stretch_driver mode` | Driver control mode |
| `ros2 topic info /cmd_vel --verbose` | Command type and publishers/subscribers |
| `ros2 topic info /scan_filtered --verbose` | Filtered scan type and endpoints |
| `ros2 topic hz /scan_filtered` | Scan reception rate; Ctrl+C stops monitoring |
| `ros2 topic echo /scan_filtered --once` | One scan, including frame and timestamp |
| `ros2 topic echo /wheel_odom --once` | One wheel-odometry message |
| `ros2 topic echo /is_homed --once --qos-durability transient_local` | Driver's homed state |
| `ros2 topic echo /is_runstopped --once --qos-durability transient_local` | Driver's runstop state |

Commands waiting for messages may wait indefinitely if the relevant node is absent. Use Ctrl+C. An empty graph can also mean a different domain/middleware, not missing hardware.

For the wall test, start these in **separate terminals**, only if an equivalent driver/pipeline is not already running. Do not start duplicate drivers. Keep both terminals open:

Terminal A (driver; do not run the direct SDK movement test concurrently):

```bash
ros2 launch stretch_core stretch_driver.launch.py mode:=navigation
```

Terminal B (dual-LiDAR processing and RViz):

```bash
ros2 launch stretch_core dual_hesai.launch.py filter_type:=sor use_rviz:=true
```

The current official driver accepts **`geometry_msgs/msg/Twist` on `/cmd_vel`**. Check the installed graph: do not reuse TurtleBot3's `TwistStamped` command or older Stretch examples blindly. `/scan_filtered` must be **`sensor_msgs/msg/LaserScan` in `base_footprint`**. Raw `/lidar_points_left` and `/lidar_points_right` are `PointCloud2`, and cannot be supplied to this wall script. The script deliberately refuses unsupported frames rather than guessing a transform.

## 6. Stop near a wall: monitor before moving

This is a supervised, forward-only wall experiment, not navigation or a certified collision-avoidance system. Use a broad, flat wall visible to both head LiDARs, a clear floor, a stowed robot, and no people in its path. Glass, reflective surfaces, low obstacles, blind spots, and objects outside the filtered scan may be missed.

**Measure the stowed robot's footprint relative to the `base_footprint` origin**, using RViz/its robot model and physical measurements:

- `--front-extent`: distance from that origin to the foremost part of the stowed robot, in meters.
- `--half-width`: maximum left/right extent from that origin, in meters; use the larger side.

Both are mandatory because a scan-origin distance is not clearance from the robot's front. Include the mounted tool; do not extend the arm during the experiment. If you cannot establish these measurements and validate the scan alignment, do not enable motion.

In Terminal C, substitute your **measured** numbers when prompted:

```bash
cd "$HOME/Test Kit"
read -r -p 'Measured front extent (meters): ' FRONT_EXTENT_M
read -r -p 'Measured maximum half width (meters): ' HALF_WIDTH_M
python3 04_approach_wall_ros.py --front-extent "$FRONT_EXTENT_M" --half-width "$HALF_WIDTH_M"
```

Default monitor mode creates **no movement publisher**. It prints clearance and FORWARD/STOP decisions for up to 20 seconds. Validate the clearance with a tape measure, first at a safe distance, then with a stationary robot at different wall distances. A missing input times out after 8 seconds. It is conservative: invalid forward beams or no finite return in the travel corridor mean STOP, even if the space appears clear.

Only after the displayed clearance and decisions make sense:

```bash
python3 04_approach_wall_ros.py --front-extent "$FRONT_EXTENT_M" --half-width "$HALF_WIDTH_M" --stop-distance 0.40 --execute
```

Behavior:

- Drives straight forward at 0.05 m/s. Does not turn, reverse, or restart automatically.
- Requests a stop at **0.40 m front clearance plus a 0.10 m stopping buffer**: approximately 0.50 m measured clearance when the stop is commanded. Actual final distance depends on sensing, filtering, latency, braking, and footprint accuracy. It cannot guarantee exactly 40 cm.
- Requires fresh scan **and** odometry reception/acquisition timestamps (within 0.5 seconds), homed status, runstop inactive, and driver navigation mode.
- Refuses competing `/cmd_vel` publishers or anything other than one command subscriber. This cannot detect every non-ROS controller: stop gamepad/web/SDK controllers yourself.
- Stops on invalid/stale data, unexpected frame, implausible odometry jump, or a 0.75 m path / 20-second driving limit. Start close enough to the wall that this bounded test can reach the threshold.
- Sends zero velocity during waiting, on exit, and on Ctrl+C. If the process/computer/network fails, this cleanup may not run: keep the physical runstop within reach.

Topic overrides are available with `--scan-topic`, `--odom-topic`, and `--cmd-topic` if the verified installed names differ. State topics remain `/is_homed`, `/is_runstopped`, and `/mode`; a namespaced lab setup needs those subscriptions adapted too. Do not remove checks just to force motion.

## 7. End the session

Use Ctrl+C in the test terminal, verify the base has stopped, then Ctrl+C in the LiDAR and driver terminals you started. With the space clear, you may run `stretch_robot_stow`. Disconnect Remote Desktop after stopping your tests. Coordinate power-down with the lab rather than shutting down a shared robot unexpectedly.

## Local verification and limits

```bash
python3 -m unittest discover -s . -p 'test_*.py'
```

The 11 offline tests check scan geometry, footprint clearance, invalid/missing returns, and timestamps. A fake ROS transport also exercises the actual control loop: monitor mode creates no movement publisher, stale scans stop a moving test, and a close wall or competing publisher prevents forward commands. They require neither ROS nor robot hardware. Passing them does **not** validate real sensor alignment, braking, ROS connectivity, or physical movement. These scripts have not been run on your Stretch.

## Official references

- [Stretch 4 programming guide](https://docs.hello-robot.com/stretch4_docs/working-with-stretch/getting-started/writing-code-for-stretch.md)
- [Robot Client API](https://docs.hello-robot.com/stretch4-body-repo/core-framework/primer_robot_client.md)
- [Homing and stowing](https://docs.hello-robot.com/stretch4_docs/working-with-stretch/motion_basics/homing-and-stowing.md)
- [LiDAR access in Python and ROS](https://docs.hello-robot.com/stretch4_docs/working-with-stretch/sensor_basics/accessing-the-lidars.md)
- [Camera access](https://docs.hello-robot.com/stretch4_docs/working-with-stretch/sensor_basics/accessing-the-cameras.md)
- [Current ROS driver documentation](https://docs.hello-robot.com/stretch4-ros2-repo/stretch_core.md)
- [ROS driver source](https://github.com/hello-robot/stretch4_ros2/blob/jazzy/stretch_core/stretch_core/stretch_driver.py)
- [Driver launch source](https://github.com/hello-robot/stretch4_ros2/blob/jazzy/stretch_core/launch/stretch_driver.launch.py)
- [Stretch 4 safety guide](https://docs.hello-robot.com/stretch-4-safety-guide/stretch-4-safety-guide.md)
