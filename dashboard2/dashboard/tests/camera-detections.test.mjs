import assert from "node:assert/strict";
import test from "node:test";
import { boxesForVideo, cameraFrameStamp, rotatedBox } from "../src/videoBoxGeometry.mjs";

test("video boxes use only fresh observations from the displayed ROS topic", () => {
  const observation = { source: "right_head", stamp: 12.2 };
  const frame = { stamp: cameraFrameStamp({ stamp: { sec: 12, nanosec: 500_000_000 } }) };
  assert.deepEqual(boxesForVideo(undefined, "right_head", frame), []);
  assert.deepEqual(boxesForVideo([
    observation,
    { ...observation, source: "center_head" },
    { ...observation, stamp: 2 },
    { ...observation, stamp: 13 },
  ], "right_head", frame), [observation]);
  assert.deepEqual(boxesForVideo([observation], "right_head", { stamp: cameraFrameStamp() }), []);
});

test("the overlay rotates and clips boxes in the camera image coordinate system", () => {
  const box = [10, 10, 50, 25];
  assert.deepEqual(rotatedBox(box, [100, 50], 90), [0.5, 0.1, 0.3, 0.4]);
  assert.deepEqual(rotatedBox([-10, 0, 25, 25], [100, 50], -90), [0, 0.75, 0.5, 0.25]);
  assert.equal(rotatedBox([30, 30, 25, 25], [100, 50]), null);
});
