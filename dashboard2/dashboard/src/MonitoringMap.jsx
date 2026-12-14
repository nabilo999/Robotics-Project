import React, { useEffect, useMemo, useRef, useState } from "react";
import { Map as MapIcon, Radar } from "lucide-react";
import MapImage from "./MapImage";
import { api } from "./vendor/nav/api";
import MapViewer from "./vendor/nav/components/MapViewer";
import { useRosTopic } from "./vendor/nav/hooks/useRosTopic";
import { useSavedMapGrid } from "./vendor/nav/hooks/useSavedMapGrid";
import {
  lookupPose, poseToXYYaw, robotPoseFromTf, scanPointsInMap,
  tfBufferToMessage, updateTfBuffer,
} from "./vendor/nav/utils/tf";

export default function MonitoringMap({ saved, onChooseMap, rosURL, live, peerMap, peerPose, observations = [] }) {
  const [landmarks, setLandmarks] = useState([]);
  useEffect(() => {
    setLandmarks([]);
    if (!saved) return undefined;
    const controller = new AbortController();
    const update = () => api(`/api/maps/${encodeURIComponent(saved)}/landmarks`, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setLandmarks(result.landmarks || []); })
      .catch(() => {});
    update();
    const timer = setInterval(update, 3000);
    return () => { clearInterval(timer); controller.abort(); };
  }, [saved]);
  const detections = useMemo(() => [
    ...landmarks.map((item) => ({ ...item, kind: "landmark", map_xy: [item.x, item.y] })),
    ...(live ? observations : []),
  ], [landmarks, observations, live]);
  const tfBuffer = useRef(new Map());
  const { grid: savedGrid } = useSavedMapGrid(saved, live);
  const [clock, setClock] = useState(Date.now);
  const { data: map, connected } = useRosTopic(rosURL, "/map", "nav_msgs/OccupancyGrid", {
    enabled: live, serverThrottleMs: 1000, compression: "cbor",
  });
  const { data: filtered } = useRosTopic(rosURL, "/scan_filtered", "sensor_msgs/LaserScan", {
    enabled: live, serverThrottleMs: 200,
  });
  const { data: raw } = useRosTopic(rosURL, "/scan", "sensor_msgs/LaserScan", {
    enabled: live && !filtered, serverThrottleMs: 200,
  });
  const scan = filtered || raw;
  const { data: tf } = useRosTopic(rosURL, "/tf", "tf2_msgs/TFMessage", {
    enabled: live, serverThrottleMs: 100,
  });
  const { data: fixed } = useRosTopic(rosURL, "/tf_static", "tf2_msgs/TFMessage", { enabled: live });
  const { data: amcl } = useRosTopic(rosURL, "/amcl_pose", "geometry_msgs/PoseWithCovarianceStamped", { enabled: live });
  const samples = useRef({ poseAt: 0, scanAt: 0 });

  useEffect(() => {
    if (!live || !connected) {
      tfBuffer.current.clear();
      samples.current = { poseAt: 0, scanAt: 0 };
      return;
    }
    const timer = setInterval(() => setClock(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [live, connected]);
  useEffect(() => {
    if (!live || !connected) return;
    if (fixed) updateTfBuffer(tfBuffer.current, fixed);
  }, [fixed, live, connected]);
  useEffect(() => {
    if (!live || !connected || !tf) return;
    updateTfBuffer(tfBuffer.current, tf);
    const now = Date.now();
    if (tf.transforms?.some((item) => item.header?.frame_id?.replace(/^\//, "") === "map")) {
      samples.current.poseAt = now;
    }
    setClock(now);
  }, [tf, live, connected]);
  useEffect(() => {
    if (scan && live && connected) samples.current.scanAt = Date.now();
  }, [scan, live, connected]);

  const transform = useMemo(() => tfBufferToMessage(tfBuffer.current), [tf, fixed, clock]);
  const freshPose = live && connected && clock - samples.current.poseAt < 6000;
  const freshScan = live && connected && clock - samples.current.scanAt < 6000;
  const rosPose = freshPose ? robotPoseFromTf(transform) : null;
  const amclPose = freshPose && amcl?.pose?.pose;
  const pose = rosPose || poseToXYYaw(amclPose) || (peerPose ? poseToXYYaw({
    position: peerPose.translation, orientation: peerPose.rotation,
  }) : null);
  const points = useMemo(() => {
    const scanner = freshScan && freshPose && lookupPose(transform, scan?.header?.frame_id);
    return scanner ? scanPointsInMap(scan, scanner) : null;
  }, [freshScan, freshPose, scan, transform]);
  const grid = (live && connected && map?.data?.length && typeof map.data !== "string" ? map : null)
    || peerMap || savedGrid;

  return (
    <section className="monitor-card monitor-map">
      <h2>LiDAR map</h2>
      <div className="monitor-feed monitor-map-feed">
        {grid ? (
          <MapViewer grid={grid} scanPoints={points} robotPose={pose} detections={detections} showDock={false} />
        ) : saved ? (
          <MapImage name={saved} />
        ) : (
          <div className="monitor-empty">
            <MapIcon size={26} aria-hidden="true" />
            {onChooseMap ? <button type="button" className="secondary" onClick={onChooseMap}>Choose map</button> : "No map loaded"}
          </div>
        )}
      </div>
      {(grid || saved) && <div className="monitor-map-selection">
        {saved && <strong>{saved}</strong>}
        {onChooseMap && <button type="button" className="secondary" onClick={onChooseMap}>Choose map</button>}
      </div>}
      <div className="monitor-map-status">
        <Radar size={14} aria-hidden="true" />
        {freshScan ? "LiDAR live" : "LiDAR unavailable"} · {pose ? "Localized" : "No live position"}
      </div>
    </section>
  );
}
