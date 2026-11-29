import { expect, Page, Route, test } from '@playwright/test';

const API = 'http://127.0.0.1:8000';
const headers = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, PUT, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
};
const respond = (route: Route, body: unknown) =>
  route.fulfill({ status: 200, contentType: 'application/json', headers, body: JSON.stringify(body) });

const weekWith = async (page: Page, items: number, language = 'en') => {
  const today = new Date().toISOString().slice(0, 10);
  const item = (n: number) => ({
    id: `i${n}`, item_type: 'photo', captured_at: `${today}T12:00:00Z`, processed: true,
    processing_status: 'completed', storage_key: `k${n}`, download_url: null,
  });
  await page.route(`${API}/**`, (route) => respond(route, route.request().url().includes('/items') ? { items: [], total: 0 } : {}));
  await page.route(`${API}/settings`, (route) =>
    respond(route, { settings: { profile: { language }, preferences: { timezone: 'UTC' } } }));
  await page.route(/\/timeline\/?\?/, (route) => respond(route, [
    { date: today, item_count: items, items: Array.from({ length: items }, (_, n) => item(n)), episodes: [] },
  ]));
};

test('one memory is not "1 memories"', async ({ page }) => {
  await weekWith(page, 1);
  await page.goto('/?view=timeline');
  await expect(page.getByText('7 days, 1 memory', { exact: true })).toBeVisible();
});

test('several memories keep the plural', async ({ page }) => {
  await weekWith(page, 2);
  await page.goto('/?view=timeline');
  await expect(page.getByText('7 days, 2 memories', { exact: true })).toBeVisible();
});

test('Chinese has no plural form and still reads correctly', async ({ page }) => {
  await weekWith(page, 1, 'zh');
  await page.goto('/?view=timeline');
  await expect(page.getByText('7 天，1 条记忆', { exact: true })).toBeVisible();
});
