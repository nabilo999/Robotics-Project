import { rotatedBox } from "./videoBoxGeometry.mjs";

export default function CameraDetections({ observations, rotation, width, height, compact }) {
  const textSize = width * (compact ? 0.065 : 0.038);
  return (
    <svg className="camera-detections" viewBox={`0 0 ${width} ${height}`} role="img"
      aria-label="Live detections" preserveAspectRatio="xMidYMid meet">
      {observations.map((item, index) => {
        const box = rotatedBox(item.box, item.frame_size, rotation);
        if (!box) return null;
        const [left, top, boxWidth, boxHeight] = box.map((value, axis) => value * (axis % 2 ? height : width));
        const alert = item.kind === "weapon" || item.room_access === "barred";
        const label = item.kind === "weapon" ? `Possible ${item.label}`
          : item.face_match?.name || (item.label === "face presence" ? "Face" : item.label);
        const detail = item.room_access === "barred" ? `${label} · Barred` : label;
        const textWidth = Math.min(width, (detail.length + 2) * textSize * 0.62);
        const tagLeft = Math.min(left, width - textWidth);
        const tagTop = top < textSize * 1.3 ? top : top - textSize * 1.3;
        return (
          <g key={index} className={alert ? "camera-detection camera-detection--alert" : "camera-detection"}>
            <title>{detail}</title>
            <rect className="camera-detection__box" x={left} y={top} width={boxWidth} height={boxHeight}
              vectorEffect="non-scaling-stroke" />
            <rect className="camera-detection__tag" x={tagLeft} y={tagTop} width={textWidth} height={textSize * 1.3} />
            <text x={tagLeft + textSize * 0.23} y={tagTop + textSize} fontSize={textSize}>{detail}</text>
          </g>
        );
      })}
    </svg>
  );
}
