import { expect, Page, Route, test } from '@playwright/test';

const me = '11111111-1111-4111-8111-111111111111';
const spouse = '22222222-2222-4222-8222-222222222222';
const itemId = '33333333-3333-4333-8333-333333333333';
const grantId = '44444444-4444-4444-8444-444444444444';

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

const household = (members = [
  { user_id: me, display_name: 'Alex', role: 'admin', joined_at: '2026-11-01T00:00:00Z' },
]) => ({ household: { id: 'h1', name: 'Home', role: 'admin' }, members });

const background = async (page: Page) => {
  await routeApi(page, '**/settings', (route) => respond(route, { settings: {} }));
};

test('creates a household and issues a single-use invitation', async ({ page }) => {
  await background(page);
  let state: unknown = { household: null, members: [] };
  await routeApi(page, '**/households/me', (route) => respond(route, state));
  await routeApi(page, '**/memory/grants', (route) => respond(route, []));
  await routeApi(page, '**/households', async (route) => {
    expect(route.request().postDataJSON()).toEqual({ name: 'Home' });
    state = household();
    await respond(route, state);
  });
  await routeApi(page, '**/households/invitations', (route) => respond(route, { code: 'invite-code-123', expires_at: '2026-12-05T00:00:00Z' }));

  await page.goto('/?view=family');
  await expect(page.getByRole('heading', { name: 'Family', exact: true })).toBeVisible();
  await page.getByLabel('Household name').fill('Home');
  await page.getByRole('button', { name: 'Create household' }).click();
  await expect(page.getByText('Alex')).toBeVisible();
  await page.getByRole('button', { name: 'Create invitation' }).click();
  await expect(page.getByText('invite-code-123')).toBeVisible();
  await expect(page.getByText('works once', { exact: false })).toBeVisible();
});

test('joins with a code and shows that sharing is explicit', async ({ page }) => {
  await background(page);
  let state: unknown = { household: null, members: [] };
  await routeApi(page, '**/households/me', (route) => respond(route, state));
  await routeApi(page, '**/memory/grants', (route) => respond(route, []));
  await routeApi(page, '**/households/join', async (route) => {
    expect(route.request().postDataJSON()).toEqual({ code: 'invite-code-123' });
    state = { household: { id: 'h1', name: 'Home', role: 'member' }, members: [
      { user_id: spouse, display_name: 'Sam', role: 'admin', joined_at: '2026-11-01T00:00:00Z' },
      { user_id: me, display_name: 'Alex', role: 'member', joined_at: '2026-11-02T00:00:00Z' },
    ] };
    await respond(route, state);
  });
  await page.goto('/?view=family');
  await page.getByLabel('Invitation code').fill('invite-code-123');
  await page.getByRole('button', { name: 'Join household' }).click();
  await expect(page.getByText('Sam')).toBeVisible();
  await expect(page.getByText('Nothing is shared until you share it', { exact: false })).toBeVisible();
});

test('lists what I share and revokes it', async ({ page }) => {
  await background(page);
  await routeApi(page, '**/households/me', (route) => respond(route, household()));
  let grants = [{ grant_id: grantId, resource_type: 'source_item', resource_id: itemId, household_id: 'h1',
    created_at: '2026-11-03T00:00:00Z', revoked_at: null }];
  await routeApi(page, '**/memory/grants', (route) => respond(route, grants));
  let revoked = false;
  await routeApi(page, `**/memory/grants/${grantId}`, async (route) => {
    expect(route.request().method()).toBe('DELETE');
    revoked = true;
    grants = [];
    await respond(route, { grant_id: grantId, revoked_at: '2026-11-04T00:00:00Z' });
  });
  await page.goto('/?view=family');
  await expect(page.getByText('Photo or recording')).toBeVisible();
  await page.getByRole('button', { name: 'Stop sharing' }).click();
  await expect.poll(() => revoked).toBe(true);
  await expect(page.getByText('You are not sharing anything', { exact: false })).toBeVisible();
});

test('shows processing problems and requests reprocessing', async ({ page }) => {
  await background(page);
  let jobs = [{ job_id: 'j1', source_item_id: itemId, status: 'failed', attempts: 5, max_attempts: 5,
    completed_steps: ['fetch_blob', 'metadata'], last_error: 'model timeout', next_attempt_at: '2026-11-03T00:00:00Z',
    created_at: '2026-11-03T00:00:00Z', finished_at: '2026-11-03T01:00:00Z' }];
  await routeApi(page, '**/memory/jobs*', (route) => respond(route, { jobs }));
  let requested = false;
  await routeApi(page, `**/timeline/items/${itemId}/reprocess`, async (route) => {
    requested = true;
    jobs = [{ ...jobs[0], job_id: 'j2', status: 'dispatched', attempts: 0, last_error: null, finished_at: null }];
    await respond(route, jobs[0]);
  });
  await page.goto('/?view=processing');
  await expect(page.getByRole('heading', { name: 'Processing', exact: true })).toBeVisible();
  await expect(page.getByText('model timeout')).toBeVisible();
  await expect(page.getByText('5 of 5 attempts')).toBeVisible();
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect.poll(() => requested).toBe(true);
  await expect(page.getByText('Waiting for a worker')).toBeVisible();
});

test('family page stays usable at 360 CSS pixels', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await background(page);
  await routeApi(page, '**/households/me', (route) => respond(route, { household: null, members: [] }));
  await routeApi(page, '**/memory/grants', (route) => respond(route, []));
  await page.goto('/?view=family');
  const button = page.getByRole('button', { name: 'Create household' });
  await expect(button).toBeVisible();
  const box = await button.boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(360);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});
