import { expect, Page, Route, test } from '@playwright/test';
import { mkdtempSync, openSync, closeSync, ftruncateSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

// Selecting files copies them into memory so Android shares stay readable.
// These synthetic tests cover the copy limits and actions taken while a copy
// is still being read. Large files are sparse files on disk, not real media.

const API = 'http://127.0.0.1:8000';
const MiB = 1024 * 1024;

const respond = (route: Route) =>
  route.fulfill({
    status: 200,
    contentType: 'application/json',
    headers: {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, PUT, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type, Authorization',
    },
    body: JSON.stringify(route.request().url().includes('/items') ? { items: [], total: 0 } : {}),
  });

const sparseFile = (name: string, sizeBytes: number) => {
  const path = join(mkdtempSync(join(tmpdir(), 'omni-select-')), name);
  const fd = openSync(path, 'w');
  ftruncateSync(fd, sizeBytes);
  closeSync(fd);
  return path;
};

// Record which whole files the page reads, and let a test hold one read open.
const instrumentReads = (page: Page) =>
  page.addInitScript(() => {
    const w = window as unknown as { __reads: string[]; __release: () => void };
    w.__reads = [];
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => { release = resolve; });
    w.__release = () => release();
    const original = Blob.prototype.arrayBuffer;
    Blob.prototype.arrayBuffer = function (this: Blob) {
      if (this instanceof File) {
        w.__reads.push(this.name);
        if (this.name.startsWith('slow')) return gate.then(() => original.call(this));
      }
      return original.call(this);
    };
  });

const open = async (page: Page) => {
  await page.route(`${API}/**`, respond);
  await page.goto('/?view=upload');
};

test('copies stop at 128 MB in total; later files stay as references', async ({ page }) => {
  await instrumentReads(page);
  await open(page);
  const files = ['a.mp4', 'b.mp4', 'c.mp4', 'd.mp4'].map((name) => sparseFile(name, 40 * MiB));
  await page.getByLabel('Photos and videos').setInputFiles(files);

  await expect(page.getByText('4 files selected')).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { __reads: string[] }).__reads)).toEqual(['a.mp4', 'b.mp4', 'c.mp4']);
});

test('removing a copied file frees its share of the total', async ({ page }) => {
  await instrumentReads(page);
  await open(page);
  const picker = page.getByLabel('Photos and videos');
  await picker.setInputFiles(['a.mp4', 'b.mp4', 'c.mp4'].map((name) => sparseFile(name, 40 * MiB)));
  await expect(page.getByText('3 files selected')).toBeVisible();
  await page.getByRole('button', { name: 'Remove a.mp4' }).click();
  await picker.setInputFiles([sparseFile('d.mp4', 40 * MiB)]);

  await expect(page.getByText('3 files selected')).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { __reads: string[] }).__reads)).toContain('d.mp4');
});

test('Start waits while a chosen file is still being read', async ({ page }) => {
  await instrumentReads(page);
  await open(page);
  await page.getByLabel('Audio files').setInputFiles({ name: 'first.m4a', mimeType: 'audio/mp4', buffer: Buffer.from('a') });
  await expect(page.getByText('first.m4a')).toBeVisible();
  await page.getByLabel('Audio files').setInputFiles({ name: 'slow.m4a', mimeType: 'audio/mp4', buffer: Buffer.from('b') });

  const start = page.getByRole('button', { name: 'Preparing files…' });
  await expect(start).toBeDisabled();
  await page.evaluate(() => (window as unknown as { __release: () => void }).__release());
  await expect(page.getByRole('button', { name: 'Start Processing' })).toBeEnabled();
  await expect(page.getByText('slow.m4a')).toBeVisible();
});

test('Clear during a read keeps the list empty when the read finishes', async ({ page }) => {
  await instrumentReads(page);
  await open(page);
  await page.getByLabel('Audio files').setInputFiles({ name: 'first.m4a', mimeType: 'audio/mp4', buffer: Buffer.from('a') });
  await expect(page.getByText('first.m4a')).toBeVisible();
  await page.getByLabel('Audio files').setInputFiles({ name: 'slow.m4a', mimeType: 'audio/mp4', buffer: Buffer.from('b') });
  await page.getByRole('button', { name: 'Clear all' }).click();
  await page.evaluate(() => (window as unknown as { __release: () => void }).__release());

  await expect(page.getByText('slow.m4a')).toHaveCount(0);
  await expect(page.getByText(/file selected|files selected/)).toHaveCount(0);
});

test('a large file that can no longer be read is named at upload', async ({ page }) => {
  await page.addInitScript(() => {
    const original = Blob.prototype.slice;
    Blob.prototype.slice = function (this: Blob, ...args: Parameters<Blob['slice']>) {
      const part = original.apply(this, args);
      if (this instanceof File && this.name === 'big.mp4') {
        part.arrayBuffer = () => Promise.reject(new DOMException('The requested file could not be read', 'NotReadableError'));
      }
      return part;
    };
  });
  await open(page);
  await page.getByLabel('Photos and videos').setInputFiles(sparseFile('big.mp4', 65 * MiB));
  await page.getByRole('button', { name: 'Start Processing' }).click();

  await expect(page.getByText('big.mp4 can no longer be read. Remove it and choose it again, or save it to Downloads first.')).toBeVisible();
});

test('Clear keeps the bytes of reads still in progress until they settle', async ({ page }) => {
  await instrumentReads(page);
  await open(page);
  const reads = () => page.evaluate(() => (window as unknown as { __reads: string[] }).__reads);
  const photos = page.getByLabel('Photos and videos');
  await photos.setInputFiles({ name: 'first.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('a') });
  await expect(page.getByText('first.jpg')).toBeVisible();

  // Files are read one at a time: slow-a (40 MB) is being read when the list is cleared.
  await photos.setInputFiles(['slow-a.mp4', 'slow-b.mp4'].map((name) => sparseFile(name, 40 * MiB)));
  await expect.poll(reads).toContain('slow-a.mp4');
  await page.getByRole('button', { name: 'Clear all' }).click();

  // That read still holds 40 MB, so only two more 40 MB copies fit under 128 MB.
  await photos.setInputFiles(['c.mp4', 'd.mp4', 'e.mp4'].map((name) => sparseFile(name, 40 * MiB)));
  await expect(page.getByText('3 files selected')).toBeVisible();
  expect((await reads()).filter((name) => /^[cde]\.mp4$/.test(name))).toEqual(['c.mp4', 'd.mp4']);

  // Once the old read settles and is discarded, its 40 MB is free again and
  // slow-b is never read. c and d hold 80 MB, so one more 40 MB copy fits.
  await page.evaluate(() => (window as unknown as { __release: () => void }).__release());
  await expect(page.getByRole('button', { name: 'Start Processing' })).toBeEnabled(); // all reads settled
  await expect(page.getByText('slow-a.mp4')).toHaveCount(0);
  expect(await reads()).not.toContain('slow-b.mp4');
  await photos.setInputFiles(['f.mp4', 'g.mp4', 'h.mp4'].map((name) => sparseFile(name, 40 * MiB)));
  await expect(page.getByText('6 files selected')).toBeVisible();
  expect((await reads()).filter((name) => /^[fgh]\.mp4$/.test(name))).toEqual(['f.mp4']);
});

// Hashing and sending 40 MB files is slower when tests run in parallel.
const UPLOAD_MS = 30_000;

// Single-PUT uploads whose ingest outcome is chosen per file name. A held file
// waits until the test settles it as 'ok' or 'fail' (a terminal 400).
type Outcome = 'ok' | 'fail';
const uploadBackend = async (page: Page, held: string[] = [], failing: string[] = []) => {
  const waiting = new Map<string, (outcome: Outcome) => void>();
  const gates = new Map(held.map((name) => [name, new Promise<Outcome>((resolve) => waiting.set(name, resolve))]));
  const cors = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, PUT, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization',
  };
  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({ status, contentType: 'application/json', headers: cors, body: JSON.stringify(body) });
  await page.route(`${API}/**`, respond);
  await page.route(`${API}/storage/upload-sessions`, (route) =>
    route.request().method() === 'OPTIONS' ? json(route, {}) : json(route, { detail: 'no multipart' }, 501));
  await page.route(`${API}/storage/upload-url`, (route) =>
    route.request().method() === 'OPTIONS' ? json(route, {}) : json(route, { key: 'users/u/uploads/x', url: 'http://objects.test/single/1', headers: {} }));
  await page.route('http://objects.test/**', (route) => route.fulfill({ status: 200, headers: cors, body: '' }));
  await page.route(`${API}/upload/ingest`, async (route) => {
    if (route.request().method() === 'OPTIONS') return json(route, {});
    const name: string = route.request().postDataJSON().original_filename;
    const outcome = gates.has(name) ? await gates.get(name)! : failing.includes(name) ? 'fail' : 'ok';
    return outcome === 'fail'
      ? json(route, { detail: `Rejected ${name}` }, 400)
      : json(route, { item_id: `item-${name}`, task_id: 't', status: 'queued' });
  });
  await page.goto('/?view=upload');
  return { settle: (name: string, outcome: Outcome) => waiting.get(name)!(outcome) };
};

const readsOf = async (page: Page, pattern: RegExp) =>
  (await page.evaluate(() => (window as unknown as { __reads: string[] }).__reads)).filter((name) => pattern.test(name));

test('Clear releases a finished but unpublished copy along with the read after it', async ({ page }) => {
  await instrumentReads(page);
  await open(page);
  const photos = page.getByLabel('Photos and videos');
  await photos.setInputFiles({ name: 'first.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('a') });
  await expect(page.getByText('first.jpg')).toBeVisible();

  // a.jpg is copied (40 MB, not yet in the list) while slow-b.jpg is being read.
  await photos.setInputFiles(['a.jpg', 'slow-b.jpg'].map((name) => sparseFile(name, 40 * MiB)));
  await expect.poll(() => readsOf(page, /slow-b/)).toEqual(['slow-b.jpg']);
  await page.getByRole('button', { name: 'Clear all' }).click();
  await page.evaluate(() => (window as unknown as { __release: () => void }).__release());

  // A tiny marker shows when every read has settled.
  await photos.setInputFiles({ name: 'marker.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('m') });
  await expect(page.getByRole('button', { name: 'Start Processing' })).toBeEnabled();
  await expect(page.getByText('a.jpg', { exact: true })).toHaveCount(0);

  // Nothing stale is charged: three 40 MB copies fit under 128 MB, a fourth does not.
  await photos.setInputFiles(['c.jpg', 'd.jpg', 'e.jpg', 'f.jpg'].map((name) => sparseFile(name, 40 * MiB)));
  await expect(page.getByText('5 files selected')).toBeVisible();
  expect(await readsOf(page, /^[cdef]\.jpg$/)).toEqual(['c.jpg', 'd.jpg', 'e.jpg']);
});

test('a finished copy stays charged while a later file in the batch is still uploading', async ({ page }) => {
  await instrumentReads(page);
  const backend = await uploadBackend(page, ['b.jpg']);
  const photos = page.getByLabel('Photos and videos');
  await photos.setInputFiles([sparseFile('a.jpg', 40 * MiB), sparseFile('b.jpg', 1024)]);
  await expect(page.getByText('2 files selected')).toBeVisible();
  await page.getByRole('button', { name: 'Start Processing' }).click();
  await expect(page.getByText('a.jpg', { exact: true })).toHaveCount(0, { timeout: UPLOAD_MS }); // finished and left the list

  await photos.setInputFiles(['c.jpg', 'd.jpg', 'e.jpg'].map((name) => sparseFile(name, 40 * MiB)));
  await expect(page.getByText('4 files selected')).toBeVisible();
  expect(await readsOf(page, /^[cde]\.jpg$/)).toEqual(['c.jpg', 'd.jpg']); // a's 40 MB still counts

  backend.settle('b.jpg', 'ok');
  await expect(page.getByText('b.jpg', { exact: true })).toHaveCount(0, { timeout: UPLOAD_MS });
});

test('after a terminal failure, finished copies are released and the failed file stays for a retry', async ({ page }) => {
  await instrumentReads(page);
  await uploadBackend(page, [], ['b.jpg']);
  const photos = page.getByLabel('Photos and videos');
  await photos.setInputFiles(['a.jpg', 'b.jpg'].map((name) => sparseFile(name, 40 * MiB)));
  await page.getByRole('button', { name: 'Start Processing' }).click();
  await expect(page.getByText(/Rejected b\.jpg/)).toBeVisible({ timeout: UPLOAD_MS });
  await expect(page.getByText('b.jpg', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start Processing' })).toBeEnabled();

  // a is released; b (40 MB) is still listed and charged, so two more copies fit.
  await photos.setInputFiles(['c.jpg', 'd.jpg', 'e.jpg'].map((name) => sparseFile(name, 40 * MiB)));
  await expect(page.getByText('4 files selected')).toBeVisible();
  expect(await readsOf(page, /^[cde]\.jpg$/)).toEqual(['c.jpg', 'd.jpg']);
});

test('a file cleared during its upload is released when the upload fails', async ({ page }) => {
  await instrumentReads(page);
  const backend = await uploadBackend(page, ['b.jpg']);
  const photos = page.getByLabel('Photos and videos');
  await photos.setInputFiles(['a.jpg', 'b.jpg'].map((name) => sparseFile(name, 40 * MiB)));
  await page.getByRole('button', { name: 'Start Processing' }).click();
  await expect(page.getByText('a.jpg', { exact: true })).toHaveCount(0, { timeout: UPLOAD_MS });
  await page.getByRole('button', { name: 'Clear all' }).click();
  backend.settle('b.jpg', 'fail');
  await expect(page.getByText(/Rejected b\.jpg/)).toBeVisible({ timeout: UPLOAD_MS });

  // Both copies were released when the batch ended: three 40 MB copies fit.
  await photos.setInputFiles(['c.jpg', 'd.jpg', 'e.jpg', 'f.jpg'].map((name) => sparseFile(name, 40 * MiB)));
  await expect(page.getByText('4 files selected')).toBeVisible();
  expect(await readsOf(page, /^[cdef]\.jpg$/)).toEqual(['c.jpg', 'd.jpg', 'e.jpg']);
});
