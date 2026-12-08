import React, { useEffect, useRef, useState } from "react";
import { api } from "./vendor/nav/api";
export default function MapImage({ name }) {
  const canvas = useRef(null),
    [ok, setOk] = useState(false);
  useEffect(() => {
    let live = true;
    setOk(false);
    if (name)
      api("/api/maps/" + encodeURIComponent(name) + "/layer/occupancy")
        .then(({ width, height, pixels }) => {
          if (!live) return;
          const el = canvas.current;
          el.width = width;
          el.height = height;
          const ctx = el.getContext("2d"),
            image = ctx.createImageData(width, height);
          pixels.forEach((v, i) => {
            const rgb =
              v < 65
                ? [55, 83, 108]
                : v > 235
                  ? [225, 238, 249]
                  : [245, 249, 252];
            image.data.set([...rgb, 255], i * 4);
          });
          ctx.putImageData(image, 0, 0);
          setOk(true);
        })
        .catch(() => {});
    return () => {
      live = false;
    };
  }, [name]);
  return (
    <div className="map-image">
      <canvas
        ref={canvas}
        hidden={!ok}
        aria-label={"Occupancy map of " + name}
      />
      {!ok && (
        <span>{name ? "Map preview unavailable" : "No map selected"}</span>
      )}
    </div>
  );
}
