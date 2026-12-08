import { useEffect, useState } from 'react';
import { api } from '../api';

const PATH = '/api/navigation/clearance';

export default function ClearanceControls() {
  const [saved, setSaved] = useState(null);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let mounted = true;
    let timer;
    const poll = async () => {
      try {
        const profile = await api(PATH);
        if (mounted && typeof profile.enabled === 'boolean') setSaved(profile);
      } catch {
        if (mounted) setSaved(null);
      } finally {
        if (mounted) timer = setTimeout(poll, 1800);
      }
    };
    poll();
    return () => {
      mounted = false;
      clearTimeout(timer);
    };
  }, []);

  if (!saved) return null;
  const fields = draft || saved;
  function change(key, value) {
    setDraft({ ...fields, [key]: value });
  }

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      const next = await api(PATH, {
        method: 'PUT',
        body: JSON.stringify({
          enabled: fields.enabled,
          person_m: Number(fields.person_m),
          robot_m: Number(fields.robot_m),
        }),
      });
      setSaved(next);
      setDraft(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <details className="cp-sect">
      <summary className="cp-sect__title">Automated driving clearance</summary>
      <form onSubmit={save}>
        <fieldset disabled={!saved.editable || saving}>
          <label className="field">
            <input type="checkbox" checked={fields.enabled} onChange={(event) => change('enabled', event.target.checked)} />
            Use custom clearance
          </label>
          <label className="field">Person clearance (m)
            <input type="number" min="0.10" max="2.00" step="any" required value={fields.person_m}
              onChange={(event) => change('person_m', event.target.value)} />
          </label>
          <label className="field">Nearby robot clearance (m)
            <input type="number" min="0.10" max="2.00" step="any" required value={fields.robot_m}
              onChange={(event) => change('robot_m', event.target.value)} />
          </label>
          <button className="btn" disabled={!draft}>Save clearance</button>
        </fieldset>
      </form>
      <p className="cp-hint">LiDAR uses the larger requested gap for any obstacle it sees.</p>
      <p className="cp-hint" role="status">
        {saved.enabled ? `Requested LiDAR gap ${saved.effective_gap_m.toFixed(2)} m` : 'Using the installed Nav2 settings.'}
        {!saved.editable && ' Finish or cancel the active task to edit clearance.'}
      </p>
      {(error || saved.error) && <p role="alert">{error || saved.error}</p>}
    </details>
  );
}
