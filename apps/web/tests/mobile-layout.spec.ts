import { expect, Route, test } from '@playwright/test';

// On a phone the main area is the only scroll container, so pages without
// their own scroller (Ingest, Family, Processing) must still reach the bottom.

const API = 'http://127.0.0.1:8000';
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

test.use({ viewport: { width: 412, height: 915 }, hasTouch: true, isMobile: true });

test('the Ingest page scrolls to its last section on a phone', async ({ page }) => {
  await page.route(`${API}/**`, respond);
  await page.goto('/?view=upload');
  const main = page.locator('main');
  await expect(page.getByText('Photos and videos')).toBeVisible();
  expect(await main.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);

  // A user gesture, not scrollTo(): overflow: hidden still allows scrolling from script.
  const box = await main.boundingBox();
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
  await page.mouse.wheel(0, 5000);
  await expect.poll(() => main.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
});

test('the audio picker accepts audio only, so Android opens its file browser', async ({ page }) => {
  await page.route(`${API}/**`, respond);
  await page.goto('/?view=upload');
  await expect(page.getByLabel('Photos and videos')).toHaveAttribute('accept', 'image/*,video/*');
  await expect(page.getByLabel('Audio files')).toHaveAttribute('accept', 'audio/*');
});

test('a file Android will not let the page read is named at selection, not at upload', async ({ page }) => {
  // Reproduce Chrome's NotReadableError for a file shared from another app.
  await page.addInitScript(() => {
    const original = Blob.prototype.arrayBuffer;
    Blob.prototype.arrayBuffer = function (this: Blob) {
      if (this instanceof File && this.name === 'recorder.m4a') {
        return Promise.reject(new DOMException('The requested file could not be read', 'NotReadableError'));
      }
      return original.call(this);
    };
  });
  await page.route(`${API}/**`, respond);
  await page.goto('/?view=upload');
  await page.getByLabel('Audio files').setInputFiles([
    { name: 'recorder.m4a', mimeType: 'audio/mp4', buffer: Buffer.from('a') },
    { name: 'note.m4a', mimeType: 'audio/mp4', buffer: Buffer.from('b') },
  ]);
  await expect(page.getByText(/Could not read recorder\.m4a/)).toBeVisible();
  await expect(page.getByText('note.m4a')).toBeVisible();
  await expect(page.getByText('recorder.m4a', { exact: true })).toHaveCount(0);
});
