export function cameraFrameStamp(header) {
  const { sec, nanosec = 0 } = header?.stamp || {};
  return Number.isFinite(sec) ? sec + nanosec / 1e9 : null;
}

export function boxesForVideo(observations, camera, frame) {
  if (!Array.isArray(observations)) return [];
  return observations.filter((item) =>
    item.source === camera &&
    Number.isFinite(item.stamp) &&
    frame.stamp !== null &&
    frame.stamp - item.stamp >= -0.35 &&
    frame.stamp - item.stamp <= 1.8
  );
}

export function rotatedBox(box, frameSize, degrees = 0) {
  if (!box || !frameSize) return null;
  const [width, height] = frameSize;
  if (!width || !height || !box.every(Number.isFinite)) return null;
  const clamp = (value) => Math.min(1, Math.max(0, value));
  const [left, top, right, bottom] = box.map((value, index) => clamp(value / (index % 2 ? height : width)));
  if (right <= left || bottom <= top) return null;
  const rotation = (degrees % 360 + 360) % 360;
  if (rotation === 90) return [1 - bottom, left, bottom - top, right - left];
  if (rotation === 180) return [1 - right, 1 - bottom, right - left, bottom - top];
  if (rotation === 270) return [top, 1 - right, bottom - top, right - left];
  return [left, top, right - left, bottom - top];
}
