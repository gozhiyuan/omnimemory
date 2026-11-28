import { expect, Page, Route, test } from '@playwright/test';

const memoryId = '3f2ec390-093f-4e24-936c-b73d04884f29';
const content = 'Today I met a friend and felt happy.';

const memory = (overrides: Record<string, unknown> = {}) => ({
  memory_id: memoryId,
  original_content: content,
  content,
  provenance: { source_kind: 'chat_excerpt', source_app: 'ChatGPT', author_kind: 'user', content_form: 'user_quote' },
  occurred_at: null,
  captured_at: '2026-11-28T20:00:00Z',
  updated_at: '2026-11-28T20:00:00Z',
  visibility: 'private',
  revision: 1,
  status: 'ready',
  replayed: false,
  ...overrides,
});

const respond = (route: Route, body: unknown, status = 200) => route.fulfill({
  status,
  contentType: 'application/json',
  headers: {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, PUT, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization',
  },
  body: JSON.stringify(body),
});

const routeApi = async (page: Page, pattern: string, handler: (route: Route) => unknown) => {
  await page.route(pattern, async (route) => {
    if (route.request().method() === 'OPTIONS') {
      await respond(route, {});
      return;
    }
    await handler(route);
  });
};

const mockBackgroundRequests = async (page: Page) => {
  await routeApi(page, '**/settings', (route) => respond(route, { settings: { preferences: { timezone: 'America/Los_Angeles' } } }));
};

test('saves only selected private content with accurate attribution and unknown event time', async ({ page }) => {
  await mockBackgroundRequests(page);
  await routeApi(page, '**/memory/items/search', (route) => respond(route, { memories: [], next_cursor: null }));
  let submitted: Record<string, unknown> | null = null;
  await routeApi(page, '**/memory/ingest', async (route) => {
    submitted = route.request().postDataJSON();
    await respond(route, memory());
  });
  await page.goto('/?view=memories');
  await expect(page.getByRole('heading', { name: 'Text memories', exact: true })).toBeVisible();
  await expect(page.getByText('Family sharing is not available for text memories yet.', { exact: false })).toBeVisible();
  await page.getByLabel('Selected content').fill(content);
  await page.getByLabel('Source', { exact: true }).selectOption('chat_excerpt');
  await page.getByLabel('Source app', { exact: false }).fill('ChatGPT');
  await page.getByLabel('Content attribution').selectOption('assistant_generated');
  await page.getByRole('button', { name: 'Save private memory' }).click();
  await expect(page.getByText('Saved privately and searchable.')).toBeVisible();
  expect(submitted).toMatchObject({
    content,
    visibility: 'private',
    source_kind: 'chat_excerpt',
    source_app: 'ChatGPT',
    content_form: 'assistant_generated',
    author_kind: 'assistant',
    time_precision: 'unknown',
  });
  expect(submitted).not.toHaveProperty('occurred_at');
  expect(submitted).not.toHaveProperty('user_id');
  expect(submitted?.idempotency_key).toEqual(expect.any(String));
  const localStorageValues = await page.evaluate(() => Object.values(localStorage).join(' '));
  expect(localStorageValues).not.toContain(content);
});

test('reuses the operation key after an unconfirmed save and changes it when content changes', async ({ page }) => {
  await mockBackgroundRequests(page);
  await routeApi(page, '**/memory/items/search', (route) => respond(route, { memories: [], next_cursor: null }));
  const requests: Array<Record<string, unknown>> = [];
  await routeApi(page, '**/memory/ingest', async (route) => {
    const request = route.request().postDataJSON();
    requests.push(request);
    if (requests.length === 1) {
      await respond(route, { detail: 'Temporary service failure.' }, 503);
    } else {
      await respond(route, memory({ content: request.content, replayed: requests.length === 2 }));
    }
  });
  await page.goto('/?view=memories');
  await page.getByLabel('Selected content').fill(content);
  await page.getByRole('button', { name: 'Save private memory' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'The save was not confirmed.' })).toBeVisible();
  await page.getByRole('button', { name: 'Save private memory' }).click();
  await expect(page.getByText('Existing save confirmed', { exact: false })).toBeVisible();
  expect(requests[1].idempotency_key).toBe(requests[0].idempotency_key);
  await page.getByLabel('Selected content').fill(`${content} We had coffee.`);
  await page.getByRole('button', { name: 'Save private memory' }).click();
  await expect.poll(() => requests.length).toBe(3);
  expect(requests[2].idempotency_key).not.toBe(requests[1].idempotency_key);
});

test('opens sources, corrects with an expected revision and requires explicit deletion', async ({ page }) => {
  await mockBackgroundRequests(page);
  let current = memory();
  let deleted = false;
  let correctionRequest: Record<string, unknown> | null = null;
  let deleteExpectedRevision: string | null = null;
  await routeApi(page, '**/memory/items/search', (route) => respond(route, { memories: deleted ? [] : [current], next_cursor: null }));
  await routeApi(page, `**/memory/items/${memoryId}`, async (route) => {
    if (route.request().method() === 'PATCH') {
      correctionRequest = route.request().postDataJSON();
      current = memory({ content: correctionRequest.content, revision: 2 });
      await respond(route, current);
    } else {
      await respond(route, current);
    }
  });
  await routeApi(page, `**/memory/items/${memoryId}/revisions`, (route) => respond(route, {
    memory_id: memoryId,
    revisions: [{ revision: 1, kind: 'created', changed_at: '2026-11-28T20:00:00Z', snapshot: { content } }],
  }));
  await routeApi(page, `**/memory/items/${memoryId}?*`, async (route) => {
    expect(route.request().method()).toBe('DELETE');
    deleteExpectedRevision = new URL(route.request().url()).searchParams.get('expected_revision');
    deleted = true;
    await respond(route, { memory_id: memoryId, revision: 3, status: 'deleted' });
  });
  await page.goto('/?view=memories');
  await page.getByRole('list', { name: 'Saved text memories' }).getByRole('button').click();
  await expect(page.getByRole('heading', { name: 'Memory detail' })).toBeVisible();
  await page.getByText('Original submitted content', { exact: true }).click();
  await expect(page.getByRole('region', { name: 'Memory detail' }).locator('details').getByText(content, { exact: true })).toBeVisible();
  await page.getByLabel('Current content').fill('We met yesterday, not today.');
  await page.getByLabel('Reason for correction', { exact: false }).fill('Correcting the date.');
  await page.getByRole('button', { name: 'Save correction' }).click();
  await expect(page.getByText('Correction saved. The original source is preserved.')).toBeVisible();
  expect(correctionRequest).toEqual({ expected_revision: 1, content: 'We met yesterday, not today.', reason: 'Correcting the date.' });
  await page.getByRole('button', { name: 'View revision history' }).click();
  await expect(page.getByRole('list', { name: 'Revision history' })).toBeVisible();
  await page.getByRole('button', { name: 'Delete memory', exact: true }).click();
  expect(deleted).toBe(false);
  await expect(page.getByRole('group', { name: 'Confirm memory deletion' })).toBeVisible();
  await page.getByRole('button', { name: 'Confirm delete', exact: true }).click();
  await expect(page.getByText('Memory deleted from this service.', { exact: false })).toBeVisible();
  expect(deleteExpectedRevision).toBe('2');
  await expect(page.getByRole('heading', { name: 'Memory detail' })).toHaveCount(0);
});

test('keeps the navigation and memory form usable at 360 CSS pixels', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await mockBackgroundRequests(page);
  await routeApi(page, '**/memory/items/search', (route) => respond(route, { memories: [], next_cursor: null }));
  await page.goto('/?view=memories');
  const mobileNavigation = page.getByRole('navigation', { name: 'Mobile navigation' });
  await expect(mobileNavigation).toBeVisible();
  await expect(mobileNavigation.getByRole('button', { name: 'Memories', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('navigation', { name: 'Desktop navigation' })).not.toBeVisible();
  await page.getByLabel('Selected content').fill(content);
  await expect(page.getByRole('button', { name: 'Save private memory' })).toBeEnabled();
  const dimensions = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth }));
  expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport);
});
