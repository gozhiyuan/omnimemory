import { expect, Page, Route, test } from '@playwright/test';

const API = 'http://127.0.0.1:8000';
const itemId = '55555555-5555-4555-8555-555555555555';
const contextId = '66666666-6666-4666-8666-666666666666';
const headers = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, PUT, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
};
const respond = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', headers, body: JSON.stringify(body) });

// The browser runs in another zone, so only the user's home zone setting can produce these offsets.
test.use({ timezoneId: 'Asia/Shanghai' });

const handle = (page: Page, pattern: string | RegExp, handler: (route: Route) => unknown) =>
  page.route(pattern, (route) => (route.request().method() === 'OPTIONS' ? respond(route, {}) : handler(route)));

/** One photo, owned by the viewer unless `shared`, on whichever day the page shows. */
const timelineWithPhoto = async (page: Page, { shared = false } = {}) => {
  const item = (day: string) => ({
    id: itemId, item_type: 'photo', captured_at: `${day}T12:00:00Z`, processed: true,
    processing_status: 'completed', storage_key: 'k1', download_url: null,
  });
  // The page asks for the days it shows; answering with its own end date keeps the
  // photo visible whatever the browser's clock and zone say "today" is.
  const shownDay = (url: string) => new URL(url).searchParams.get('end_date') ?? new Date().toISOString().slice(0, 10);
  const state = {
    detail: {
      ...item('2026-11-29'), content_type: 'image/jpeg', original_filename: 'beach.jpg', caption: null, poster_url: null,
      transcript_text: null, transcript_segments: [], can_edit: !shared, event_time_source: 'exif',
      contexts: [{
        id: contextId, context_type: 'activity_context', title: 'Beach', summary: 'At the beach',
        keywords: ['beach'], entities: [], location: {}, processor_versions: {}, edited: false, editable: !shared,
      }],
    } as any,
    patches: [] as { url: string; body: any }[],
  };
  await handle(page, `${API}/**`, (route) => respond(route, route.request().url().includes('/items')
    ? { items: [item(shownDay(route.request().url()))], total: 1 } : {}));
  await handle(page, `${API}/settings`, (route) =>
    respond(route, { settings: { preferences: { timezone: 'America/Los_Angeles' } } }));
  await handle(page, /\/timeline\/?\?/, (route) => {
    const day = shownDay(route.request().url());
    return respond(route, [{ date: day, item_count: 1, items: [item(day)], episodes: [] }]);
  });
  await handle(page, `${API}/timeline/items/${itemId}`, (route) => {
    if (route.request().method() === 'PATCH') {
      const body = route.request().postDataJSON();
      state.patches.push({ url: route.request().url(), body });
      state.detail = { ...state.detail, captured_at: new Date(body.event_time).toISOString(), event_time_source: 'manual' };
      return respond(route, { id: itemId, status: 'corrected' });
    }
    return respond(route, state.detail);
  });
  await handle(page, `${API}/timeline/contexts/${contextId}`, (route) => {
    const body = route.request().postDataJSON();
    state.patches.push({ url: route.request().url(), body });
    state.detail = { ...state.detail, contexts: [{ ...state.detail.contexts[0], ...body, edited: true }] };
    return respond(route, { id: contextId, status: 'corrected' });
  });
  return state;
};

const openPhoto = async (page: Page) => {
  await page.goto(`/?view=timeline`);
  await page.getByRole('button', { name: /1 memory$/ }).click();
  await page.getByRole('button', { name: /beach\.jpg|photo/i }).first().click();
  await expect(page.getByText("At the beach")).toBeVisible({ timeout: 10_000 });
};

for (const [day, expected] of [
  ['2026-11-01T23:30', '2026-11-01T23:30:00-08:00'], // the day daylight saving time ends
  ['2026-03-08T23:30', '2026-03-08T23:30:00-07:00'], // the day it starts
  ['2026-07-04T00:15', '2026-07-04T00:15:00-07:00'], // just after midnight
  ['2026-11-01T01:30', '2026-11-01T01:30:00-08:00'], // preserve the source offset in a repeated hour
]) {
  test(`the owner fixes when a photo was taken (${day} in Los Angeles)`, async ({ page }) => {
    const state = await timelineWithPhoto(page);
    await openPhoto(page);
    await page.getByRole('button', { name: 'Fix time' }).click();
    await page.getByLabel('When it happened').fill(day);
    await page.getByRole('button', { name: 'Save time' }).click();
    // The typed wall time is sent with the home zone's offset on that date, not the browser's.
    await expect.poll(() => state.patches.map((p) => p.body.event_time)).toEqual([expected]);
    await expect(page.getByText('Corrected by you')).toBeVisible();
  });
}

test('the owner cannot save a time skipped by daylight saving', async ({ page }) => {
  const state = await timelineWithPhoto(page);
  await openPhoto(page);
  await page.getByRole('button', { name: 'Fix time' }).click();
  await page.getByLabel('When it happened').fill('2026-03-08T02:30');
  await page.getByRole('button', { name: 'Save time' }).click();
  await expect(page.getByRole('alert')).toHaveText('This time does not exist in the selected time zone.');
  expect(state.patches).toEqual([]);
});

test('the owner corrects a description and sees it marked as theirs', async ({ page }) => {
  const state = await timelineWithPhoto(page);
  await openPhoto(page);
  await page.getByRole('button', { name: 'Correct “Beach”' }).click();
  await page.getByLabel('Title').fill('Ocean Beach');
  await page.getByLabel('Description').fill('Mia found a crab at Ocean Beach');
  await page.getByLabel('Keywords (comma separated)').fill('beach, crab，Mia, beach');
  await page.getByRole('button', { name: 'Save correction' }).click();
  await expect.poll(() => state.patches.at(-1)?.body).toEqual({
    title: 'Ocean Beach', summary: 'Mia found a crab at Ocean Beach', keywords: ['beach', 'crab', 'Mia'],
  });
  await expect(page.getByText('Mia found a crab at Ocean Beach')).toBeVisible();
  await expect(page.getByTestId('context-card').getByText('Corrected by you')).toBeVisible();
});

test('a photo shared by a household member is read-only', async ({ page }) => {
  await timelineWithPhoto(page, { shared: true });
  await openPhoto(page);
  await expect(page.getByRole('button', { name: 'Fix time' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^Correct “/ })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0);
});

test('people: add with other names, refuse a name already used, edit, remove', async ({ page }) => {
  let people: any[] = [];
  const posts: any[] = [];
  await handle(page, `${API}/**`, (route) => respond(route, route.request().url().includes('/jobs') ? { jobs: [] } : {}));
  await handle(page, `${API}/settings`, (route) => respond(route, { settings: {} }));
  await handle(page, `${API}/settings/ai-budget`, (route) => respond(route, {
    month_start: '2026-11-01T00:00:00Z', budget_usd: null, spent_usd: 0, paused: false, paused_items: 0, by_step: [],
  }));
  await handle(page, `${API}/memory/people`, (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      posts.push(body);
      const names = people.flatMap((p) => [p.label, ...p.aliases]).map((n) => n.toLowerCase());
      const clash = [body.label, ...body.aliases].filter((n: string) => names.includes(n.toLowerCase()));
      if (clash.length) return respond(route, { detail: `Already used for another person: ${clash.join(', ')}` }, 409);
      const person = { person_id: `p${people.length + 1}`, external_ref: null, ...body };
      people.push(person);
      return respond(route, person);
    }
    return respond(route, { people });
  });
  await handle(page, /\/memory\/people\/p\d+$/, (route) => {
    const id = route.request().url().split('/').pop();
    if (route.request().method() === 'DELETE') {
      people = people.filter((p) => p.person_id !== id);
      return respond(route, { people });
    }
    const body = route.request().postDataJSON();
    people = people.map((p) => (p.person_id === id ? { ...p, ...body } : p));
    return respond(route, people.find((p) => p.person_id === id));
  });

  await page.goto('/?view=settings');
  const card = page.getByRole('region', { name: 'People' });
  await expect(card.getByText('No people added yet.')).toBeVisible();

  await card.getByLabel('Name', { exact: true }).fill('Mom');
  await card.getByLabel('Other names (comma separated)').fill('妈妈, Mama');
  await card.getByRole('button', { name: 'Add person' }).click();
  await expect(card.getByText('Also: 妈妈, Mama')).toBeVisible();
  expect(posts[0]).toEqual({ label: 'Mom', aliases: ['妈妈', 'Mama'], note: null });

  // Another person cannot take a name already used: the server's reason is shown, not raw JSON.
  await card.getByLabel('Name', { exact: true }).fill('Grandma');
  await card.getByLabel('Other names (comma separated)').fill('mama');
  await card.getByRole('button', { name: 'Add person' }).click();
  await expect(card.getByRole('alert')).toHaveText('Already used for another person: mama');

  const mom = card.getByRole('listitem', { name: 'Mom' });
  await mom.getByRole('button', { name: 'Edit' }).click();
  await mom.getByLabel('Note').fill('Lives in Shanghai');
  await mom.getByRole('button', { name: 'Save' }).click();
  await expect(card.getByText('Lives in Shanghai')).toBeVisible();

  page.once('dialog', (dialog) => dialog.accept());
  await card.getByRole('listitem', { name: 'Mom' }).getByRole('button', { name: 'Remove' }).click();
  await expect(card.getByText('No people added yet.')).toBeVisible();
});
