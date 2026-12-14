import assert from "node:assert/strict";
import { test } from "node:test";
import { readdir } from "node:fs/promises";
import { createServer } from "node:http";
import childProcess from "node:child_process";
import { syncBuiltinESMExports } from "node:module";
import { EventEmitter, once } from "node:events";
import { setTimeout as sleep } from "node:timers/promises";
import clips from "../stanley-clips.json" with { type: "json" };
import { policy, chooseClip, QuipScheduler, QuipMemory } from "../quip-policy.js";
import { soundboardPlugin } from "../soundboard-plugin.js";

test("registry covers every recording, and selection respects context and history", async () => {
  const files = await readdir(new URL("../Stanley_quips/", import.meta.url));
  assert.deepEqual(clips.map(c => c.file).sort(), files.filter(f => f.endsWith(".mp3")).sort());
  const history = [];
  for (let i = 0; i < 1000; i++) {
    const clip = chooseClip(clips, history, []);
    assert.ok(policy.weights[clip.category]);
    assert.ok(!history.includes(clip.file));
    history.push(clip.file);
    if (history.length > 4) history.shift();
  }
  assert.equal(chooseClip(clips, [], ["human"], () => 0).event, "human");
});

test("courtesy clips require new observations on one stopped goal and respect cooldown", () => {
  const scheduler = new QuipScheduler();
  Object.assign(scheduler.settings, {enabled: true, distance: 20});
  const poll = (now, stamp, goal = "a") => scheduler.update({
    active: true, x: 1, y: 2, blocked_at: stamp, goal_id: goal,
  }, clips, now);
  for (let i = 0; i <= 6; i++) assert.equal(poll(i * 1000, 1), undefined);
  scheduler.reset();
  for (let i = 0; i < 5; i++) assert.equal(poll(7000 + i * 1000, i + 2), undefined);
  const first = poll(12000, 7);
  assert.equal(first.event, "blocked");
  for (let i = 0; i < 46; i++) {
    const clip = poll(13000 + 1000 * i, 8 + i, "b");
    if (i === 44) {
      assert.equal(clip.event, "blocked");
      assert.notEqual(clip.file, first.file);
    } else assert.equal(clip, undefined);
  }
});

test("elapsed time and traveled path must both qualify on the same patrol", t => {
  t.mock.method(Math, "random", () => 0);
  const scheduler = new QuipScheduler();
  const step = (x, time) => scheduler.update({active: true, x, y: 0}, clips, time);
  assert.equal(step(0, 0), undefined);
  scheduler.settings = {enabled: true, frequency: 10, distance: 2};
  assert.equal(step(0, 0), undefined);
  assert.equal(step(1, 1000), undefined);
  assert.equal(step(0, 2000), undefined);
  scheduler.update(null, clips, 3000);
  assert.equal(step(0, 20000), undefined);
  assert.equal(step(1, 30000), undefined);
  assert.ok(step(0, 31000));
});

test("one robot player, manual preemption, stopped patrol and disabled mode", async t => {
  const robot = createServer((req, res) => res.end(JSON.stringify({active, x: 0, y: 0})));
  let active = true, playing = 0;
  robot.listen(0, "127.0.0.1");
  await once(robot, "listening");
  const original = process.env.VITE_LOCAL_STRETCH;
  process.env.VITE_LOCAL_STRETCH = "1";
  const calls = [];
  t.mock.method(childProcess, "spawn", (name, args) => {
    assert.equal(name, "ffplay");
    assert.equal(++playing, 1);
    const child = new EventEmitter();
    child.kill = () => { setImmediate(() => { playing--; child.emit("close", null, "SIGTERM"); }); };
    calls.push({child, file: args.at(-1)});
    return child;
  });
  syncBuiltinESMExports();
  const controls = {...policy};
  Object.assign(policy, {pollMs: 10, probability: 1, frequency: {...policy.frequency, min: 0}});
  let handler;
  const server = createServer((req, res) => handler(req, res));
  soundboardPlugin(robot.address().port).configureServer({
    httpServer: server, middlewares: {use: (_path, fn) => { handler = fn; }},
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => {
    server.close(); robot.close();
    server.closeAllConnections(); robot.closeAllConnections();
    if (original === undefined) delete process.env.VITE_LOCAL_STRETCH;
    else process.env.VITE_LOCAL_STRETCH = original;
    Object.assign(policy, controls);
    t.mock.restoreAll();
    syncBuiltinESMExports();
  });
  const origin = "http://127.0.0.1:" + server.address().port;
  const post = path => fetch(origin + path, {method: "POST", headers: {origin}}).then(r => r.json());
  async function until(check) {
    for (let i = 0; i < 200 && !check(); i++) await sleep(10);
    assert.ok(check());
  }
  assert.equal((await (await fetch(origin + "/settings")).json()).enabled, false);
  await post("/settings?enabled=true&frequency=0&distance=0");
  await until(() => calls.length === 1);
  active = false;
  await until(() => playing === 0);
  active = true;
  await until(() => calls.length === 2);
  const intro = clips.find(c => c.category === "Presentation");
  const manual = post("/play?file=" + encodeURIComponent(intro.file));
  await until(() => calls.length === 3);
  assert.ok(calls.at(-1).file.endsWith(intro.file));
  await post("/settings?enabled=false&frequency=0&distance=0");
  await sleep(50);
  assert.equal(playing, 1);
  playing--;
  calls.at(-1).child.emit("close", 0);
  assert.deepEqual(await manual, {played: true});
  assert.equal(calls.length, 3);
});

test("automatic patrol and incident lines stay on cooldown across routines", () => {
  const memory = new QuipMemory();
  const used = new Set();
  for (const kind of ["patrol", "patrol", "patrol", "patrol", "warning", "report", "patrol", "report", "report"]) {
    const clip = memory.next(clips, kind, [], 1000);
    assert.ok(clip);
    assert.ok(!used.has(clip.file));
    used.add(clip.file);
  }
  const only = clips.filter(clip => clip.file === [...used][0]);
  assert.equal(memory.next(only, "patrol", [], 1000 + policy.cooldownMs - 1), undefined);
  assert.equal(memory.next(only, "patrol", [], 1000 + policy.cooldownMs), only[0]);
});
