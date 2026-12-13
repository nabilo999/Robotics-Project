import { spawn } from "node:child_process";
import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import clips from "./stanley-clips.json" with { type: "json" };
import { policy, QuipScheduler } from "./quip-policy.js";

const folder = fileURLToPath(new URL("./soundboard/", import.meta.url));
const quips = fileURLToPath(new URL("./Stanley_quips/", import.meta.url));
const catalog = new Map(clips.map(c => [c.file, c]));

export function soundboardPlugin(apiPort) {
  function configure(server) {
    const robot = process.env.VITE_LOCAL_STRETCH === "1";
    const scheduler = new QuipScheduler();
    let player, manualGeneration = 0, settingsGeneration = 0, quietUntil = 0, timer, closed = false;
    function play(path, automatic) {
      const child = spawn("ffplay", ["-nodisp", "-autoexit", "-loglevel", "error", path], { stdio: "ignore" });
      const entry = {child, automatic, interrupted: false};
      const done = new Promise(resolve => {
        child.once("error", () => resolve({error: "Could not start the robot audio player."}));
        child.once("close", (code, signal) => {
          if (player?.child === child) player = null;
          if (entry.interrupted) return resolve({played: false});
          resolve(code && !signal ? {error: "The robot could not play this MP3."} : {played: !signal});
        });
      });
      entry.done = done;
      player = entry;
      return done;
    }
    let runId, lastLineAt = 0, incidentLines = 0, patrolLine = 0;
    function presentationClip(sample, now) {
      if (sample.run_id !== runId) {
        runId = sample.run_id;
        lastLineAt = incidentLines = patrolLine = 0;
      }
      let clip;
      if (sample.alert && incidentLines < 2 && now - lastLineAt >= 2500) {
        const line = sample.presentation === "face" && incidentLines === 0
          ? "Please leave the restricted area." : incidentLines === 0
            ? "An incident report" : "I've submitted an incident report.";
        clip = clips.find(item => item.line.startsWith(line));
        incidentLines++;
      } else if (!sample.alert && now - lastLineAt >= 12000) {
        const lines = clips.filter(item => item.category === "General patrol");
        clip = lines[patrolLine++ % lines.length];
      }
      if (clip) lastLineAt = now;
      return clip;
    }
    async function tick() {
      const generation = settingsGeneration;
      let sample;
      {
        try {
          const res = await fetch(`http://127.0.0.1:${apiPort}/api/quip-context`, {signal: AbortSignal.timeout(800)});
          if (res.ok) sample = await res.json();
        } catch { /* Missing telemetry suspends automatic speech. */ }
      }
      if (closed) return;
      if (generation === settingsGeneration) {
        if (!sample?.active) {
          scheduler.reset();
          if (player?.automatic) player.child.kill();
        } else if (!player && Date.now() >= quietUntil) {
          const clip = sample.presentation ? presentationClip(sample, Date.now()) : scheduler.update(sample, clips, performance.now());
          if (clip) void play(join(quips, clip.file), true);
        }
      }
      timer = setTimeout(tick, policy.pollMs);
    }
    if (robot) timer = setTimeout(tick, policy.pollMs);
    server.httpServer?.once("close", () => {
      closed = true;
      clearTimeout(timer);
      player?.child.kill();
    });
    server.middlewares.use("/robot-soundboard", async (req, res) => {
      function reply(code, body) {
        res.writeHead(code, { "Content-Type": "application/json", "Cache-Control": "no-store" });
        res.end(JSON.stringify(body));
      }
      try {
        const url = new URL(req.url, "http://localhost");
        if (req.method === "POST" && req.headers.origin !== "http://" + req.headers.host)
          return reply(403, {error: "Open the soundboard in the dashboard."});
        if (url.pathname === "/settings" && robot) {
          if (req.method === "GET") return reply(200, scheduler.settings);
          if (req.method !== "POST") return reply(405, {error: "Invalid method."});
          const value = key => url.searchParams.has(key) ? Number(url.searchParams.get(key)) : NaN;
          const enabled = url.searchParams.get("enabled"), frequency = value("frequency"), distance = value("distance");
          if (!["true", "false"].includes(enabled) || ![["frequency", frequency], ["distance", distance]].every(
            ([key, v]) => Number.isInteger(v) && v >= policy[key].min && v <= policy[key].max))
            return reply(400, {error: "Invalid Quip Mode settings."});
          ++settingsGeneration;
          scheduler.settings = {enabled: enabled === "true", frequency, distance};
          scheduler.reset();
          if (!scheduler.settings.enabled && player?.automatic) player.child.kill();
          return reply(200, scheduler.settings);
        }
        const files = (await readdir(folder, {withFileTypes: true})).filter(e => e.isFile() && /\.mp3$/i.test(e.name))
          .map(e => e.name).sort((a, b) => a.localeCompare(b));
        if (url.pathname === "/" && req.method === "GET") return reply(200, {files, clips: robot ? clips : []});
        const name = url.searchParams.get("file");
        const clip = robot && catalog.has(name);
        const path = clip || files.includes(name) ? join(clip ? quips : folder, name) : null;
        if (url.pathname === "/sample" && req.method === "GET") {
          if (!path) return reply(404, {error: "Unknown clip."});
          const data = await readFile(path);
          res.writeHead(200, {"Content-Type": "audio/mpeg"});
          return res.end(data);
        }
        if (url.pathname !== "/play" || req.method !== "POST") return reply(404, {error: "Unknown soundboard action."});
        if (!robot) return reply(409, {error: "Open the dashboard on Stretch to play robot audio."});
        if (!path) return reply(404, {error: "Unknown clip."});
        const generation = ++manualGeneration;
        quietUntil = Infinity;
        if (player) {
          const previous = player;
          previous.interrupted = true;
          previous.child.kill();
          await previous.done;
        }
        if (closed || generation !== manualGeneration) return reply(200, {played: false});
        const result = await play(path, false);
        if (generation === manualGeneration) quietUntil = Date.now() + policy.manualQuietMs;
        return reply(result.error ? 503 : 200, result);
      } catch {
        reply(500, {error: "Could not access the robot soundboard."});
      }
    });
  }
  return { name: "robot-soundboard", configureServer: configure, configurePreviewServer: configure };
}
