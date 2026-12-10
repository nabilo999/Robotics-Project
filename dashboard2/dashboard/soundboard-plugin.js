import { spawn } from "node:child_process";
import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const folder = fileURLToPath(new URL("./soundboard/", import.meta.url));

export function soundboardPlugin() {
  function configure(server) {
    let player;
    server.httpServer?.once("close", () => player?.kill());
    server.middlewares.use("/robot-soundboard", async (req, res) => {
      function reply(code, body) {
        res.writeHead(code, { "Content-Type": "application/json", "Cache-Control": "no-store" });
        res.end(JSON.stringify(body));
      }
      try {
        const url = new URL(req.url, "http://localhost");
        const files = (await readdir(folder, { withFileTypes: true }))
          .filter(entry => entry.isFile() && /\.mp3$/i.test(entry.name))
          .map(entry => entry.name).sort((a, b) => a.localeCompare(b));
        if (url.pathname === "/" && req.method === "GET") return reply(200, { files });
        if (url.pathname === "/sample" && req.method === "GET" && process.env.VITE_LOCAL_STRETCH !== "1") {
          const name = url.searchParams.get("file");
          if (!files.includes(name)) return reply(404, { error: "Unknown sound." });
          res.writeHead(200, { "Content-Type": "audio/mpeg" });
          return res.end(await readFile(join(folder, name)));
        }
        if (url.pathname !== "/play" || req.method !== "POST") return reply(404, { error: "Unknown soundboard action." });
        if (req.headers.origin !== "http://" + req.headers.host) return reply(403, { error: "Open the soundboard in the dashboard." });
        const name = url.searchParams.get("file");
        if (!files.includes(name)) return reply(404, { error: "This MP3 is no longer in the soundboard folder." });
        if (process.env.VITE_LOCAL_STRETCH !== "1") return reply(409, { error: "Use the sample audio in the local demo." });
        player?.kill();
        const current = spawn("ffplay", ["-nodisp", "-autoexit", "-loglevel", "error", join(folder, name)], { stdio: "ignore" });
        player = current;
        current.once("error", () => reply(503, { error: "Could not start the robot audio player." }));
        current.once("close", (code, signal) => {
          if (player === current) player = undefined;
          if (res.writableEnded) return;
          if (code !== 0 && !signal) return reply(422, { error: "The robot could not play this MP3." });
          reply(200, { played: !signal });
        });
      } catch {
        reply(500, { error: "Could not read the soundboard folder." });
      }
    });
  }
  return { name: "robot-soundboard", configureServer: configure, configurePreviewServer: configure };
}
