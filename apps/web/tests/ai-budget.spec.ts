import { expect, Page, Route, test } from '@playwright/test';

const API = 'http://127.0.0.1:8000';
const headers = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, PUT, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
};
const respond = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', headers, body: JSON.stringify(body) });

type Budget = {
  budget_usd: number | null;
  spent_usd: number;
  paused: boolean;
  paused_items: number;
  by_step: { step: string; model: string; events: number; cost_usd: number }[];
};

const budget = (overrides: Partial<Budget> = {}): Budget & { month_start: string } => ({
  month_start: '2026-11-01T00:00:00Z', budget_usd: null, spent_usd: 0, paused: false, paused_items: 0, by_step: [],
  ...overrides,
});

const backend = async (page: Page, state: Budget & { month_start: string }, settings: Record<string, unknown> = {}) => {
  const puts: unknown[] = [];
  const settingsPuts: any[] = [];
  await page.route(`${API}/**`, (route) =>
    route.request().method() === 'OPTIONS' ? respond(route, {}) : respond(route, route.request().url().includes('/jobs') ? { jobs: [] } : {}));
  await page.route(`${API}/settings`, (route) => {
    if (route.request().method() === 'OPTIONS') return respond(route, {});
    if (route.request().method() === 'PUT') {
      settingsPuts.push(route.request().postDataJSON());
      return respond(route, route.request().postDataJSON());
    }
    return respond(route, { settings });
  });
  await page.route(`${API}/settings/ai-budget`, (route) => {
    if (route.request().method() === 'OPTIONS') return respond(route, {});
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON();
      puts.push(body);
      state.budget_usd = body.budget_usd;
    }
    return respond(route, state);
  });
  return { puts, settingsPuts };
};

const card = (page: Page) => page.getByRole('region', { name: 'AI budget' });

test('no limit and no usage yet', async ({ page }) => {
  await backend(page, budget());
  await page.goto('/?view=settings');
  await expect(card(page).getByText('No monthly limit')).toBeVisible();
  await expect(card(page).getByText('$0.00 spent this month')).toBeVisible();
  await expect(card(page).getByText('No AI usage recorded this month.')).toBeVisible();
});

test('approaching the limit shows a warning and where the money went', async ({ page }) => {
  await backend(page, budget({
    budget_usd: 10, spent_usd: 8.5,
    by_step: [
      { step: 'video_understanding', model: 'gemini-2.5-flash-lite', events: 12, cost_usd: 6.1 },
      { step: 'vlm', model: 'gemini-2.5-flash-lite', events: 240, cost_usd: 2.4 },
    ],
  }));
  await page.goto('/?view=settings');
  await expect(card(page).getByText('$8.50 of $10.00 this month')).toBeVisible();
  await expect(card(page).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '85');
  await expect(card(page).getByText('Approaching your limit', { exact: false })).toBeVisible();
  const rows = card(page).getByRole('row');
  await expect(rows.nth(1)).toContainText('Video understanding');
  await expect(rows.nth(1)).toContainText('$6.10');
  await expect(rows.nth(2)).toContainText('240');
});

test('at the limit, analysis is paused and the processing page says so', async ({ page }) => {
  await backend(page, budget({ budget_usd: 10, spent_usd: 10.2, paused: true, paused_items: 4 }));
  await page.goto('/?view=settings');
  await expect(card(page).getByText('AI analysis is paused')).toBeVisible();
  await expect(card(page).getByText('4 items are waiting', { exact: false })).toBeVisible();
  await expect(card(page).getByText('originals are safe', { exact: false })).toBeVisible();
  await page.goto('/?view=processing');
  await expect(page.getByText('AI analysis is paused')).toBeVisible();
});

test('setting and removing the monthly limit', async ({ page }) => {
  const { puts } = await backend(page, budget({ spent_usd: 1.25 }));
  await page.goto('/?view=settings');
  await card(page).getByLabel('Monthly limit (USD)').fill('25');
  await card(page).getByRole('button', { name: 'Save limit' }).click();
  await expect(card(page).getByText('$1.25 of $25.00 this month')).toBeVisible();
  await card(page).getByRole('button', { name: 'Remove limit' }).click();
  await expect(card(page).getByText('No monthly limit')).toBeVisible();
  expect(puts).toEqual([{ budget_usd: 25 }, { budget_usd: null }]);
});

test('saving other settings keeps the budget the web app does not manage', async ({ page }) => {
  // No stored timezone, so the app saves settings on load. That save used to drop unknown keys.
  const { settingsPuts } = await backend(page, budget(), { ai: { monthly_budget_usd: 5 }, profile: { displayName: 'Alex' } });
  await page.goto('/?view=settings');
  await expect.poll(() => settingsPuts.length).toBeGreaterThan(0);
  expect(settingsPuts[0].settings.ai).toEqual({ monthly_budget_usd: 5 });
});

test('the budget card fits a 360 pixel phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await backend(page, budget({ budget_usd: 10, spent_usd: 8.5, by_step: [
    { step: 'audio_understanding', model: 'gemini-2.5-flash-lite', events: 3, cost_usd: 1.2 },
  ] }));
  await page.goto('/?view=settings');
  await expect(card(page).getByRole('button', { name: 'Save limit' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});
