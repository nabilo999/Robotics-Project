# First session with Stretch 4

## Start on the laptop

1. Power on Stretch. Put the Windows laptop and robot on the same trusted network.
2. Open **Start Dashboard.bat** in this folder and leave the launcher running. If the dashboard is already running, open [the dashboard](http://127.0.0.1:5184/) directly.
3. Choose **one** robot service below. Use a terminal **on Stretch** (an SSH session is fine) with ROS 2 Jazzy and the Stretch workspace sourced. These commands assume the corresponding Hello Robot software is installed on Stretch.

## Camera and manual driving

1. Stop any active navigation or mapping mode, disconnect its backend in Settings, and exit its launcher on Stretch.
2. On Stretch, run:

   ```bash
   colcon_cd stretch4_web_teleop
   ./launch_interface.sh --local
   ```

3. On the laptop, open **Home → Connect Robot**, choose **Teleoperation**, and follow the prompts. Enter the robot's HTTPS origin, such as `https://stretch.local`, using its actual hostname and a certificate trusted by the laptop. The wizard opens Control after the operator session connects. Close any other operator session if the seat is occupied.
4. Check the camera and status. Live driving stays locked until the team verifies that the robot driver independently stops when velocity commands cease. After that check, enable the laptop flag as described in the [README](README.md#teleoperation-and-webrtc-camera). With the driver lease, robot homed, and runstop released, hold a direction to drive and release to stop. Keep the physical runstop within reach.
5. Finish with **Disconnect session**. Run `./stop_interface.sh` from the Teleop repository on Stretch before switching to navigation.

## Map the room or navigate

1. With Teleop stopped, run `hostname -I` on Stretch to find its LAN address. Run the following command with the robot's actual address in place of the example:

   ```bash
   stretch_nav_webapp --disconnected --host 192.168.1.42 --port 8080
   ```

2. On the laptop, open **Home → Connect Robot**, choose **Navigation**, and enter `http://192.168.1.42:8080` with that same address. Choose **Connect** and wait for the wizard to confirm the connection.
3. **New room:** Choose **Create New Map**, name it, complete preflight, and select **Start mapping**. Drive with the physical gamepad. **Save map** before **Stop mapping**.
4. **Mapped room:** Choose **Load Existing Map**, load the map of your actual room, enable the speed filter if testing speed zones, and start navigation. Use **Set pose** to mark the robot's position and heading. Once localization is reported, send a nearby goal. Use **Cancel goal** or **Stop navigation** to end the run.
