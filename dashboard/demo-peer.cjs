// Host the loopback-only WebRTC peer used by the dashboard demo.
const path = require("node:path");
const http = require("node:http");
const { createRequire } = require("node:module");

const upstream = path.resolve(__dirname, "../deprecated/stretch4_web_teleop");
const load = createRequire(path.join(upstream, "package.json"));
const express = load("express");
const { Server } = load("socket.io");
const { chromium } = load("playwright");
const host = "127.0.0.1";
const port = 4194;
const url = `http://${host}:${port}`;

const app = express();
app.get("/mock-peer", (_, response) => {
  response.sendFile(path.join(__dirname, "demo-peer.html"));
});

const server = http.createServer(app);
const io = new Server(server);
let robot;
let operator;

io.on("connection", (socket) => {
  socket.on("join_as_robot", (reply) => {
    if (robot?.connected && robot !== socket) return reply({ success: false });
    robot = socket;
    reply({ success: true });
  });
  socket.on("join_as_operator", (_, reply) => {
    if (
      !robot?.connected ||
      robot === socket ||
      (operator?.connected && operator !== socket)
    ) {
      return reply({ success: false });
    }
    const newlyJoined = operator !== socket;
    operator = socket;
    reply({ success: true });
    if (newlyJoined) robot.emit("joined");
  });
  socket.on("signalling", (message) => {
    if (socket === robot) operator?.emit("signalling", message);
    if (socket === operator) robot?.emit("signalling", message);
  });
  socket.on("bye", () => {
    if (socket === operator) operator = undefined;
  });
  socket.on("disconnect", () => {
    if (socket === robot) {
      robot = undefined;
      operator?.emit("bye");
      operator = undefined;
    }
    if (socket === operator) operator = undefined;
  });
});

async function main() {
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, resolve);
  });
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  process.once("SIGINT", async () => {
    await browser.close();
    io.close();
  });
  const peer = await browser.newPage();
  peer.on("pageerror", (error) => console.error("Mock peer:", error));
  await peer.goto(`${url}/mock-peer`);
  await peer.waitForFunction(() => document.body.dataset.ready === "yes");
  console.log(`Demo peer ready at ${url}/mock-peer`);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
