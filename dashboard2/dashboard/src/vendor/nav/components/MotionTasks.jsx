import { useEffect, useId, useState } from 'react';
import { api } from '../api';

export function post(path, body = {}) {
  return api(path, { method: 'POST', body: JSON.stringify(body) });
}

export function useAutomation(enabled) {
  const [task, setTask] = useState(null);
  useEffect(() => {
    if (!enabled) {
      setTask(null);
      return;
    }
    let current = true;
    let timer;
    async function poll() {
      try {
        const result = await api('/api/automation');
        if (current) setTask(result);
      } catch {
        if (current) setTask(null);
      } finally {
        if (current) timer = setTimeout(poll, 800);
      }
    }
    poll();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [enabled]);
  return [task, setTask];
}

export function GoalResult({ goal }) {
  if (!goal) return null;
  const status = goal.status == null ? '' : ` · Action status ${goal.status}`;
  const code = goal.error_code == null ? '' : ` · Nav2 error ${goal.error_code}`;
  return (
    <p className="cp-hint" role="status">
      {goal.error_msg || goal.state}{status}{code}
      {goal.stop_reason && <> · {goal.stop_reason}</>}
      {goal.nav2_logs?.map((entry, index) => <span key={index}><br />{entry.node} · {entry.message}</span>)}
      {goal.transforms && Object.entries(goal.transforms).map(([frames, result]) =>
        <span key={frames}><br />{frames} · {result}</span>)}
      {goal.stop_confirmed && <> · Stop confirmed by odometry.</>}
      {goal.id && <><br />Goal {goal.id}</>}
    </p>
  );
}

export function PatrolMapStatus({ update }) {
  if (!update) return null;
  return <p role="status">Saved LiDAR map · {update.state}
    {update.scans != null && ` · ${update.scans} scans`}
    {update.marked != null && ` · ${update.marked} cells added, ${update.cleared} cleared, ${update.pending} awaiting another patrol`}
    {update.detail && ` · ${update.detail}`}
    {update.state === "saved" && " · Restart Navigation to use the saved revision."}
  </p>;
}

export function RouteControls({ ready, locations, mapName, task, onTask, onError }) {
  const locationField = useId();
  const [stops, setStops] = useState([]);
  const [selected, setSelected] = useState('');
  const [maintainMap, setMaintainMap] = useState(true);
  const [pending, setPending] = useState(false);
  useEffect(() => {
    setStops([]);
    setSelected('');
  }, [mapName]);
  const choices = locations.map((loc, i) => ({ ...loc, id: loc.id || `legacy-${i}` }));
  const route = task?.kind === 'route' && task.map_name === mapName ? task : null;
  const driving = route?.state === 'driving';
  const active = driving ? route.stops[route.index] : null;
  const availableStops = stops.every((id) => choices.some((option) => option.id === id));

  function move(index, delta) {
    const next = [...stops];
    [next[index], next[index + delta]] = [next[index + delta], next[index]];
    setStops(next);
  }

  async function send(path, body) {
    setPending(true);
    try {
      onTask(await post(path, body));
    } catch (err) {
      onError(err.message);
    } finally {
      setPending(false);
    }
  }

  return (
    <details className="cp-sect">
      <summary className="cp-sect__title">Route from saved places</summary>
      <label className="cp-form__label" htmlFor={locationField}>Saved location</label>
      <select id={locationField} value={selected} onChange={(event) => setSelected(event.target.value)} disabled={driving}>
        <option value="">Choose a location</option>
        {choices.map((loc) => <option key={loc.id} value={loc.id}>{loc.name}</option>)}
      </select>
      <button className="btn sm" disabled={!selected || driving} onClick={() => setStops([...stops, selected])}>Add stop</button>
      <ol className="route-stops">
        {stops.map((id, i) => (
          <li key={`${i}-${id}`}>
            <span>{choices.find((loc) => loc.id === id)?.name || 'Removed location'}</span>
            <button className="btn sm" aria-label={`Move stop ${i + 1} earlier`} disabled={driving || i === 0} onClick={() => move(i, -1)}>↑</button>
            <button className="btn sm" aria-label={`Move stop ${i + 1} later`} disabled={driving || i === stops.length - 1} onClick={() => move(i, 1)}>↓</button>
            <button className="btn sm" aria-label={`Remove stop ${i + 1}`} disabled={driving} onClick={() => setStops(stops.filter((_, j) => i !== j))}>×</button>
          </li>
        ))}
      </ol>
      <label className="field"><input type="checkbox" checked={maintainMap} disabled={driving}
        onChange={(event) => setMaintainMap(event.target.checked)} /> Update saved LiDAR map</label>
      <div className="cp-cmds">
        <button className="btn primary" disabled={!ready || pending || driving || !stops.length || !availableStops}
          onClick={() => send('/api/navigation/route', { map_name: mapName, location_ids: stops, ...(!maintainMap && { maintain_map: false }) })}>Start route</button>
        <button className="btn danger" disabled={pending || (!driving && route?.state !== 'stop_unconfirmed')}
          onClick={() => send('/api/navigation/cancel')}>Cancel route</button>
      </div>
      {active && <p role="status">Stop {route.index + 1} of {route.stops.length} · {active.name}</p>}
      <PatrolMapStatus update={route?.map_update} />
      {route?.reason && <p role="status">{route.reason}</p>}
      {route?.results?.length > 0 && (
        <ol>{route.results.map((goal, i) => <li key={goal.id || i}>{goal.target.name}<GoalResult goal={goal} /></li>)}</ol>
      )}
    </details>
  );
}

const rectangle = (value) => value.trim().split(/[\s,]+/).map(Number);

export function AutoMapControls({ name, task, onTask, onError, onRefresh, onSaved, robot }) {
  const [duration, setDuration] = useState(3);
  const [pause, setPause] = useState(1);
  const [bounds, setBounds] = useState('');
  const [keepouts, setKeepouts] = useState('');
  const [armScan, setArmScan] = useState(false);
  const [pending, setPending] = useState(false);
  const active = task?.kind === 'auto' && ['starting', 'exploring', 'paused', 'saving', 'save_failed', 'stop_unconfirmed'].includes(task.state);
  const ready = robot?.readiness;

  useEffect(() => {
    if (task?.kind === 'auto' && task.state === 'saved' && task.saved_map?.name) {
      onSaved(task.saved_map.name);
    }
  }, [task?.saved_map?.name, task?.state]);

  async function send(action, body) {
    setPending(true);
    try {
      onTask(await post(`/api/mapping/auto/${action}`, body));
      await onRefresh();
    } catch (err) {
      onError(err.message);
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="panel auto-map">
      <h2>Auto Map</h2>
      {!active && (
        <form onSubmit={(event) => {
          event.preventDefault();
          send('start', {
            name: name.trim().replace(/[^\p{L}\p{N}_-]/gu, '_'), minutes: Number(duration),
            bounds: rectangle(bounds), keepouts: keepouts.trim() ? keepouts.trim().split('\n').map(rectangle) : [],
            ...(armScan && { arm_scan: true }),
          });
        }}>
          <label className="field">Duration (min)
            <input required type="number" min="0.1" max="120" step="any" value={duration} onChange={(event) => setDuration(event.target.value)} />
          </label>
          <label className="field">Exploration bounds (m)
            <input required placeholder="-1, -1, 3, 3" value={bounds} onChange={(event) => setBounds(event.target.value)} />
          </label>
          <label className="field">Keepout areas (optional)
            <textarea rows="2" placeholder="One rectangle per line" value={keepouts} onChange={(event) => setKeepouts(event.target.value)} />
          </label>
          <p className="cp-hint">Enter each rectangle as x min, y min, x max, y max in meters from the map origin.</p>
          <label className="field"><input type="checkbox" checked={armScan}
            onChange={(event) => setArmScan(event.target.checked)} /> Scan with the wrist camera at stops</label>
          {armScan && <p>The base stops and the arm stays retracted while the lift and wrist move.</p>}
          {ready?.runstop_engaged !== false
            ? <p role="status">{ready?.runstop_engaged ? 'Runstop engaged. Check that the area is clear before releasing it for motion.' : 'Waiting for Runstop status.'}</p>
            : (!ready?.homed || !ready?.stowed) && <p>Home and stow Stretch before mapping.</p>}
          {ready?.action_error && <p role="alert">{ready.action_error}</p>}
          <div className="cp-cmds">
            <button type="button" className="btn" disabled={pending || ready?.homed || ready?.busy || ready?.runstop_engaged !== false} onClick={() => robot.home()}>Home</button>
            <button type="button" className="btn" disabled={pending || !ready?.homed || ready?.stowed || ready?.busy || ready?.runstop_engaged !== false} onClick={() => robot.stow()}>Stow</button>
            <button className="btn primary" disabled={pending || ready?.busy || !name.trim() || !ready?.homed || !ready?.stowed || ready?.runstop_engaged !== false}>Start Auto Map</button>
          </div>
        </form>
      )}
      {task?.kind === 'auto' && <>
        <p role="status">{task.map_name} · {task.state.replaceAll('_', ' ')}{active && ` · ${task.remaining_seconds}s remaining`}</p>
        {task.state === 'paused' && <p>{task.pause_remaining_seconds > 0 ? `Pause ends in ${task.pause_remaining_seconds}s` : 'Ready to resume.'}</p>}
        {task.reason && <p>{task.reason}</p>}
        {task.arm_scan && <p role="status">Arm scan · {task.arm_scan.state} · {task.arm_scan.images} frames captured</p>}
        {task.saved_map?.arm_scan_error && <p role="alert">{task.saved_map.arm_scan_error}</p>}
        {task.save_error && <p role="alert">{task.save_error}</p>}
        {active && <GoalResult goal={task.goal} />}
      </>}
      {active && (
        <div className="cp-cmds">
          <label className="field">Pause minutes
            <input type="number" min="0.1" max="120" step="any" value={pause} onChange={(event) => setPause(event.target.value)} />
          </label>
          <button className="btn" disabled={pending || !['starting', 'exploring', 'paused'].includes(task.state) || !Number(pause)}
            onClick={() => send('pause', { minutes: Number(pause) })}>Pause</button>
          <button className="btn" disabled={pending || task.state !== 'paused' || task.pause_remaining_seconds > 0}
            onClick={() => send('resume')}>Resume</button>
          <button className="btn primary" disabled={pending} onClick={() => send('stop')}>
            {task.state === 'save_failed' ? 'Retry save' : 'Stop & Save'}
          </button>
          {task.state === 'save_failed' && <button className="btn danger" disabled={pending}
            onClick={() => { if (window.confirm('Discard the unsaved map?')) send('discard'); }}>Discard unsaved map</button>}
        </div>
      )}
    </section>
  );
}
