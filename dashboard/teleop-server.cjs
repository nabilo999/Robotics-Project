// Adapt the installed Hello Robot server's listeners for a loopback user service.
// Its signaling, TLS certificates, static files and room handling remain upstream.
const net = require("node:net");
const path = require("node:path");
const listen = net.Server.prototype.listen;
net.Server.prototype.listen = function (port) {
  const localPort = port === 443 ? 8443 : 0;
  return listen.call(this, localPort, "localhost");
};
try {
  require(path.join(process.cwd(), "server.js"));
} finally {
  net.Server.prototype.listen = listen;
}
