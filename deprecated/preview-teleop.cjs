// Serve the upstream operator bundle with a loopback-only mock robot peer.
const path = require("node:path");
const fs = require("node:fs");
const http = require("node:http");
const { createRequire } = require("node:module");

const upstream = path.join(__dirname, "stretch4_web_teleop");
const dist = path.join(upstream, "dist");
const load = createRequire(path.join(upstream, "package.json"));
const express = load("express");
const { Server } = load("socket.io");
const { chromium } = load("playwright");
const host = "127.0.0.1";
const port = 4174;
const url = `http://${host}:${port}`;

if (!fs.existsSync(path.join(dist, "operator", "index.html"))) {
    throw new Error("Build the upstream Teleop operator bundle first.");
}

const app = express();
app.get("/mock-peer", (_, response) => {
    response.sendFile(path.join(__dirname, "preview-teleop-peer.html"));
});
app.get("/", (_, response) => response.redirect("/local/operator/"));
app.use("/local/", express.static(dist));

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
        if (!robot?.connected || robot === socket || (operator?.connected && operator !== socket)) {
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
    console.log(`Stretch 4 Teleop preview: ${url}/local/operator/`);
}

main().catch((error) => {
    console.error(error);
    process.exit(1);
});
