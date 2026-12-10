import { useEffect, useState } from 'react';
import { api } from '../api';
import { post } from './MotionTasks';
import { FaceEnrollment } from './FaceControls';

const CAMERAS = {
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
        if (active) timer = setTimeout(poll, 850);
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
  const [sources, setSources] = useState(['right_head']);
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
