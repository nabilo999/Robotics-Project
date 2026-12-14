import {test} from "node:test";
import assert from "node:assert/strict";
import {createServer} from "node:http";
import {once} from "node:events";
import {syncBuiltinESMExports} from "node:module";
import childProcess from "node:child_process";
import {policy} from "../quip-policy.js";
import {soundboardPlugin} from "../soundboard-plugin.js";

test("patrol starts a real MP3 on a silent SDL sink", {
  skip: process.env.SDL_AUDIODRIVER !== "dummy", timeout: 30000
}, async t => {
  const robot = createServer((req,res) => res.end(JSON.stringify({active:true,x:0,y:0})));
  robot.listen(0, "127.0.0.1");
  await once(robot, "listening");
  const spawn = childProcess.spawn;
  const played = new Promise((resolve,reject) => {
    t.mock.method(childProcess,"spawn",(command,args,opts) => {
      const child = spawn(command,args,opts);
      child.once("error",reject);
      child.once("close",code => resolve({command,file:args.at(-1),code}));
      return child;
    });
  });
  syncBuiltinESMExports();
  const old = {...policy};
  const local = process.env.VITE_LOCAL_STRETCH;
  process.env.VITE_LOCAL_STRETCH = "1";
  Object.assign(policy,{pollMs:100, probability:1, frequency:{...policy.frequency,min:0}});
  let handler;
  const api = createServer((req,res) => handler(req,res));
  t.after(() => {
    for (const server of [api,robot]) { server.close(); server.closeAllConnections(); }
    Object.assign(policy,old);
    if (local === undefined) delete process.env.VITE_LOCAL_STRETCH;
    else process.env.VITE_LOCAL_STRETCH = local;
    t.mock.restoreAll();
    syncBuiltinESMExports();
  });
  soundboardPlugin(robot.address().port).configureServer({
    httpServer:api, middlewares:{use:(_,fn) => {handler=fn;}}
  });
  api.listen(0,"127.0.0.1");
  await once(api,"listening");
  const origin = "http://127.0.0.1:"+api.address().port;
  const res = await fetch(origin+"/settings?enabled=true&frequency=0&distance=0",
    {method:"POST",headers:{origin}});
  assert.ok(res.ok);
  const result = await played;
  console.log(result);
  assert.equal(result.command,"ffplay");
  assert.match(result.file,/\.mp3$/i);
  assert.equal(result.code,0);
});
