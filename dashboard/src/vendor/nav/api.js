// Adapted for the Stretch 4 Security Robot dashboard. See licenses/ and README.md.
import { apiOrigin } from '../../connection';
export async function api(path, options = {}) {
  const url = apiOrigin() + path;
  let res, text;
  try {
    res = await fetch(url, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    });
    text = await res.text();
  } catch (error) {
    if (options.signal?.aborted || !(error instanceof TypeError)) throw error;
    throw new Error(`Lost the response to ${options.method || 'GET'} ${url}. ${error.message}`, { cause: error });
  }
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
