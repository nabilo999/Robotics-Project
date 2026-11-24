# 3. Open the dashboard and use Stretch

1. **On Windows**, double-click **dashboard → Start Dashboard.bat**. Leave its windows open. Already running? [Open the dashboard](http://127.0.0.1:5184/).

2. **Practice on the laptop** (optional). Select **Settings → Local demo → Apply connection**. From **Home**, choose **View Saved Maps → square-slowdown → Edit → Speed**. Paint a zone and click **Save speed layer**.

3. **Connect the real robot.** Stop the Test Kit launchers and any Teleop session. In Stretch’s ROS terminal, start navigation with its current Wi-Fi IP. Leave this running.

   ```bash
   stretch_nav_webapp --disconnected --host 172.23.114.91 --port 8080
   ```

4. **On Windows**, choose **Home → Connect Robot → Navigation**. Enter `http://172.23.114.91:8080` using that same IP. Choose **Connect** and wait for confirmation.

5. **Map a new room once.** Choose **Home → Create New Map**, name it, complete the checks, and click **Start mapping**. Drive with the physical gamepad. Click **Save map → Stop mapping**. Already mapped? Skip to step 6.

6. **Send Stretch to a spot.** From **Home → Load Existing Map**, select the real room. Enable **Speed filter** to use its slowdown zones. Click **Start navigation → Set pose**. Drag from Stretch’s actual spot toward the direction it faces. Once localized, choose **Set goal** and drag at a nearby destination.

7. **Finish.** Use **Cancel goal** for an active trip. Click **Stop navigation → Settings → Disconnect navigation backend**. Press **Ctrl+C** in Stretch’s navigation terminal.

8. **For the camera or manual driving**, stop other controllers first. In Stretch’s ROS terminal, run:

   ```bash
   colcon_cd stretch4_web_teleop
   ./launch_interface.sh --local
   ```

9. On Windows, choose **Home → Connect Robot → Teleoperation**. Enter the robot’s HTTPS address using its trusted certificate hostname. Choose **Connect** and look for live video in Control. Once the team verifies the robot’s stop timeout and enables driving, hold a direction to move and release to stop.

10. Click **Disconnect session**. On Stretch, run `./stop_interface.sh` from the Teleop folder.
