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

  const fileInput = page.getByLabel('Photos and videos');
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
    await page.getByLabel('Photos and videos').setInputFiles(path);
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

test('a time the owner fixed in the browser survives reprocessing', async ({ page }) => {
  // Real API, worker and database: fix the time in the item panel, reprocess, and the fix holds.
  const stamp = String(Date.now());
  const name = `correct-check-${stamp}.png`;
  // Unique bytes per run (identical content is deduplicated); bytes after IEND are ignored by decoders.
  const buffer = Buffer.concat([imageBuffer, Buffer.from(name)]);
  await page.goto('/?view=upload');
  await page.getByLabel('Photos and videos').setInputFiles({ name, mimeType: 'image/png', buffer });
  await page.getByRole('button', { name: 'Start Processing' }).click();
  await expect(page.getByText('Batch uploaded & queued for processing!')).toBeVisible({ timeout: 120_000 });

  const findItem = async () => {
    const response = await page.request.get(`${apiBaseUrl}/timeline/items?limit=200`);
    return (await response.json()).items.find((item: any) => item.original_filename === name);
  };
  await expect.poll(async () => (await findItem())?.processing_status, { timeout: 120_000 }).toBe('completed');
  const item = await findItem();

  await page.goto('/?view=timeline');
  await page.getByRole('button', { name: 'Day', exact: true }).click();
  // Cards label the file as "correct check <stamp>"; the stamp is unique to this run.
  await page.getByRole('button', { name: new RegExp(stamp) }).first().click();
  await page.getByRole('button', { name: 'Fix time' }).click();
  await page.getByLabel('When it happened').fill('2026-11-20T08:15');
  const patch = page.waitForResponse((r) => r.url().endsWith(`/timeline/items/${item.id}`) && r.request().method() === 'PATCH');
  await page.getByRole('button', { name: 'Save time' }).click();
  expect((await patch).status()).toBe(200);
  await expect(page.getByText('Corrected by you')).toBeVisible();
  const corrected = await (await page.request.get(`${apiBaseUrl}/timeline/items/${item.id}`)).json();
  expect(corrected.event_time_source).toBe('manual');

  const job = await (await page.request.post(`${apiBaseUrl}/timeline/items/${item.id}/reprocess`)).json();
  await expect.poll(async () => {
    const jobs = (await (await page.request.get(`${apiBaseUrl}/memory/jobs?limit=100`)).json()).jobs;
    return jobs.find((j: any) => j.job_id === job.job_id)?.status;
  }, { timeout: 120_000 }).toBe('succeeded');

  const after = await (await page.request.get(`${apiBaseUrl}/timeline/items/${item.id}`)).json();
  expect(after.event_time_source).toBe('manual');
  expect(new Date(after.captured_at).getTime()).toBe(new Date(corrected.captured_at).getTime());
});
