import assert from 'node:assert/strict';
import test from 'node:test';
import { splitRoom } from '../src/vendor/nav/utils/splitRoom.js';

test('split reassigns only the selected room on one side of the line', () => {
  const pixels = [3, 3, 3, 8, 3, 3, 3, 8, 3, 3, 3, 8];
  assert.deepEqual(splitRoom(pixels, 4, 3, 9, { cellX: 1, cellY: 0 }, { cellX: 1, cellY: 2 }),
    [9, 3, 3, 8, 9, 3, 3, 8, 9, 3, 3, 8]);
  assert.equal(pixels[0], 3);
  assert.equal(splitRoom(pixels, 4, 3, 9, { cellX: 0, cellY: 0 }, { cellX: 0, cellY: 2 }), null);
});
