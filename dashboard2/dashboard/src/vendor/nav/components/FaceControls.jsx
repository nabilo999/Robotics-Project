import { useEffect, useState } from 'react';
import { api } from '../api';
import { post } from './MotionTasks';

const PATH = '/api/perception/faces';
const MAX_PHOTO = 4 * 1024 * 1024;

function useIdentities(open) {
  const [identities, setIdentities] = useState([]);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!open) return;
    let active = true;
    api(PATH).then((result) => {
      if (active) {
        setIdentities(result.identities);
        setError('');
      }
    }).catch((failure) => {
      if (active) setError(failure.message);
    });
    return () => { active = false; };
  }, [open, revision]);
  return [identities, error, () => setRevision((n) => n + 1)];
}

function readPhoto(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error('Could not read the enrollment photo.'));
    reader.readAsDataURL(file);
  });
}

export function FaceEnrollment({ available, cameras = {} }) {
  const [open, setOpen] = useState(false);
  const [identities, loadError, reload] = useIdentities(open);
  const [status, setStatus] = useState('');
  const [pending, setPending] = useState(false);
  const [source, setSource] = useState('');
  const [captured, setCaptured] = useState('');

  async function capture() {
    if (!source) return;
    setPending(true);
    setCaptured('');
    try {
      const result = await api('/api/perception/enrollment-frame/' + encodeURIComponent(source));
      setCaptured(result.photo_base64);
      setStatus('Frame captured. Review the image before enrolling.');
    } catch (failure) {
      setStatus(failure.message);
    } finally {
      setPending(false);
    }
  }

  async function enroll(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const photo = values.get('photo');
    setPending(true);
    setStatus('');
    try {
      if (!captured && (!photo.size || photo.size > MAX_PHOTO)) throw new Error('Capture a frame or choose a JPEG or PNG up to 4 MiB.');
      await post(PATH, { name: values.get('name'), photo_base64: captured || await readPhoto(photo), consent: values.has('consent') });
      form.reset();
      setCaptured('');
      reload();
      setStatus('Face enrolled.');
    } catch (failure) {
      setStatus(failure.message);
    } finally {
      setPending(false);
    }
  }

  async function remove(person) {
    if (!window.confirm(`Remove the face enrollment for ${person.name}?`)) return;
    try {
      await api(`${PATH}/${person.id}`, { method: 'DELETE' });
      reload();
      setStatus('Enrollment removed.');
    } catch (failure) {
      setStatus(failure.message);
    }
  }

  return (
    <details onToggle={(event) => { setOpen(event.currentTarget.open); if (!event.currentTarget.open) setCaptured(''); }}>
      <summary>Face enrollment</summary>
      {!available && <p className="cp-hint">Configure the local YuNet and SFace models to enroll a face.</p>}
      <form onSubmit={enroll}>
        <fieldset disabled={!available || pending}>
          <label className="field">Name or label <input name="name" required maxLength={64} /></label>

          <label className="field">Enrollment photo
            <input name="photo" type="file" accept="image/jpeg,image/png" onChange={() => setCaptured('')} />
          </label>
          <label className="field">Camera for capture
            <select value={source} onChange={(event) => { setSource(event.target.value); setCaptured(''); }}>
              <option value="">Choose an active camera</option>
              {Object.entries(cameras).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          <button type="button" className="btn" disabled={!source} onClick={capture}>Capture a frame</button>
          {captured && <img src={`data:image/jpeg;base64,${captured}`} alt="Enrollment frame preview" width="240" />}
          <label className="field"><input type="checkbox" name="consent" required /> This person agreed to enroll their face.</label>
          <button className="btn" type="submit">Enroll face</button>
        </fieldset>
      </form>
      {identities.length > 0 && <ul>{identities.map((person) => (
        <li key={person.id}>{person.name} <button type="button" className="btn sm" onClick={() => remove(person)}>Remove</button></li>
      ))}</ul>}
      {(status || loadError) && <p role="status">{status || loadError}</p>}
    </details>
  );
}

export function RoomFaceAccess({ room, onSave }) {
  const [open, setOpen] = useState(false);
  const [identities, loadError] = useIdentities(open);
  const [draft, setDraft] = useState(null);
  const [pending, setPending] = useState(false);
  const policy = draft || room.face_access || { mode: 'off', identity_ids: [] };
  const unmanaged = policy.identity_ids.filter((id) => !identities.some((person) => person.id === id));
  const choices = [...identities, ...unmanaged.map((id) => ({ id, name: 'Removed or unavailable enrollment' }))];

  function toggle(id) {
    setDraft({ ...policy, identity_ids: policy.identity_ids.includes(id)
      ? policy.identity_ids.filter((entry) => entry !== id) : [...policy.identity_ids, id] });
  }

  async function save(event) {
    event.preventDefault();
    setPending(true);
    try {
      if (await onSave({ ...room, detection_enabled: room.detection_enabled || policy.mode !== 'off', face_access: policy })) {
        setDraft(null);
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <details className="cp-sect" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Face access · {room.name}</summary>
      <form onSubmit={save}>
        <label className="field">Room policy
          <select value={policy.mode} onChange={(event) => setDraft({ ...policy, mode: event.target.value })}>
            <option value="off">Face presence only</option>
            <option value="allow_list">Allow selected faces</option>
            <option value="deny_list">Bar selected faces</option>
          </select>
        </label>
        {policy.mode !== 'off' && choices.map((person) => (
          <label className="field" key={person.id}>
            <input type="checkbox" checked={policy.identity_ids.includes(person.id)} onChange={() => toggle(person.id)} />
            {person.name}
          </label>
        ))}
        {policy.mode !== 'off' && !choices.length && !loadError && <p>Enroll faces from Camera detections to select them here.</p>}
        {loadError && <p role="status">{loadError}</p>}
        <button type="submit" className="btn" disabled={!draft || pending}>Save room policy</button>
      </form>
      <p className="cp-hint">The stereo camera must place a recognized face inside this room for an access status.</p>
    </details>
  );
}
