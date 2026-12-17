<h1 align="center"><img src="docs/stanley/stanley.png" width="100%" alt="Stanley"></h1>

<p align="center">
  <strong>An indoor patrol dashboard for Hello Robot’s Stretch 4</strong><br>
  Map a floor, send Stanley on rounds, and take the controls from the same browser tab.
</p>

<p align="center">
  <a href="#try-on-stretch-4"><img src="docs/stanley/stretch.svg" height="40" alt="Try on Stretch 4"></a>
  <a href="#local-demo"><img src="docs/stanley/demo.svg" height="40" alt="Local demo"></a>
  <a href="#who-is-stanley"><img src="docs/stanley/voice.svg" height="40" alt="Hear Stanley"></a>
</p>

![Dashboard walkthrough showing Connect Robot, selection of the sample-floor map, and a simulated patrol through the east hall](docs/stanley/tour.gif)

## Why we built Stanley

We built Stanley at Hunter College around a question we kept coming back to. If a security officer is already dealing with an incident, who checks the empty hallway on the next round?

Our answer was to give the routine trip to Stretch. An operator drives the floor once to build a map, marks places to avoid or slow down, and saves stops along the route. Stanley visits them in order and repeats. If something catches the operator’s eye, they can check the camera, stop the patrol, and take over.

## Who is Stanley?

Stanley is a snarky, impeccably posh British security guard who’s certain he was built for a higher purpose. Somewhere, a robot is exploring another planet. Stanley has been asked to check the same corridor twice.

| Listen to Stanley | From the soundboard |
| --- | --- |
| [▶ Meet Stanley][hello] | “Good afternoon. My name is Stanley, and I'll be supervising whatever it is you people do here.” |
| [▶ A higher calling][mars] | “Somewhere out there, a robot is exploring Mars. And here I am.” |
| [▶ An old enemy][chair] | “A chair. My oldest and most persistent adversary.” |

We tied his timing to the wheels. With **[Quip Mode](dashboard/ROBOT-QUICKSTART.md#stanleys-quip-mode)** on, Stanley checks how far he’s traveled and how long it’s been since his last line. The [scheduler](dashboard/quip-policy.js) remembers the last four clips so he has a better chance of finding something new to say on the next lap.

## How we built it

![Stretch 4 beside our Ubuntu workstation and development laptop in the lab](docs/stanley/lab.jpg)

### One robot, two ways to drive

We wanted an operator to switch from a patrol to manual driving without opening a terminal. The catch was that Navigation and Web Teleoperation each launch a Stretch driver. Switching tabs alone would leave two programs competing for the same robot.

We built a [Python supervisor](dashboard/monitoring_service.py) to manage that handoff. It requests Runstop, cancels the current goal, waits for the old motion stack to exit, then starts the new one. The operator has to enable movement again. That sequence is what sits behind the two buttons in [Monitoring](dashboard/src/Monitoring.jsx).

<p align="center">
  <img src="docs/stanley/base.jpg" width="32%" alt="Stretch’s exposed mobile base and a multimeter during hardware checks">
  <img src="docs/stanley/stretch.jpg" width="32%" alt="Stanley powered on beside the classroom desks">
  <img src="docs/stanley/presentation.jpg" width="32%" alt="Stanley beside the laptop with our title slide open on presentation day">
</p>
<p align="center"><em>Checking the base · Setting up in the classroom · Presentation day</em></p>

### From the lab to the classroom

A repeatable demo needed more than a saved map. We needed a way to practice the timing of a route, an interruption, and Stanley’s lines without taking the robot out for every run. We built a [classroom rehearsal](#local-demo) with a simulated loop and two scripted inspections. It also gives anyone without a Stretch a way to explore the project.

| Inside the dashboard | What it handles |
| --- | --- |
| [React + Vite](dashboard/src/main.jsx) | Robot connection, map library, editing, and operator controls |
| [ROS 2 + Nav2](dashboard/src/MonitoringMap.jsx) | Robot pose and laser scans on the map, with Nav2 handling navigation |
| [WebRTC](dashboard/src/Manual.jsx) | Video and manual drive commands during teleoperation |
| [Patrol 2.0](dashboard/patrol2.py) | Checkpoint missions and zone alerts when an observation source is available |

## Try on Stretch 4

Use Stretch’s Ubuntu 24.04 desktop with ROS 2 Jazzy, the Stretch workspace, Node.js 22, and Hello Robot’s Web Teleoperation installation. Start with the **[on-robot setup and hardware checklist](dashboard/ROBOT-QUICKSTART.md)**. It covers the navigation dependency, certificates, and the systemd user service.

```bash
cd ~
git clone https://github.com/nabilo999/Robotics-Project.git
cd Robotics-Project
```

After [first-time setup](dashboard/ROBOT-QUICKSTART.md#first-time-setup), launch from the repository root.

```bash
bash dashboard/start-dashboard.sh
```

1. **Connect.** Open [the dashboard](http://127.0.0.1:5184/), choose **Connect Robot → Navigation**, and use `http://127.0.0.1:8080`. Wait for **Robot connected**.
2. **Choose the floor.** Load an existing map of the actual room or use **Create New Map**. For a new map, complete preflight, drive the area with the gamepad, then **Save map → Stop mapping**.
3. **Prepare the route.** In **Control → Patrol → Navigation setup**, check the pose against the map and LiDAR. Use **Set pose** if needed. Save at least two distinct stops in the order Stanley should visit them.
4. **Supervise the first lap.** With the area clear and the physical Runstop within reach, choose **Enable patrol → Start patrol route**. Use **Stop patrol** to end the loop. Stop the launcher with Ctrl+C after the robot has stopped.

> [!IMPORTANT]
> Stanley is a supervised classroom prototype. Verify stopping behavior, localization, and map filters on your hardware before relying on them. Keep accessible paths clear, tell people when the camera is active, and limit who can view the feed. A quiet dashboard can still miss an incident.

[Hardware troubleshooting](dashboard/ROBOT-QUICKSTART.md#conflicts-and-logs) · [Dashboard reference](dashboard/README.md) · [Manual driving](dashboard/ROBOT-QUICKSTART.md#teleoperate)

## Local demo

**No robot required.** The classroom simulator lives on the `dashboard2` branch. With Node.js 22 and npm installed, run this in a separate directory to leave your main checkout untouched.

```bash
git clone --branch dashboard2 --single-branch https://github.com/nabilo999/Robotics-Project.git stanley-demo
cd stanley-demo/dashboard2/dashboard
npm ci --include=dev
npm run simulate
```

Open [Classroom rehearsal](http://127.0.0.1:5194/?rehearse) and select **Hallway loop**. Audio is optional. For synthetic cameras and controls, open [the simulator](http://127.0.0.1:5194/) and choose **Control**. Press Ctrl+C in the terminal to stop it.

For the map editor and WebRTC demo on `main`, follow the [Windows walkthrough](dashboard/README.md#run-the-local-demo).

## Team

Built and presented at **Hunter College** by [Jonathan Ng](https://github.com/JonathanNg123), [Omaima Sharhan](https://github.com/omaimasharhan), [Matteo Ferrantelli](https://github.com/pogue242), Alireza Aghayari, and [Nabil Said](https://github.com/nabilo999).

[GitHub contributors](https://github.com/nabilo999/Robotics-Project/graphs/contributors) · Built on Hello Robot’s [Navigation](https://github.com/hello-robot/stretch4_nav_webapp) and [Web Teleoperation](https://github.com/hello-robot/stretch4_web_teleop) projects.

[hello]: https://cdn.jsdelivr.net/gh/nabilo999/Robotics-Project@081b9df9a9d223606c3c980f651820db5354bd78/dashboard/Stanley_quips/Narrator-%28The-Stanley-Parable%29-2026-12-10-00-14-%5Bpolite-but-faintly-condescending%5D-Good-afternoo.mp3
[mars]: https://cdn.jsdelivr.net/gh/nabilo999/Robotics-Project@081b9df9a9d223606c3c980f651820db5354bd78/dashboard/Stanley_quips/Narrator-%28The-Stanley-Parable%29-2026-12-09-23-25-%5Bthoughtful%2C-slightly-wistful-tone%5D-Somewhere-ou.mp3
[chair]: https://cdn.jsdelivr.net/gh/nabilo999/Robotics-Project@081b9df9a9d223606c3c980f651820db5354bd78/dashboard/Stanley_quips/Narrator-%28The-Stanley-Parable%29-2026-12-10-00-08-A-chair.-My-oldest-and-most-persistent-adversary.mp3
