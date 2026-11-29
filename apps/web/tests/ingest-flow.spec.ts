import { expect, test } from '@playwright/test';

const imageBuffer = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgYAAAAAMAASsJTYQAAAAASUVORK5CYII=',
  'base64'
);

const apiBaseUrl = process.env.VITE_API_URL || 'http://127.0.0.1:8000';

test('upload appears in timeline and dashboard responses', async ({ page }) => {
  await page.goto('/');

  await page.getByRole('button', { name: 'Ingest' }).click();

  // Uploads go through a resumable session; its completion carries the storage key.
  const uploadUrlPromise = page.waitForResponse((response) =>
    /\/storage\/upload-sessions\/[^/]+\/complete$/.test(new URL(response.url()).pathname)
    && response.request().method() === 'POST'
  );
  const ingestPromise = page.waitForResponse((response) =>
    response.url().includes('/upload/ingest') && response.request().method() === 'POST'
  );

  const fileInput = page.locator('input[type="file"]');
  await fileInput.setInputFiles({
    name: 'playwright-test.png',
    mimeType: 'image/png',
    buffer: imageBuffer,
  });

  await page.getByRole('button', { name: 'Start Processing' }).click();

  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible({
    timeout: 120_000,
  });

  const uploadUrlResponse = await uploadUrlPromise;
  await ingestPromise;
  const uploadMeta = await uploadUrlResponse.json();
  const storageKey = uploadMeta.storage_key;

  await expect
    .poll(
      async () => {
        const response = await page.request.get(`${apiBaseUrl}/timeline`);
        const timelinePayload = await response.json();
        return timelinePayload.some((day: any) =>
          day.items.some((item: any) => item.storage_key === storageKey)
        );
      },
      { timeout: 120_000 }
    )
    .toBeTruthy();

  await expect
    .poll(
      async () => {
        const response = await page.request.get(`${apiBaseUrl}/dashboard/stats`);
        const dashboardPayload = await response.json();
        return dashboardPayload.recent_items.some(
          (item: any) => item.storage_key === storageKey
        );
      },
      { timeout: 120_000 }
    )
    .toBeTruthy();
});

test('a dropped connection mid-upload still produces exactly one timeline item', async ({ page }) => {
  // Real API and object store: one part request is cut off once, the client
  // retries it, and uploading the same file again reuses the same upload.
  const { mkdtempSync, writeFileSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const { join } = await import('node:path');
  const name = `resume-check-${Date.now()}.mp4`;
  const path = join(mkdtempSync(join(tmpdir(), 'omni-upload-')), name);
  // Two parts. Unique bytes per run: identical content is deduplicated by hash across runs.
  const data = Buffer.alloc(8 * 1024 * 1024 + 4096, 7);
  data.write(name, 0);
  writeFileSync(path, data);

  let dropped = 0;
  await page.route(/[?&]partNumber=2(&|$)/, async (route) => {
    if (route.request().method() === 'PUT' && dropped === 0) {
      dropped += 1;
      await route.abort('connectionreset');
      return;
    }
    await route.continue();
  });

  await page.goto('/?view=upload');
  for (let round = 0; round < 2; round += 1) {
    await page.locator('input[type="file"]').setInputFiles(path);
    await page.getByRole('button', { name: 'Start Processing' }).click();
    await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible({ timeout: 120_000 });
  }
  expect(dropped).toBe(1);

  // Items appear once the worker has processed them; then there must be exactly one.
  const matching = async () => {
    const response = await page.request.get(`${apiBaseUrl}/timeline/items?limit=200`);
    return (await response.json()).items.filter((item: any) => item.original_filename === name).length;
  };
  await expect.poll(matching, { timeout: 120_000 }).toBe(1);
  await page.waitForTimeout(3000);
  expect(await matching()).toBe(1);
});
