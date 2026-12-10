// Exercise the local checkpoint with a disposable map and simulated WebRTC peer.
const fs = require("node:fs/promises"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const {
  chromium,
} = require("../deprecated/stretch4_web_teleop/node_modules/playwright");
(async () => {
  const root = path.join(__dirname, "maps"),
    fixture = await fs.mkdtemp(path.join(root, "check-"));
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  try {
    await fs.cp(path.join(root, "square-slowdown"), fixture, {
      recursive: true,
    });
    const page = await browser.newPage({
      viewport: { width: 1400, height: 900 },
    });
    const errors = [];
    page.on("pageerror", (e) => {
      errors.push(e.message);
      console.error(e.message);
    });
    await page.addInitScript(() => {
      window.driveSamples = [];
      const send = RTCDataChannel.prototype.send;
      RTCDataChannel.prototype.send = function (data) {
        if (typeof data === "string") {
          const m = JSON.parse(data);
          if (m.type === "driveBase") window.driveSamples.push(m.modifier);
        }
        return send.apply(this, arguments);
      };
    });
    await page.goto("http://127.0.0.1:5185");
    await page
      .getByRole("heading", { name: "Welcome to your workspace" })
      .waitFor();
    await page.getByRole("button", { name: /Create New Map/ }).click();
    await page.getByLabel("Environment name").fill("Classroom");
    await page
      .getByRole("navigation")
      .getByRole("button", { name: "Home" })
      .click();
    await page.getByRole("button", { name: "View Saved Maps", exact: true }).click();
    const card = page
      .locator("article")
      .filter({ hasText: path.basename(fixture) });
    await card.getByRole("button", { name: "Edit", exact: true }).click();
    await page.getByRole("radio", { name: /^Speed/ }).click();
    const canvas = page.locator(".edit-page canvas").first();
    await canvas.waitFor();
    await page.getByRole("radio", { name: "Brush", exact: true }).click();
    await canvas.scrollIntoViewIfNeeded();
    const box = await canvas.boundingBox();
    assert(box.height > 100, "editor canvas too small");
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.56, box.y + box.height * 0.52, {
      steps: 5,
    });
    await page.mouse.up();
    const [response] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === "POST" && r.url().endsWith("/layer/speed"),
      ),
      page.getByRole("button", { name: "Save speed layer" }).click(),
    ]);
    assert(response.ok());
    console.log("Speed layer saved");
    await page
      .getByRole("navigation")
      .getByRole("button", { name: "Home" })
      .click();
    await page.getByRole("button", { name: "Load Existing Map", exact: true }).click();
    await page
      .getByRole("dialog", { name: "Load Existing Map" })
      .getByRole("button", { name: path.basename(fixture), exact: true })
      .click();
    await page.locator(".monitor-selected").getByText(path.basename(fixture), { exact: true }).waitFor();
    await page.getByRole("button", { name: "Connect demo peer" }).click();
    await page.waitForFunction(
      () => document.querySelector("video")?.videoWidth > 0,
      null,
      { timeout: 55000 },
    );
    const cameraView = page.getByLabel("Camera view", { exact: true });
    await cameraView.selectOption("all");
    await page.waitForFunction(() => {
      const videos = [...document.querySelectorAll(".monitor-camera video")];
      return videos.length === 2 && videos.every((video) => video.videoWidth > 0);
    });
    await page.getByText("Preview alerts", { exact: true }).click();
    const alerts = page.locator(".monitor-alerts");
    await alerts.getByText(/Possible weapon · gun/).waitFor();
    await alerts.getByText(/Demo visitor.*Barred by room policy/).waitFor();
    await page.getByRole("button", { name: "Other", exact: true }).click();
    await page.getByRole("button", { name: "Soundboard", exact: true }).click();
    await page.getByRole("button", { name: "Robot chirp", exact: true }).waitFor();
    await page.getByRole("dialog", { name: "Soundboard", exact: true }).getByRole("button", { name: "Back" }).click();
    await page.getByRole("dialog", { name: "Other controls", exact: true }).getByRole("button", { name: "Close" }).click();
    await page.locator(".camera-detections text").filter({ hasText: /^person$/ }).waitFor();
    await page.locator(".camera-detections text").filter({ hasText: /^laptop$/ }).waitFor();
    await cameraView.selectOption("gripper");
    assert.equal(await page.locator(".monitor-camera video").count(), 1);
    await page.locator('video[aria-label="Gripper camera live video"]').waitFor();
    await page.getByText("Command console", { exact: true }).click();
    await page.getByLabel("Dashboard command", { exact: true }).fill("map list");
    await page.getByRole("button", { name: "Run command", exact: true }).click();
    await page.getByRole("log").filter({ hasText: "sample-floor" }).waitFor();
    const forward = page.getByRole("button", { name: "Forward", exact: true });
    const enableControls = page.getByRole("button", { name: "Enable controls", exact: true });
    if (await enableControls.isVisible()) await enableControls.click();
    await forward.click({ trial: true });
    await forward.hover();
    await page.mouse.down();
    await page.waitForTimeout(400);
    await page.mouse.up();
    const events = await page.evaluate(() => window.driveSamples);
    assert(events.some((m) => m.linVelX > 0));
    assert.equal(events.at(-1).linVelX, 0);
    const modes = page.getByLabel("Control mode");
    await modes.selectOption("advanced");
    const strafe = page.getByRole("button", { name: "Strafe left", exact: true });
    await strafe.hover();
    await page.mouse.down();
    await page.mouse.up();
    assert(await page.evaluate(() => window.driveSamples.some((sample) => sample.linVelY > 0)));
    assert(await page.getByRole("button", { name: "Wrist yaw increase", exact: true }).isEnabled());
    await modes.selectOption("gamepad");
    await page.getByText(/Connect a standard USB or Bluetooth gamepad/).waitFor();
    await modes.selectOption("basic");
    await page.getByRole("button", { name: "Patrol", exact: true }).click();
    await page.getByText("Confirm the map position, then enable controls.").waitFor();
    assert(await forward.isDisabled());
    await page.getByRole("button", { name: "Enable controls" }).click();
    await page.getByRole("button", { name: "Teleoperate", exact: true }).click();
    await page.getByText("Connect the operator, then enable controls.").waitFor();
    assert(await forward.isDisabled());
    await page.getByRole("button", { name: "Enable controls" }).click();
    await forward.click({ trial: true });
    await page.getByRole("button", { name: "Emergency Stop", exact: true }).click();
    await page.getByText("Runstop engaged.", { exact: true }).waitFor();
    assert(await forward.isDisabled());
    await page.getByRole("button", { name: "Enable controls" }).click();
    await forward.click({ trial: true });
    await page
      .getByRole("navigation")
      .getByRole("button", { name: "Settings" })
      .click();
    await page.getByRole("button", { name: "Test connection" }).click();
    await page.getByText(/Connection checked at/).waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    await page
      .getByRole("navigation")
      .getByRole("button", { name: "Home" })
      .click();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
    console.log(
      "PASS: map editing, both WebRTC camera tracks, drive, both handoffs, Emergency Stop, Settings, and mobile Home.",
    );
  } finally {
    await browser.close();
    if (
      path.dirname(fixture) === root &&
      path.basename(fixture).startsWith("check-")
    )
      await fs.rm(fixture, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
