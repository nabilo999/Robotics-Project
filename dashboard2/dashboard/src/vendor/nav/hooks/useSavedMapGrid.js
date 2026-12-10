import { useEffect, useState } from 'react';
import { api } from '../api';

function occupancyGridFromLayer(layer) {
  const { width, height, pixels, resolution, origin, negate, mode } = layer;
  // Saved images start at the top left. The map viewer expects ROS grid rows
  // starting at the bottom left and occupancy values between -1 and 100.
  const data = Int8Array.from(pixels, (_, index) => {
    const row = Math.floor(index / width);
    const pixel = pixels[(height - 1 - row) * width + index % width];
    if (mode === 'raw') return pixel <= 100 ? pixel : -1;
    const occupancy = (negate ? pixel : 255 - pixel) / 255;
    if (occupancy > layer.occupied_thresh) return 100;
    if (occupancy < layer.free_thresh) return 0;
    if (mode === 'scale') {
      return Math.round(100 * (occupancy - layer.free_thresh)
        / (layer.occupied_thresh - layer.free_thresh));
    }
    return -1;
  });
  return { pixels: data, width, height, resolution, origin };
}

export function useSavedMapGrid(mapName, enabled = true) {
  const [savedMap, setSavedMap] = useState(null);
  const [savedMapError, setSavedMapError] = useState(null);
  useEffect(() => {
    if (!enabled || !mapName) return undefined;
    const controller = new AbortController();
    setSavedMapError(null);
    api(`/api/maps/${encodeURIComponent(mapName)}/layer/occupancy`, { signal: controller.signal })
      .then((layer) => {
        if (controller.signal.aborted) return;
        setSavedMap({ name: mapName, grid: occupancyGridFromLayer(layer) });
      })
      .catch(() => {
        if (!controller.signal.aborted) setSavedMapError(mapName);
      });
    return () => controller.abort();
  }, [enabled, mapName]);
  return { grid: savedMap?.name === mapName ? savedMap.grid : null, failed: savedMapError === mapName };
}
