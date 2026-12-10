import assert from "node:assert/strict";
import { Readable } from "node:stream";
import test from "node:test";

test("assistant sends bounded local messages and rejects cross-origin requests", async (t) => {
  process.env.STRETCH_CHAT_MODEL = "fixture-local";
  const { localAssistantPlugin } = await import("../local-assistant-plugin.js");
  let middleware;
  localAssistantPlugin().configureServer({
    middlewares: { use: (_path, handler) => { middleware = handler; } },
  });
  const fetchMock = t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(url, "http://127.0.0.1:11434/api/chat");
    const body = JSON.parse(options.body);
    assert.equal(body.model, "fixture-local");
    assert.equal(body.stream, false);
    assert.equal(body.messages.at(-1).content, "Where is the lab?");
    assert.equal(body.messages[0].role, "system");
    return { ok: true, json: async () => ({ message: { content: "Check the map by the door." } }) };
  });
  function request(origin) {
    const req = Object.assign(Readable.from([JSON.stringify({ messages: [
      { role: "user", content: "Where is the lab?" },
    ] })]), { url: "/chat", method: "POST", headers: { host: "localhost:5185", origin } });
    return new Promise((resolve) => {
      let code;
      middleware(req, {
        writeHead: (status) => { code = status; },
        end: (body) => resolve({ code, ...JSON.parse(body) }),
      });
    });
  }
  assert.equal((await request("http://localhost:5184")).code, 403);
  assert.deepEqual(await request("http://localhost:5185"), { code: 200, reply: "Check the map by the door." });
  assert.equal(fetchMock.mock.callCount(), 1);
});
