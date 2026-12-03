# 3. Use the dashboard on Stretch

Open a terminal on Stretch's Ubuntu desktop using HDMI or Remote Desktop. Run the dashboard from the repository cloned onto Stretch.

After the one-time installation steps in the [Stretch quickstart](../dashboard/ROBOT-QUICKSTART.md), run this from the repository root:

```bash
bash dashboard/start-dashboard.sh
```

Leave the terminal open. Open [the dashboard](http://127.0.0.1:5184/) in Stretch's browser and choose **Home → Connect Robot → Navigation**. Use `http://127.0.0.1:8080` and wait for **Robot connected**.

- To map a room, choose **Create New Map**, complete preflight, start mapping and drive with the gamepad. Choose **Save map → Stop mapping**.
- To navigate a mapped room, choose **Load Existing Map → Navigation setup**. Select the desired filters, start Navigation and use **Set pose**. Confirm localization and LiDAR before choosing a goal.
- To add the Teleoperate / Patrol switch, follow [Monitoring supervisor setup](../dashboard/README.md#monitoring-supervisor).
