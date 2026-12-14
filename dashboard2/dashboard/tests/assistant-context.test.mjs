import assert from "node:assert/strict";
import test from "node:test";
import { describeRobot } from "../src/assistant-context.js";

test("assistant groups observed labels by camera and limits private fields", () => {
  const report = describeRobot({ state: "Patrolling", battery: 70, task: {
    kind: "route", state: "driving", goal: { error_code: 102 }, map_update: {state: "observing"},
  }, perception: { observations: [
    {source: "left_head", label: "person", face_match: {name: "Private name"}},
    {source: "left_head", label: "person"}, {source: "right_head", label: "chair"},
  ] } });
  assert.match(report, /left head estimates: person\./);
  assert.match(report, /right head estimates: chair/);
  assert.match(report, /Nav2 code: 102/);
  assert.doesNotMatch(report, /Private name/);
});
