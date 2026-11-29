import { ApiError, apiPostQuiet as apiPost } from './api';

// Resumable uploads through the API's multipart upload sessions.
//
// Each file gets an idempotency key derived from the file itself, so after a
// failure, a reload, or a network switch, starting the same file again returns
// the same server session with its finished parts listed, and only the missing
// parts are sent. Completion asks the server to use the store's own part list,
// so the browser never needs ETags. Ingesting the same storage key twice
// returns the existing item, so a retried upload still makes one timeline item.

export type UploadPhase = 'uploading' | 'waiting' | 'retrying' | 'completing' | 'done';

export type UploadProgress = {
  phase: UploadPhase;
  sentBytes: number;
  totalBytes: number;
};

type UploadedPart = { part_number: number };

type SessionResponse = {
  session_id: string;
  status: 'active' | 'completed' | 'aborted' | string;
  storage_key: string | null;
  size_bytes: number;
  part_size: number;
  total_parts: number;
  uploaded_parts: UploadedPart[];
};

/** Thrown when storage has no multipart support (HTTP 501); use a single upload instead. */
export class MultipartUnsupported extends Error {}

/** Thrown after repeated failures. Starting the same file again resumes it. */
export class UploadPaused extends Error {}

const MAX_ATTEMPTS = 4;
const BACKOFF_MS = [500, 1000, 2000];
const URL_BATCH = 20;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

const waitForOnline = () =>
  navigator.onLine
    ? Promise.resolve()
    : new Promise<void>((resolve) => window.addEventListener('online', () => resolve(), { once: true }));

const hex = (buffer: ArrayBuffer) =>
  Array.from(new Uint8Array(buffer), (byte) => byte.toString(16).padStart(2, '0')).join('');

/**
 * A key that identifies this file across reloads: size, modification time and a
 * hash of its name, type and first and last 64 KiB. Matches ^[A-Za-z0-9][A-Za-z0-9._:-]*$.
 */
export const uploadKey = async (file: File): Promise<string> => {
  const edge = 64 * 1024;
  const head = await file.slice(0, edge).arrayBuffer();
  const tail = await file.slice(Math.max(0, file.size - edge)).arrayBuffer();
  const label = new TextEncoder().encode(`${file.name}\u0000${file.type}\u0000`);
  const joined = new Uint8Array(label.byteLength + head.byteLength + tail.byteLength);
  joined.set(label, 0);
  joined.set(new Uint8Array(head), label.byteLength);
  joined.set(new Uint8Array(tail), label.byteLength + head.byteLength);
  const digest = hex(await crypto.subtle.digest('SHA-256', joined)).slice(0, 32);
  return `web-${file.size}-${Math.trunc(file.lastModified)}-${digest}`;
};

const isNetworkError = (error: unknown) => error instanceof TypeError; // fetch rejects with TypeError

class RetryablePut extends Error {}

/**
 * Run a request, retrying network failures. While the browser is offline the
 * wait does not use up attempts; it resumes when the connection returns.
 */
export const withRetry = async <T>(run: () => Promise<T>, onWait: (phase: UploadPhase) => void): Promise<T> => {
  let attempt = 0;
  for (;;) {
    try {
      return await run();
    } catch (error) {
      const transient = isNetworkError(error) || error instanceof RetryablePut
        || (error instanceof ApiError && error.status >= 500 && error.status !== 501);
      if (!transient) throw error;
      if (!navigator.onLine) {
        onWait('waiting');
        await waitForOnline();
        continue;
      }
      attempt += 1;
      if (attempt >= MAX_ATTEMPTS) {
        throw new UploadPaused(error instanceof Error ? error.message : 'Network error');
      }
      onWait('retrying');
      await sleep(BACKOFF_MS[Math.min(attempt - 1, BACKOFF_MS.length - 1)]);
    }
  }
};

const putPart = async (url: string, body: Blob) => {
  const response = await fetch(url, { method: 'PUT', body });
  // 403 is an expired signature, 5xx a storage hiccup: both are worth retrying.
  if (response.status === 403 || response.status >= 500) throw new RetryablePut(`Storage returned ${response.status}`);
  if (!response.ok) throw new Error(`Storage returned ${response.status}`);
};

const createSession = async (key: string, file: File, contentType: string): Promise<SessionResponse> => {
  try {
    return await apiPost<SessionResponse>('/storage/upload-sessions', {
      idempotency_key: key,
      filename: file.name,
      content_type: contentType,
      size_bytes: file.size,
    });
  } catch (error) {
    if (error instanceof ApiError && error.status === 501) {
      throw new MultipartUnsupported(error.message);
    }
    throw error;
  }
};

/** Upload a file through a resumable session and return its storage key. */
export const uploadResumable = async (
  file: File,
  contentType: string,
  onProgress: (progress: UploadProgress) => void,
): Promise<string> => {
  const totalBytes = file.size;
  let sentBytes = 0;
  let phase: UploadPhase = 'uploading';
  const report = (next: UploadPhase = phase) => {
    phase = next;
    onProgress({ phase, sentBytes, totalBytes });
  };
  const onWait = (next: UploadPhase) => report(next);

  let key = await uploadKey(file);
  let session = await withRetry(() => createSession(key, file, contentType), onWait);
  if (session.status !== 'active' && session.status !== 'completed') {
    // An expired or cancelled session cannot be resumed; start a fresh one.
    key = `${key.slice(0, 100)}-r${Date.now()}`;
    session = await withRetry(() => createSession(key, file, contentType), onWait);
  }

  if (session.status !== 'completed') {
    const done = new Set(session.uploaded_parts.map((part) => part.part_number));
    const partBytes = (n: number) => Math.min(session.part_size, totalBytes - (n - 1) * session.part_size);
    sentBytes = [...done].reduce((sum, n) => sum + partBytes(n), 0);
    report('uploading');

    const missing = Array.from({ length: session.total_parts }, (_, i) => i + 1).filter((n) => !done.has(n));
    for (let i = 0; i < missing.length; i += URL_BATCH) {
      const batch = missing.slice(i, i + URL_BATCH);
      let urls = (await withRetry(
        () => apiPost<{ urls: Record<string, string> }>(`/storage/upload-sessions/${session.session_id}/parts`, {
          part_numbers: batch,
        }),
        onWait,
      )).urls;
      for (const n of batch) {
        const start = (n - 1) * session.part_size;
        const blob = file.slice(start, start + session.part_size);
        await withRetry(async () => {
          try {
            await putPart(urls[String(n)], blob);
          } catch (error) {
            if (error instanceof RetryablePut) {
              // Signatures last an hour; refresh them before the next attempt.
              urls = (await apiPost<{ urls: Record<string, string> }>(
                `/storage/upload-sessions/${session.session_id}/parts`, { part_numbers: batch },
              )).urls;
            }
            throw error;
          }
        }, onWait);
        sentBytes += partBytes(n);
        report('uploading');
      }
    }

    report('completing');
    session = await withRetry(
      () => apiPost<SessionResponse>(`/storage/upload-sessions/${session.session_id}/complete`, { parts: [] }),
      onWait,
    );
  }

  if (!session.storage_key) throw new Error('Upload finished without a storage key');
  sentBytes = totalBytes;
  report('done');
  return session.storage_key;
};
