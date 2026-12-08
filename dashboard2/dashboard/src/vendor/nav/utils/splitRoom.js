export function splitRoom(pixels, width, roomId, newRoomId, start, end) {
  const dx = end.cellX - start.cellX;
  const dy = end.cellY - start.cellY;
  if (dx === 0 && dy === 0) return null;
  let retained = 0;
  let reassigned = 0;
  const next = pixels.map((value, index) => {
    if (value !== roomId) return value;
    const x = index % width;
    const y = Math.floor(index / width);
    if (dx * (y - start.cellY) - dy * (x - start.cellX) > 0) {
      reassigned++;
      return newRoomId;
    }
    retained++;
    return value;
  });
  return retained && reassigned ? next : null;
}
