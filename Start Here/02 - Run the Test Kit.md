# 2. Run the four Test Kit checks

1. **Copy the kit once.** Open PowerShell in **Robotics Project** on Windows. Run this with Stretch’s current IP and enter the Ubuntu password. If SSH is unavailable, transfer **Test Kit** to the robot’s home folder through the lab.

   ```powershell
   scp -r '.\Test Kit' getout@172.23.114.91:~/
   ```

2. **On Stretch**, run `cd "$HOME/Test Kit"`, then `stretch_body_server --status`. If stopped, run `stretch_body_server --daemon`.

3. **01 · Connection.** Run `python3 01_connect.py`. Look for **Connected** and **Homed**.

4. **02 · Move 10 cm.** Stop other controllers, clear the arm and floor, and have someone at the runstop. If homing is needed, run `stretch_robot_home`. Run `stretch_robot_stow`, then `python3 02_move_10cm.py --execute`. Watch for a 10 cm move and stop.

5. **03 · LiDAR.** Run `python3 03_read_lidar_python.py`. Wait for 20 numbered frames and the terminal prompt.

6. **04 · Wall test setup.** Face a broad wall across a clear, level floor. Use the robot’s ROS environment in all three terminals. Leave these services running, starting each only if needed.

   - Second terminal: `ros2 launch stretch_core stretch_driver.launch.py mode:=navigation`
   - Third terminal: `ros2 launch stretch_core dual_hesai.launch.py filter_type:=sor use_rviz:=true`

7. **Check the stationary reading.** In the first terminal, enter both measurements from the stowed robot’s `base_footprint` origin. Compare **Front clearance** with the measured gap to the wall.

   ```bash
   read -rp "Origin to front (meters): " FRONT
   read -rp "Origin to widest side (meters): " SIDE
   python3 04_approach_wall_ros.py --front-extent "$FRONT" --half-width "$SIDE"
   ```

8. **Try the moving check.** Once the readings agree and someone is at the runstop, press **↑**, append ` --execute`, and press **Enter**. Expect a stop request around **50 cm** from the wall. Use the runstop for unexpected motion.

9. Confirm Stretch has stopped. Press **Ctrl+C** in both service terminals you started.
