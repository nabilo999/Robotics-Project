// Local HTTP fixtures for the hardware workflow. No requests are sent to a robot.
const assert = require("node:assert/strict");
const {
  chromium,
} = require("../deprecated/stretch4_web_teleop/node_modules/playwright");
(async () => {
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const page = await browser.newPage();
    const origin = "http://127.0.0.1:39998";
    const calls = [],
      errors = [];
    const imageData = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9XcAAAAASUVORK5CYII=";
    const cameraStreams = [
      ["right_head", "Right head camera", "/cameras_head/right/image_raw/compressed"],
      ["left_head", "Left head camera", "/cameras_head/left/image_raw/compressed"],
      ["center_head", "Center head camera", "/cameras_head/center/image_raw/compressed"],
      ["left_gripper", "Left gripper camera", "/cameras_gripper/left/image_raw/compressed"],
      ["right_gripper", "Right gripper camera", "/cameras_gripper/right/image_raw/compressed"],
    ].map(([id, label, topic]) => ({ id, label, topic }));
    page.on("pageerror", (err) => errors.push(err.message));
    let drawn = [], rosFeed, active = null,
      ready = false,
      serviceConnected = false,
      connectionAccepted = false,
      serverReady = false,
      cameraRunning = false,
      observations = [],
      task = { kind: null, state: "idle" },
      clearance = { enabled: false, person_m: 0.75, robot_m: 0.60, effective_gap_m: null, editable: true };
    await page.route(origin + "/**", async (route) => {
      const req = route.request(),
        pathname = new URL(req.url()).pathname;
      const body = req.postDataJSON() || {};
      if (["POST", "PUT"].includes(req.method())) calls.push([pathname, body]);
      let data = { ok: true };
      const headers = { "Access-Control-Allow-Origin": "*" };
      if (pathname === "/api/robot/connection") {
        if (!connectionAccepted) {
          await route.fulfill({
            status: 503,
            json: { detail: "Navigation launcher still starting" },
            headers,
          });
          return;
        }
        serviceConnected = body.connected;
        data = { robot_connected: serviceConnected };
      }
      if (pathname === "/api/status")
        data = {
          ok: true,
          robot_connected: serviceConnected,
          rosbridge_port: 39997,
          active_mode: active,
          processes: {},
        };
      if (pathname === "/api/maps")
        data = {
          maps: [{ name: "Lab", speed_painted: true, has_speed: true }],
        };
      if (pathname === "/api/robot/readiness")
        data = {
          server_ok: serverReady,
          homed: ready,
          stowed: true,
          dongle_connected: true,
          runstop_engaged: false,
          battery_soc: 72,
        };
      if (pathname === "/api/automation") data = task;
      if (pathname === "/api/camera/start") cameraRunning = true;
      if (pathname === "/api/camera/stop") cameraRunning = false;
      if (pathname.startsWith("/api/camera/")) data = { running: cameraRunning, streams: cameraStreams };
      if (pathname === "/api/perception") data = { state: observations.length ? "active" : "off", observations,
        face_models_configured: true, weapon_bundle_configured: true };
      if (pathname === "/api/perception/start") data = { state: "active", sources: body.sources,
        face_models_configured: true, weapon_bundle_configured: true, face_id: body.face_id,
        weapon_alerts: body.weapon_alerts, observations: [] };
      if (pathname === "/api/navigation/clearance") {
        if (req.method() === "PUT") {
          clearance = { ...clearance, ...body,
            effective_gap_m: body.enabled ? Math.max(body.person_m, body.robot_m) : null };
        }
        data = clearance;
      }
      if (pathname === "/api/mapping/auto/start") {
        active = "auto_mapping";
        data = task = { kind: "auto", state: "exploring", map_name: body.name, remaining_seconds: 60 };
      }
      if (pathname === "/api/mapping/auto/pause")
        data = task = { ...task, state: "paused", pause_remaining_seconds: 0 };
      if (pathname === "/api/mapping/auto/resume")
        data = task = { ...task, state: "exploring" };
      if (pathname === "/api/mapping/auto/stop") {
        active = null;
        data = task = { ...task, state: "saved", saved_map: { name: task.map_name } };
      }
      if (pathname === "/api/navigation/goal")
        data = task = { kind: "single", map_name: "Lab", state: "driving", goal: { id: "single-fixture", state: "accepted" } };
      if (pathname === "/api/navigation/cancel")
        data = task = { ...task, state: "cancelled" };
      if (pathname === "/api/maps/Lab/patrol") {
        if (req.method() === "PUT") drawn = body.waypoints;
        data = { waypoints: drawn };
      }
      if (pathname === "/api/maps/Lab/landmarks") data = { landmarks: [] };
      if (pathname === "/api/navigation/patrol") {
        data = task = { kind: "route", map_name: body.map_name, state: "driving", index: 0,
          goal: { id: "drawn-fixture", state: "accepted" },
          stops: drawn.map((point, index) => ({ ...point, name: `Waypoint ${index + 1}` })) };
      }
      if (pathname === "/api/navigation/route") {
        const failed = { id: "route-fixture", state: "aborted", status: 6, error_code: 207,
          error_msg: "No valid path", target: { name: "Test point" }, stop_confirmed: true };
        data = task = { kind: "route", map_name: body.map_name, state: "failed",
          index: 1, reason: "No valid path", goal: failed, results: [failed] };
      }
      if (pathname.endsWith("/locations")) {
        data = { locations: [{ id: "test-point", name: "Test point", x: 1, y: 2, yaw: 0 }] };
      }
      if (pathname.includes("/layer/"))
        data = {
          width: 2,
          height: 2,
          origin: [0, 0, 0],
          resolution: 0.05,
          pixels: [0, 254, 254, 0],
        };
      if (pathname === "/api/modes/mapping/start") active = "mapping";
      if (pathname === "/api/modes/navigation/start") active = "navigation";
      if (pathname === "/api/modes/stop") active = null;
      if (pathname === "/api/mapping/save")
        data = { name: body.name, path: "/fixture/" + body.name };
      await route.fulfill({
        json: data,
        headers,
      });
    });
    // Model ROS subscription delivery separately from the Navigation HTTP fixtures.
    await page.routeWebSocket("ws://127.0.0.1:39997/**", (ws) => {
      const subscribed = new Set();
      const publish = (topic, msg) => {
        if (subscribed.has(topic)) ws.send(JSON.stringify({ op: "publish", topic, msg }));
      };
      rosFeed = () => {
        for (const { topic } of cameraStreams)
          publish(topic, { header: { stamp: { sec: 20, nanosec: 0 } }, format: "png", data: imageData });
        publish("/joint_states", { name: [], position: [] });
        publish("/scan_filtered", {
          header: { frame_id: "base_footprint" },
          ranges: [1, 1, 1], angle_min: -0.1, angle_increment: 0.1,
          range_min: 0.1, range_max: 10,
        });
        publish("/amcl_pose", { pose: { pose: {
          position: { x: 0, y: 0, z: 0 },
          orientation: { x: 0, y: 0, z: 0, w: 1 },
        } } });
      };
      ws.onMessage((data) => {
        const message = JSON.parse(data);
        if (message.op === "subscribe") subscribed.add(message.topic);
        if (message.op === "subscribe" && cameraStreams.some(({ topic }) => topic === message.topic)) {
          publish(message.topic, { header: { stamp: { sec: 20, nanosec: 0 } }, format: "png", data: imageData });
        }
        const topic = "/navigate_to_pose/_action/status";
        if (message.op === "subscribe" && message.topic === topic) {
          ws.send(JSON.stringify({ op: "publish", topic, msg: { status_list: [{ status: 2 }] } }));
        }
      });
    });
    await page.goto("http://127.0.0.1:5185");
    const connect = page.locator('button[aria-labelledby="connect-robot-title"]');
    const wizard = page.getByRole("dialog", { name: "Connect Robot" });
    const badge = page.locator(".robot-status");
    await connect.click();
    await wizard.getByRole("button", { name: "Next" }).click();
    await wizard.getByLabel("Service address").fill(origin);
    await wizard.getByRole("button", { name: "Next" }).click();
    await wizard.getByRole("button", { name: "Connect", exact: true }).click();
    await wizard.getByRole("alert").filter({ hasText: "Navigation launcher still starting" }).waitFor();
    assert.equal(await badge.textContent(), "Robot disconnected");
    connectionAccepted = true;
    await wizard.getByRole("button", { name: "Retry" }).click();
    await wizard.getByRole("status").waitFor();
    await page.waitForResponse((response) => response.url().endsWith("/api/robot/readiness"));
    assert.equal(await badge.textContent(), "Robot disconnected");
    assert.equal(await connect.isDisabled(), false);
    serverReady = true;
    await wizard.getByRole("button", { name: "Done" }).click();
    assert.equal(await badge.textContent(), "Robot connected");
    assert.equal(await connect.isDisabled(), true);
    assert.deepEqual(calls.filter(([path]) => path === "/api/robot/connection"), [
      ["/api/robot/connection", { connected: true }],
      ["/api/robot/connection", { connected: true }],
    ]);

    await page.getByRole("button", { name: /Create New Map/ }).click();
    await page.getByLabel("Environment name").fill("Lab");
    const start = page.getByRole("button", {
      name: "Start mapping",
      exact: true,
    });
    await start.waitFor();
    assert(await start.isDisabled());
    ready = true;
    await start.click();
    await page.getByRole("button", { name: "Save map", exact: true }).click();
    await page
      .getByRole("button", { name: "Stop mapping", exact: true })
      .click();
    await page.getByRole("button", { name: "Auto Map", exact: true }).click();
    await page.getByText("Automated driving clearance", { exact: true }).click();
    await page.getByLabel("Use custom clearance", { exact: true }).check();
    await page.getByLabel("Nearby robot clearance (m)", { exact: true }).fill("0.9");
    await page.getByRole("button", { name: "Save clearance", exact: true }).click();
    await page.getByText("Requested LiDAR gap 0.90 m", { exact: true }).waitFor();
    await page.getByLabel("Environment name").fill("AutoLab");
    await page.getByLabel("Exploration bounds", { exact: false }).fill("-1, -1, 3, 3");
    await page.getByRole("button", { name: "Start Auto Map", exact: true }).click();
    await page.getByText("AutoLab · exploring · 60s remaining", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await page.getByText("Ready for explicit Resume.", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Resume", exact: true }).click();
    await page.getByText("AutoLab · exploring · 60s remaining", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Stop & Save", exact: true }).click();
    await page.getByText("AutoLab · saved", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Saved Maps", exact: true }).click();
    await page.getByRole("button", { name: "Load map", exact: true }).click();
    await page
      .getByRole("button", { name: "Start navigation", exact: true })
      .click();
    await page.locator(".monitor-rows").getByText("Patrolling", { exact: true }).waitFor();
    const liveCamera = page.locator(".monitor-camera");
    await liveCamera.getByRole("button", { name: "Camera", exact: true }).click();
    const cameraView = liveCamera.getByLabel("Camera view", { exact: true });
    await liveCamera.getByRole("img", { name: "Right head camera live video" }).waitFor();
    await cameraView.selectOption("all");
    for (const { label } of cameraStreams) {
      await liveCamera.getByRole("img", { name: label + " live video" }).waitFor();
    }
    const box = { box: [2, 2, 8, 8], frame_size: [10, 10], stamp: 20, zone: "Zone unknown" };
    observations = [
      { ...box, source: "left_gripper", label: "laptop" },
      { ...box, source: "left_head", label: "face presence" },
      { ...box, source: "right_head", label: "gun", kind: "weapon" },
      { ...box, source: "right_gripper", label: "chair", stamp: 10 },
    ];
    await liveCamera.locator(".camera-detections text").filter({ hasText: /^laptop$/ }).waitFor();
    await liveCamera.locator(".camera-detections text").filter({ hasText: /^Face$/ }).waitFor();
    await liveCamera.locator(".camera-detections text").filter({ hasText: /^Possible gun$/ }).waitFor();
    assert.equal(await liveCamera.locator(".camera-detections text").filter({ hasText: /^chair$/ }).count(), 0);
    await page.locator(".monitor-alerts").getByText(/Possible weapon.*gun/).waitFor();
    await liveCamera.getByLabel("Show detections on video").uncheck();
    assert.equal(await liveCamera.locator(".camera-detections").count(), 0);
    await liveCamera.getByLabel("Show detections on video").check();
    await cameraView.selectOption("left_gripper");
    assert.equal(await liveCamera.locator(".camera-tile").count(), 1);
    await liveCamera.getByRole("img", { name: "Left gripper camera live video" }).waitFor();
    await liveCamera.getByRole("button", { name: "Minimize camera view" }).click();
    assert.equal(await liveCamera.locator(".camera-tile").count(), 0);
    await liveCamera.getByRole("button", { name: "Expand camera view" }).click();
    await liveCamera.getByRole("img", { name: "Left gripper camera live video" }).waitFor();
    await liveCamera.getByRole("button", { name: "Stop cameras" }).click();
    await liveCamera.getByRole("button", { name: "Camera", exact: true }).waitFor();
    assert(await page.getByRole("button", { name: "Set goal", exact: true }).isDisabled());
    await page.locator(".monitor-rows").getByText(/00:00:0[1-9]/).waitFor();
    rosFeed();
    await page.getByRole("button", { name: "Test point", exact: true }).click();
    task = { ...task, state: "failed", goal: {
      id: "single-fixture", state: "aborted", status: 6, error_code: 105,
      error_msg: "Failed to make progress", stop_confirmed: true,
    } };
    await page.getByText(/Failed to make progress.*Action status 6.*Nav2 error 105/).waitFor();
    await page.getByRole("button", { name: "Cancel goal", exact: true }).click();
    await page.getByText("Saved-location route", { exact: true }).click();
    await page.getByLabel("Saved location", { exact: true }).selectOption("test-point");
    await page.getByRole("button", { name: "Add stop", exact: true }).click();
    await page.getByRole("button", { name: "Add stop", exact: true }).click();
    rosFeed();
    await page.getByRole("button", { name: "Start route", exact: true }).click();
    await page.getByText(/No valid path.*Action status 6.*Nav2 error 207/).waitFor();
    const byPath = (path) => calls.find((c) => c[0] === path)?.[1];
    assert.equal(byPath("/api/mapping/save").name, "Lab");
    assert.equal(byPath("/api/modes/mapping/start").skip_readiness, false);
    assert.equal(byPath("/api/modes/navigation/start").map_name, "Lab");
    assert.equal(byPath("/api/modes/navigation/start").skip_readiness, false);
    assert.deepEqual(byPath("/api/navigation/goal"), { x: 1, y: 2, yaw: 0 });
    assert.deepEqual(byPath("/api/navigation/cancel"), {});
    assert.deepEqual(byPath("/api/mapping/auto/start"), { name: "AutoLab", minutes: 3, bounds: [-1, -1, 3, 3], keepouts: [] });
    assert.deepEqual(byPath("/api/navigation/clearance"), { enabled: true, person_m: 0.75, robot_m: 0.9 });
    assert.deepEqual(byPath("/api/navigation/route"), { map_name: "Lab", location_ids: ["test-point", "test-point"] });
    rosFeed();
    await page.getByText("Draw patrol", { exact: true }).click();
    await page.getByRole("button", { name: "Draw waypoints", exact: true }).click();
    const map = page.locator(".viewer-wrap canvas").first();
    await map.click({ position: { x: 110, y: 112 } });
    await map.click({ position: { x: 160, y: 147 } });
    await page.getByRole("button", { name: "Save drawn patrol", exact: true }).click();
    await page.getByText("2 waypoints · Saved route", { exact: true }).waitFor();
    assert.equal(drawn.length, 2);
    await page.getByLabel("Laps", { exact: true }).fill("2");
    rosFeed();
    await Promise.all([
      page.waitForResponse((response) => response.request().method() === "POST" && response.url().endsWith("/api/navigation/patrol")),
      page.getByRole("button", { name: "Start drawn patrol", exact: true }).click(),
    ]);
    assert.deepEqual(byPath("/api/navigation/patrol"), { map_name: "Lab", laps: 2 });
    await page.getByRole("button", { name: "Cancel motion", exact: true }).click();
    await page.getByRole("button", { name: "Stop navigation", exact: true }).click();
    assert.deepEqual(errors, []);
    console.log(
      "PASS: connection, manual map save, clearance, Auto Map, goal feedback, routes, and five-camera viewing against local fixtures.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
