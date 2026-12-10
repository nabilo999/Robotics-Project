// Adapted for the Stretch 4 Security Robot dashboard. See licenses/ and README.md.
import { apiOrigin } from '../../connection';
export async function api(path, options = {}) {
  const origin = apiOrigin();
  let res;
  try {
    res = await fetch(origin + path, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error(`Could not reach the Dashboard service at ${origin || window.location.origin} for ${path}.`, { cause: error });
    }
    throw error;
  }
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
