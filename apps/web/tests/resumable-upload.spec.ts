import { expect, Page, Route, test } from '@playwright/test';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

// Resumable uploads against a mocked API and object store. The server's rules
// are reproduced here: one session per idempotency key, finished parts listed
// on every lookup, and completion from the store's own part list.

const API = 'http://127.0.0.1:8000';
const MiB = 1024 * 1024;
const PART = 8 * MiB;

const headers = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, PUT, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
};
const respond = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', headers, body: JSON.stringify(body) });

// A file on disk keeps the same name, size and modification time when it is
// selected again, as a phone's gallery file does.
const videoFile = (sizeBytes: number) => {
  const path = join(mkdtempSync(join(tmpdir(), 'omni-upload-')), 'clip.mp4');
  const data = Buffer.alloc(sizeBytes);
  for (let i = 0; i < sizeBytes; i += 4096) data[i] = (i / 4096) % 251;
  writeFileSync(path, data);
  return path;
};

type FakeStore = {
  puts: number[];
  creates: string[];
  completes: unknown[];
  ingests: Record<string, unknown>[];
  failPart: (part: number, attempt: number) => 'ok' | 'fail' | 'offline';
  multipart: boolean;
};

const fakeBackend = async (page: Page, overrides: Partial<FakeStore> = {}) => {
  const store: FakeStore = {
    puts: [], creates: [], completes: [], ingests: [], failPart: () => 'ok', multipart: true, ...overrides,
  };
  const sessions = new Map<string, { id: string; size: number; parts: Set<number>; status: string }>();
  const attempts = new Map<number, number>();
  const view = (s: { id: string; size: number; parts: Set<number>; status: string }) => ({
    session_id: s.id,
    status: s.status,
    storage_key: s.status === 'completed' ? `users/u/uploads/${s.id}-clip.mp4` : null,
    size_bytes: s.size,
    part_size: PART,
    total_parts: Math.max(1, Math.ceil(s.size / PART)),
    expires_at: '2026-12-01T00:00:00Z',
    uploaded_parts: s.status === 'active' ? [...s.parts].sort().map((n) => ({ part_number: n, etag: `e${n}` })) : [],
  });

  // Registered first, so the specific routes below take precedence.
  await page.route(`${API}/**`, (route) =>
    route.request().method() === 'OPTIONS' ? respond(route, {}) : respond(route, route.request().url().includes('/items') ? { items: [], total: 0 } : {}));
  await page.route(`${API}/settings`, (route) => respond(route, { settings: {} }));
  await page.route(`${API}/storage/upload-sessions`, async (route) => {
    if (route.request().method() === 'OPTIONS') return respond(route, {});
    if (!store.multipart) return respond(route, { detail: 'Resumable uploads require S3-compatible storage' }, 501);
    const body = route.request().postDataJSON();
    store.creates.push(body.idempotency_key);
    let session = sessions.get(body.idempotency_key);
    if (!session) {
      session = { id: `s${sessions.size + 1}`, size: body.size_bytes, parts: new Set(), status: 'active' };
      sessions.set(body.idempotency_key, session);
    }
    return respond(route, view(session));
  });
  await page.route(`${API}/storage/upload-sessions/*/parts`, async (route) => {
    if (route.request().method() === 'OPTIONS') return respond(route, {});
    const id = route.request().url().split('/').slice(-2)[0];
    const numbers: number[] = route.request().postDataJSON().part_numbers;
    return respond(route, { urls: Object.fromEntries(numbers.map((n) => [String(n), `http://objects.test/${id}/${n}`])) });
  });
  await page.route('http://objects.test/**', async (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
    const [id, n] = route.request().url().split('/').slice(-2);
    if (id === 'single') return route.fulfill({ status: 200, headers, body: '' });
    const part = Number(n);
    const attempt = (attempts.get(part) ?? 0) + 1;
    attempts.set(part, attempt);
    const outcome = store.failPart(part, attempt);
    if (outcome === 'offline') {
      await page.context().setOffline(true);
      return route.abort('internetdisconnected');
    }
    if (outcome === 'fail') return route.abort('connectionreset');
    store.puts.push(part);
    [...sessions.values()].find((s) => s.id === id)!.parts.add(part);
    return route.fulfill({ status: 200, headers: { ...headers, ETag: `"e${part}"` }, body: '' });
  });
  await page.route(`${API}/storage/upload-sessions/*/complete`, async (route) => {
    if (route.request().method() === 'OPTIONS') return respond(route, {});
    const id = route.request().url().split('/').slice(-2)[0];
    const session = [...sessions.values()].find((s) => s.id === id)!;
    store.completes.push(route.request().postDataJSON());
    const total = Math.max(1, Math.ceil(session.size / PART));
    if (session.parts.size !== total) return respond(route, { detail: 'Upload is missing parts' }, 409);
    session.status = 'completed';
    return respond(route, view(session));
  });
  await page.route(`${API}/storage/upload-url`, (route) =>
    route.request().method() === 'OPTIONS' ? respond(route, {}) : respond(route, {
      key: 'users/u/uploads/single-clip.mp4', url: 'http://objects.test/single/1', headers: {},
    }));
  await page.route(`${API}/upload/ingest`, async (route) => {
    if (route.request().method() === 'OPTIONS') return respond(route, {});
    const body = route.request().postDataJSON();
    store.ingests.push(body);
    return respond(route, { item_id: `item-${body.storage_key}`, task_id: 't', status: 'queued' });
  });
  return store;
};

const start = async (page: Page, path: string) => {
  await page.goto('/?view=upload');
  await page.getByLabel('Photos and videos').setInputFiles(path);
  await page.getByRole('button', { name: 'Start Processing' }).click();
};

test('a large video uploads in parts and is ingested once', async ({ page }) => {
  const store = await fakeBackend(page);
  await start(page, videoFile(2 * PART + 123));
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible();
  expect(store.puts).toEqual([1, 2, 3]);
  expect(store.completes).toEqual([{ parts: [] }]);
  expect(store.ingests).toHaveLength(1);
  expect(store.ingests[0]).toMatchObject({
    storage_key: 'users/u/uploads/s1-clip.mp4', item_type: 'video', content_type: 'video/mp4', size_bytes: 2 * PART + 123,
  });
});

test('losing the network waits, then resumes without resending finished parts', async ({ page }) => {
  const store = await fakeBackend(page, { failPart: (part, attempt) => (part === 2 && attempt === 1 ? 'offline' : 'ok') });
  await start(page, videoFile(2 * PART + 123));
  await expect(page.getByText('Waiting for network', { exact: false })).toBeVisible();
  await page.context().setOffline(false);
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible();
  expect(store.puts).toEqual([1, 2, 3]);
  expect(store.ingests).toHaveLength(1);
});

test('repeated failures pause the upload, and Resume finishes it', async ({ page }) => {
  let broken = true;
  const store = await fakeBackend(page, { failPart: (part) => (part === 2 && broken ? 'fail' : 'ok') });
  await start(page, videoFile(2 * PART + 123));
  await expect(page.getByText('Upload paused', { exact: false })).toBeVisible({ timeout: 30_000 });
  expect(store.ingests).toHaveLength(0);
  broken = false;
  await page.getByRole('button', { name: 'Resume upload' }).click();
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible();
  expect(store.puts).toEqual([1, 2, 3]);
  expect(new Set(store.creates).size).toBe(1);
  expect(store.ingests).toHaveLength(1);
});

test('after a reload, selecting the same file resumes from the parts already stored', async ({ page }) => {
  let broken = true;
  const store = await fakeBackend(page, { failPart: (part) => (part === 2 && broken ? 'fail' : 'ok') });
  const path = videoFile(2 * PART + 123);
  await start(page, path);
  await expect(page.getByText('Upload paused', { exact: false })).toBeVisible({ timeout: 30_000 });
  broken = false;
  await page.reload();
  await page.getByLabel('Photos and videos').setInputFiles(path);
  await page.getByRole('button', { name: 'Start Processing' }).click();
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible();
  expect(store.puts).toEqual([1, 2, 3]);
  expect(new Set(store.creates).size).toBe(1);
  expect(store.ingests).toHaveLength(1);
});

test('uploading the same file again does not create a second item', async ({ page }) => {
  const store = await fakeBackend(page);
  const path = videoFile(PART + 5);
  await start(page, path);
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible();
  await page.getByLabel('Photos and videos').setInputFiles(path);
  await page.getByRole('button', { name: 'Start Processing' }).click();
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible();
  expect(store.puts).toEqual([1, 2]);
  const keys = new Set(store.ingests.map((body) => body.storage_key));
  expect(keys.size).toBe(1); // the API returns the existing item for a repeated storage key
});

test('storage without multipart support falls back to a single upload', async ({ page }) => {
  const store = await fakeBackend(page, { multipart: false });
  await start(page, videoFile(3 * MiB));
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible();
  expect(store.ingests).toHaveLength(1);
  expect(store.ingests[0]).toMatchObject({ storage_key: 'users/u/uploads/single-clip.mp4' });
});
