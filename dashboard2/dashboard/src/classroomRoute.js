export { QuipMemory } from "../quip-policy.js";

// Dashboard 3 presentation.py pixel centers. Only valid on the bundled classroom image.
const front = [747,279];
export const routes = {
  hallway: [front,[800,261],[798,200],[850,118],[840,96],[817,94],[705,243],[680,278],[694,293],[708,303],front],
  inspection: [front,[760,317],front],
  slow_start: 7, slow_end: 9
};

export function position(points, fraction, slowStart, slowEnd) {
  const lengths = points.slice(1).map(([x, y], i) => {
    const length = Math.hypot(x - points[i][0], y - points[i][1]);
    return i >= slowStart && i < slowEnd ? length * 4 : length;
  });
  let remaining = fraction * lengths.reduce((total, distance) => total + distance, 0);
  for (const [i, length] of lengths.entries()) {
    if (remaining <= length) {
      const point = points[i].map((value, axis) => value + (points[i + 1][axis] - value) * remaining / length);
      return { point, segment: i };
    }
    remaining -= length;
  }
  return { point: points.at(-1), segment: lengths.length - 1 };
}
