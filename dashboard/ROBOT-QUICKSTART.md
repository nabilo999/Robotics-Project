# Run the dashboard on Stretch 4 over HDMI

## First-time setup

Open a terminal on Stretch and change to the cloned repository root. Use Ubuntu 24.04, ROS 2 Jazzy, the installed Stretch ROS workspace, Node.js 22, npm, curl, and Python 3 with venv support. Check that the body is available with `stretch_body_server --status`. Stop any Test Kit ROS driver, standalone Navigation, or Teleoperation you started before connecting the dashboard.

```bash
git submodule update --init -- deprecated/stretch4_nav_webapp
cd dashboard
npm ci
/usr/bin/python3 -m venv --system-site-packages .venv-robot
.venv-robot/bin/python -m pip install -e ../deprecated/stretch4_nav_webapp
```

Use the system Python so the environment can import Ubuntu's ROS libraries. If `rosbridge_server` is missing, install `ros-jazzy-rosbridge-server`. The launcher sources `/opt/ros/jazzy/setup.bash` and the standard `~/ament_ws/install/setup.bash`. Set `STRETCH_ROS_SETUP` to the setup script if your Stretch workspace is elsewhere.

## Start and map

From the repository root, run:

```bash
bash dashboard/start-dashboard.sh
```

1. Open [the dashboard](http://127.0.0.1:5184/) in the browser on Stretch. Open **Home → Connect Robot → Navigation** and use **http://127.0.0.1:8080**. Continue through **Connect** and wait for **Robot connected**. If the browser has a saved workspace, you can also set that address under **Settings → Robot · Navigation**.
2. For a new room, choose **Create New Map**, name it and complete preflight. Start mapping and check that the live map updates. With the area clear and the physical Runstop accessible, use the gamepad to map the room. Choose **Save map → Stop mapping**.
3. Use **Load Existing Map** to open the saved room. In **Control → Navigation setup**, choose the filters for your map, start Navigation and set the robot's pose. Confirm the map and LiDAR overlay agree with the room before requesting a goal.
4. Stop the active mode from the dashboard before shutting it down. Press **Ctrl+C** in the launcher terminal to stop the web processes.

## Add Teleoperate / Patrol

Install the upstream Teleoperation dependencies and a certificate trusted by the robot's browser. Follow the [Monitoring supervisor setup](README.md#monitoring-supervisor) to create the Teleoperation user service. Leave the service inactive so the supervisor can start and stop it. Restart from the repository root:

```bash
bash dashboard/start-dashboard.sh --teleop-unit stretch-monitor-teleop.service
```

In **Settings → Robot · Navigation**, keep the Navigation service at **http://127.0.0.1:8080** and set **Teleoperation HTTPS address** to the trusted origin, usually **https://localhost** on Stretch. In **Control**, choose **Teleoperate → Connect operator** to check video. To check Patrol, load the actual room map, switch to **Patrol** and confirm localization under **Navigation setup**.

Keep driving locked until you have commissioned both handoffs, confirmed the physical Runstop, and measured the robot's stop behavior when the link or odometry drops. The dashboard checks state and sends zero on release while connected. Safe stopping after a lost link depends on the installed driver.
