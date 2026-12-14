import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { post } from './MotionTasks';
import { FaceEnrollment } from './FaceControls';

export const CAMERAS = {
  right_head: 'Right head camera',
  left_head: 'Left head camera',
  center_head: 'Center head camera',
  left_gripper: 'Left gripper camera',
  right_gripper: 'Right gripper camera',
  head_stereo: 'Head stereo pair',
};

const ACCESS = { allowed: 'Allowed by room policy', barred: 'Barred by room policy', review: 'Room access unverified' };

export function DetectionList({ observations }) {
  if (!observations.length) return null;
  return (
    <ul>{observations.map((item, i) => (
      <li key={i} role={item.kind === 'weapon' || item.room_access === 'barred' ? 'alert' : undefined}>
        {item.kind === 'weapon' ? `Possible weapon · ${item.label}` : item.face_match?.name || item.label}
        {' · '}{CAMERAS[item.source] || item.source} · {item.zone}
        {item.room_access && ` · ${ACCESS[item.room_access]}`}
        {item.confidence != null && ` · ${Math.round(item.confidence * 100)}%`}
      </li>
    ))}</ul>
  );
}

export function DetectionPopups({ observations }) {
  const [notices, setNotices] = useState([]);
  const lastSeen = useRef(new Map());
  useEffect(() => {
    const now = Date.now();
    const groups = new Map();
    for (const observation of observations || []) {
      if (!['face', 'object'].includes(observation.kind)) continue;
      const label = observation.kind === 'face' ? 'Face' : observation.label;
      if (typeof label !== 'string' || !label.trim() || !CAMERAS[observation.source]) continue;
      if (!groups.has(label)) groups.set(label, new Set());
      groups.get(label).add(CAMERAS[observation.source]);
    }
    const next = [];
    for (const [label, cameras] of groups) {
      const previous = lastSeen.current.get(label) || new Map();
      if ([...cameras].some((camera) => now - (previous.get(camera) || 0) > 8000)) {
        next.push({ label, cameras: [...cameras], until: now + 6000 });
      }
      for (const camera of cameras) previous.set(camera, now);
      lastSeen.current.set(label, previous);
    }
    for (const [label, watched] of lastSeen.current) {
      for (const [camera, time] of watched) {
        if (now - time > 8000) watched.delete(camera);
      }
      if (!watched.size) lastSeen.current.delete(label);
    }
    if (next.length) {
      const priority = ({ label }) => label === 'Person' || label === 'person' || label === 'Face' ? 1 : 0;
      next.sort((a, b) => priority(a) - priority(b));
      setNotices((older) => [...older.filter(({ label }) => !next.some((notice) => notice.label === label)), ...next].slice(-4));
    }
  }, [observations]);
  useEffect(() => {
    if (!notices.length) return undefined;
    const nextExpiry = Math.min(...notices.map(({ until }) => until));
    const timer = setTimeout(() => setNotices((current) => current.filter(({ until }) => until > Date.now())),
      Math.max(10, nextExpiry - Date.now()));
    return () => clearTimeout(timer);
  }, [notices]);
  return <div className="detection-popups" aria-live="polite" aria-atomic="false">
    {notices.map(({ label, cameras }) => <div key={label} className="detection-popup">
      <strong>{label} detected</strong><span>{cameras.join(', ')}</span>
    </div>)}
  </div>;
}

export function usePerception(enabled) {
  const [result, setResult] = useState(null);
  useEffect(() => {
    if (!enabled) {
      setResult(null);
      return;
    }
    let active = true;
    let timer;
    async function poll() {
      try {
        const status = await api('/api/perception', { signal: AbortSignal.timeout(1800) });
        if (active) setResult(status);
      } catch {
        if (active) setResult(null);
      } finally {
        if (active) timer = setTimeout(poll, 450);
      }
    }
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [enabled]);
  return [result, setResult];
}

export default function PerceptionControls({ result, onResult, show, onShow, onError }) {
  const [sources, setSources] = useState(['right_head', 'left_head', 'center_head', 'left_gripper', 'right_gripper', 'head_stereo']);
  const [faceId, setFaceId] = useState(false);
  const [weapons, setWeapons] = useState(false);
  const [pending, setPending] = useState(false);
  const running = result && !['off', 'error'].includes(result.state);
  const visible = show ? result?.observations || [] : [];

  async function toggle() {
    setPending(true);
    try {
      onResult(running ? await post('/api/perception/stop') : await post('/api/perception/start', {
        sources, face_id: faceId, weapon_alerts: weapons,
      }));
    } catch (err) {
      onError?.(err.message);
    } finally {
      setPending(false);
    }
  }
  return (
    <details className="cp-sect">
      <summary className="cp-sect__title">Camera detections</summary>
      <fieldset disabled={running || pending}>
        <legend>Camera sources</legend>
        {Object.entries(CAMERAS).map(([id, label]) => (
          <label className="field" key={id}>
            <input type="checkbox" checked={(running ? result.sources || [result.source] : sources).includes(id)}
              onChange={() => setSources(sources.includes(id) ? sources.filter((item) => item !== id) : [...sources, id])} />
            {label}
          </label>
        ))}
        <label className="field"><input type="checkbox" checked={running ? result.face_id : faceId}
          disabled={!result?.face_models_configured} onChange={(event) => setFaceId(event.target.checked)} /> Identify enrolled faces</label>
        <label className="field"><input type="checkbox" checked={running ? result.weapon_alerts : weapons}
          disabled={!result?.weapon_bundle_configured} onChange={(event) => setWeapons(event.target.checked)} /> Review possible weapons</label>
      </fieldset>
      <button className="btn" disabled={pending || (!running && !sources.length)} onClick={toggle}>{running ? 'Stop detection' : 'Start detection'}</button>
      <label className="field"><input type="checkbox" checked={show} onChange={(event) => onShow(event.target.checked)} /> Show detection overlay</label>
      {result && <p className="cp-hint" role="status">{result.state}{result.error && ` · ${result.error}`}</p>}
      {result && <p className="cp-hint">
        {result.object_model_configured ? 'Person and object model configured.' : 'Set STRETCH_DETECTOR_WEIGHTS to enable person and object detection.'}
      </p>}
      {result?.workers && Object.entries(result.workers).map(([worker, message]) => (
        <p className="cp-hint" key={worker}>{worker} · {message}
          {result.inference_ms?.[worker] != null && ` · ${result.inference_ms[worker]} ms`}</p>
      ))}
      {!result?.weapon_bundle_configured && <p className="cp-hint">Set up the supplied detector bundle to enable weapon alerts.</p>}
      <FaceEnrollment available={result?.face_models_configured === true}
        cameras={Object.fromEntries((result?.sources || []).map((id) => [id, CAMERAS[id] || id]))} />
      <DetectionList observations={visible} />
    </details>
  );
}
