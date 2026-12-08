const path = require("node:path");
const { io } = require(path.join(process.cwd(), "node_modules/socket.io-client"));
const socket = io("https://localhost:8443", {
  transports: ["websocket"],
  reconnection: false,
});
const timeout = setTimeout(() => finish(1), 2000);
function finish(code) {
  clearTimeout(timeout);
  socket.close();
  process.exitCode = code;
}
socket.on("connect", () => socket.emit("list_rooms"));
socket.on("connect_error", () => finish(1));
socket.on("update_rooms", ({ robot_id }) => {
  if (["online", "occupied"].includes(robot_id?.status)) finish(0);
});
