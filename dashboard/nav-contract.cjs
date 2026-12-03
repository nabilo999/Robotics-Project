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
    page.on("pageerror", (err) => errors.push(err.message));
    let rosFeed, active = null,
      ready = false,
      serviceConnected = false,
      connectionAccepted = false,
      serverReady = false;
    await page.route(origin + "/**", async (route) => {
      const req = route.request(),
        pathname = new URL(req.url()).pathname;
      const body = req.postDataJSON() || {};
      if (req.method() === "POST") calls.push([pathname, body]);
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
        const topic = "/navigate_to_pose/_action/status";
        if (message.op === "subscribe" && message.topic === topic) {
          ws.send(JSON.stringify({ op: "publish", topic, msg: { status_list: [{ status: 2 }] } }));
        }
      });
    });
    await page.goto("http://127.0.0.1:5184");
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
    await page.getByRole("button", { name: "Saved Maps", exact: true }).click();
    await page.getByRole("button", { name: "Load map", exact: true }).click();
    await page
      .getByRole("button", { name: "Start navigation", exact: true })
      .click();
    await page.locator(".monitor-rows").getByText("Patrolling", { exact: true }).waitFor();
    assert(await page.getByRole("button", { name: "Set goal", exact: true }).isDisabled());
    await page.locator(".monitor-rows").getByText(/00:00:0[1-9]/).waitFor();
    rosFeed();
    await page.getByRole("button", { name: "Test point", exact: true }).click();
    await page.getByRole("button", { name: "Cancel goal", exact: true }).click();
    await page
      .getByRole("button", { name: "Stop navigation", exact: true })
      .click();
    const byPath = (path) => calls.find((c) => c[0] === path)?.[1];
    assert.equal(byPath("/api/mapping/save").name, "Lab");
    assert.equal(byPath("/api/modes/mapping/start").skip_readiness, false);
    assert.equal(byPath("/api/modes/navigation/start").map_name, "Lab");
    assert.equal(byPath("/api/modes/navigation/start").skip_readiness, false);
    assert.deepEqual(byPath("/api/navigation/goal"), { x: 1, y: 2, yaw: 0 });
    assert.deepEqual(byPath("/api/navigation/cancel"), {});
    assert.deepEqual(errors, []);
    console.log(
      "PASS: guided connection, retry, disabled Connect Robot, mapping preflight, map save, goal gating, goal/cancel, and navigation lifecycle against HTTP fixtures.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
