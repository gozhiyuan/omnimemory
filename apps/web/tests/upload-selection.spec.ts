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
