export async function api<T>(path: string, init?: RequestInit, timeoutMs = 10000): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  if (init?.signal?.aborted) abort();
  else init?.signal?.addEventListener('abort', abort, {once: true});
  const timer = setTimeout(() => { timedOut = true; abort(); }, timeoutMs);
  try {
    const headers = new Headers(init?.headers);
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    const response = await fetch(`/api${path}`, {...init, headers, signal: controller.signal});
    if (!response.ok) {
      let message = `${response.status} ${response.statusText}`;
      try {
        const body = await response.json();
        message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body);
      } catch { /* Preserve the HTTP error when its body is not JSON. */ }
      throw new Error(message);
    }
    // Keep the deadline active while consuming a response body, too.
    return await response.json() as T;
  } catch (error) {
    if (timedOut) throw new Error(['GET', 'HEAD'].includes(init?.method?.toUpperCase() ?? 'GET') ? 'requestTimeout' : 'requestOutcomeUnknown');
    throw error;
  } finally {
    clearTimeout(timer);
    init?.signal?.removeEventListener('abort', abort);
  }
}
export function downloadJson(name: string, data: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = name; link.click(); URL.revokeObjectURL(url);
}
