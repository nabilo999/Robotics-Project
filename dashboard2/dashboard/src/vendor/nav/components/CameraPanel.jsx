import { useEffect, useRef, useState } from 'react';
import { Video } from 'lucide-react';
import { CameraPicker, CameraTiles, useCameraView } from '../../../CameraViews';
import CameraDetections from '../../../CameraDetections.jsx';
import { boxesForVideo, cameraFrameStamp } from '../../../videoBoxGeometry.mjs';
import { api } from '../api';
import { useRosTopic } from '../hooks/useRosTopic';

function drawRectifiedFrame(canvas, frame) {
  const { width, height, step, encoding } = frame;
  const channels = { mono8: 1, rgb8: 3, bgr8: 3 }[encoding];
  if (!channels || !width || !height || step < width * channels) return false;
  const bytes = typeof frame.data === 'string'
    ? Uint8Array.from(atob(frame.data), (character) => character.charCodeAt(0)) : frame.data;
  if (bytes.length < step * height) return false;
  const pixels = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const input = y * step + x * channels;
      const output = (y * width + x) * 4;
      pixels[output] = bytes[input + (encoding === 'bgr8' ? 2 : 0)];
      pixels[output + 1] = bytes[input + (channels === 1 ? 0 : 1)];
      pixels[output + 2] = bytes[input + (encoding === 'rgb8' ? 2 : 0)];
      pixels[output + 3] = 255;
    }
  }
  canvas.width = width;
  canvas.height = height;
  canvas.getContext('2d').putImageData(new ImageData(pixels, width, height), 0, 0);
  return true;
}

function RosCamera({ rosbridgeUrl, camera, grid, observations }) {
  const [painted, setPainted] = useState(null);
  const canvasRef = useRef(null);
  const staleTimer = useRef(null);
  const raw = camera.message_type === 'sensor_msgs/Image';
  const { data: frame, error } = useRosTopic(rosbridgeUrl, camera.topic, camera.message_type || 'sensor_msgs/CompressedImage', {
    serverThrottleMs: raw ? 200 : grid ? 125 : 65,
    compression: 'cbor',
    maxResubscribes: 30,
  });

  const queue = useRef(null);
  useEffect(() => {
    const decoder = { latest: null, busy: false, closed: false };
    queue.current = decoder;
    setPainted(null);
    return () => { decoder.closed = true; clearTimeout(staleTimer.current); };
  }, [camera.id, camera.topic]);

  useEffect(() => {
    if (!frame?.data) return;
    const decoder = queue.current;
    decoder.latest = frame;
    if (decoder.busy) return;
    decoder.busy = true;
    async function paint() {
      while (decoder.latest && !decoder.closed) {
        const current = decoder.latest;
        decoder.latest = null;
        const canvas = canvasRef.current;
        try {
          if (raw) {
            if (!drawRectifiedFrame(canvas, current)) continue;
          } else {
            const data = typeof current.data === 'string'
              ? Uint8Array.from(atob(current.data), (character) => character.charCodeAt(0))
              : new Uint8Array(current.data);
            const mime = (current.format || '').includes('png') ? 'image/png' : 'image/jpeg';
            const url = URL.createObjectURL(new Blob([data], { type: mime }));
            const image = new Image();
            try {
              image.src = url;
              await image.decode();
            } finally {
              URL.revokeObjectURL(url);
            }
            if (decoder.closed) break;
            const rotation = (camera.rotate_deg || 0) * Math.PI / 180;
            const sideways = Math.abs(camera.rotate_deg || 0) % 180 === 90;
            const width = sideways ? image.height : image.width;
            const height = sideways ? image.width : image.height;
            if (canvas.width !== width) canvas.width = width;
            if (canvas.height !== height) canvas.height = height;
            const ctx = canvas.getContext('2d');
            ctx.setTransform(1, 0, 0, 1, width / 2, height / 2);
            ctx.rotate(rotation);
            ctx.drawImage(image, -image.width / 2, -image.height / 2);

          }
          setPainted({ width: canvas.width, height: canvas.height, stamp: cameraFrameStamp(current.header) });
          clearTimeout(staleTimer.current);
          staleTimer.current = setTimeout(() => setPainted(null), 2500);
        } catch {
          // A malformed frame must never stall the latest-frame queue.
        }
      }
      decoder.busy = false;
    }
    paint();
  }, [frame, camera.rotate_deg, raw]);

  const boxes = painted && !error ? boxesForVideo(observations, camera.id, painted) : [];
  return (
    <div className="camera-tile__view">
      <canvas ref={canvasRef} hidden={!painted || !!error} role="img" aria-label={`${camera.label} live video`} />
      {(!painted || error) && <p>{error ? 'Camera connection unavailable' : 'Waiting for video…'}</p>}
      {boxes.length > 0 && <CameraDetections observations={boxes} rotation={camera.rotate_deg}
        width={painted.width} height={painted.height} compact={grid} />}
    </div>
  );
}

export function TeleoperationCameraGrid({ rosbridgeUrl }) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api('/api/camera/status', { signal: controller.signal }).then(setStatus, () => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, []);
  if (!status) return <p role="status">{error ? 'Camera list unavailable.' : 'Loading cameras…'}</p>;

  // The managed Web Teleoperation service owns these devices and already publishes the raw feeds.
  return <CameraTiles cameras={status.streams || []} selected="all"
    renderCamera={(camera) => <RosCamera rosbridgeUrl={rosbridgeUrl} camera={camera} grid />} />;
}

export default function CameraPanel({ rosbridgeUrl, onError, observations = [] }) {
  const [status, setStatus] = useState(null);
  const [pending, setPending] = useState(null);
  const [minimized, setMinimized] = useState(false);
  const [selected, select] = useCameraView('navigation', 'right_head');
  const [showBoxes, setShowBoxes] = useState(true);

  // The dock discovery process can borrow the head camera and later restore it.
  useEffect(() => {
    if (pending) return undefined;
    const controller = new AbortController();
    let timer;
    const poll = async () => {
      try {
        const next = await api('/api/camera/status', { signal: controller.signal });
        if (!controller.signal.aborted) setStatus(next);
      } catch {
        // Preserve the view during a transient status failure.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 3000);
      }
    };
    poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [pending]);

  async function changeCamera(action) {
    setPending(action);
    try {
      const next = await api(`/api/camera/${action}`, { method: 'POST', body: '{}' });
      setStatus(next);
      if (action === 'start') setMinimized(false);
    } catch (error) {
      onError?.(error.message);
    } finally {
      setPending(null);
    }
  }

  if (!status?.running) {
    return (
      <button type="button" className="cam-fab" disabled={!!pending} onClick={() => changeCamera('start')}>
        {pending === 'start' ? <span className="spinner" /> : <Video size={14} aria-hidden="true" />}
        {pending === 'start' ? 'Starting cameras…' : 'Camera'}
      </button>
    );
  }

  const cameras = status.streams?.length ? status.streams : status.topic
    ? [{ id: 'right_head', label: status.label || 'Head camera', topic: status.topic, rotate_deg: status.rotate_deg }]
    : [];
  const view = selected === 'all' || cameras.some((camera) => camera.id === selected)
    ? selected : cameras[0]?.id;

  return (
    <div className={`cam-panel${minimized ? ' cam-panel--min' : view === 'all' ? ' cam-panel--all' : ''}`}>
      <div className="cam-panel__head">
        {minimized || cameras.length < 2 ? <span className="cam-panel__title">Cameras on</span>
          : <CameraPicker cameras={cameras} selected={view} onSelect={select} />}
        <button type="button" className="cam-panel__btn"
          aria-label={minimized ? 'Expand camera view' : 'Minimize camera view'}
          onClick={() => setMinimized(!minimized)}>{minimized ? '＋' : '−'}</button>
        <button type="button" className="cam-panel__btn" aria-label="Stop cameras" disabled={!!pending}
          onClick={() => changeCamera('stop')}>✕</button>
      </div>
      {!minimized && <>
        {status.head_error && <p role="status">{status.head_error}</p>}
        {status.head_fallback && !status.head_error && <p role="status">Using the right head camera in compatibility mode.</p>}
        <label className="camera-boxes-toggle">
          <input type="checkbox" checked={showBoxes} onChange={(event) => setShowBoxes(event.target.checked)} />
          Show detections on video
        </label>
        <CameraTiles cameras={cameras} selected={view}
          renderCamera={(camera, grid) => camera.available === false
            ? <div className="camera-tile__view"><p>Camera feed unavailable</p></div>
            : <RosCamera rosbridgeUrl={rosbridgeUrl} camera={camera}
                grid={grid} observations={showBoxes ? observations : []} />} />
      </>}
    </div>
  );
}
