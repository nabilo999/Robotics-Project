// Adapted for the Stretch 4 Security Robot dashboard. See licenses/ and README.md.
import { apiOrigin } from '../../connection';
export async function api(path, options = {}) {
  const res = await fetch(apiOrigin() + path, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const detail = data?.detail || data?.message || res.statusText;
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return data;
}

export function defaultRosbridgeUrl(port = 9090) {
  const host = new URL(apiOrigin() || window.location.origin).hostname;
  return `ws://${host}:${port}`;
}
