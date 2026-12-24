import { test, expect, type Page } from '@playwright/test';
import { freshTab, tabList, view } from './chat-helpers';

// A reply that names work by id reads as the names of that work (backend core/ref_names,
// desktop pages/chat/refNames.ts): the scripted model's Bash call keeps the records a real
// dispatch, plan, run and repository leave, and the reply is written with their ids. The
// backend answers every lookup itself.
const SO = 'so_00000000b001';

const tip = (page: Page) => page.getByRole('tooltip');

// The record the scripted call leaves is a dispatch no Hive will ever finish: discard it, so
// the tab that sent it can be closed by the next walk (as plan-card-dag-p4c8 does).
test.afterEach(async ({ request }) => {
  const r = await request.post(`${process.env.VITE_API_URL}/api/swarm-out/runs/${SO}/discard`,
    { data: { note: 'walk cleanup', by: 'person' } });
  const text = await r.text();
  expect(r.ok() || (r.status() === 400 && /closed|settled/.test(text)), `discard: ${r.status()} ${text}`).toBeTruthy();
});

test('ids in a reply read as names, with the id in the tooltip', { tag: '@start:chat' }, async ({ page, request }, info) => {
  test.setTimeout(150_000);
  const lookups: string[][] = [];
  page.on('request', (r) => { if (r.url().endsWith('/api/swarm-out/names') && r.method() === 'POST') lookups.push(r.postDataJSON().ids); });
  const { input } = await freshTab(page);
  await input.fill('name the work [fm:ref-names]');
  await input.press('Enter');
  // the reply comes after the scripted Bash call, so it is the turn's RESULT zone (TurnZones)
  const answer = view(page)('turn-result').last();
  await expect(answer).toContainText('is done', { timeout: 60_000 });
  const chips = answer.getByTestId('ref-name');
  await expect(chips).toHaveCount(5, { timeout: 30_000 });
  const named = (kind: string, mode: string) => answer.locator(`[data-kind="${kind}"][data-mode="${mode}"]`);
  await expect(named('dispatch', 'chip')).toContainText('Fix the signer timeout');
  await expect(named('plan', 'chip')).toContainText('Three part upload cleanup');
  await expect(named('run', 'chip')).toContainText('Retry an upload the network dropped halfway');
  // alone in brackets: the sentence has the name already
  await expect(named('dispatch', 'icon')).not.toContainText('Fix the signer timeout');
  // an unknown id and a command are as written
  await expect(answer).toContainText('Not known here: so_ffffffffffff');
  await expect(answer).toContainText(`swarm_out follow ${SO}`);

  // the keyboard shows the tooltip too (from the plan's chip back to the dispatch's); Escape closes it
  await named('plan', 'chip').focus();
  await page.keyboard.press('Shift+Tab');
  await expect(named('dispatch', 'chip')).toBeFocused();
  await expect(tip(page)).toBeInViewport({ ratio: 1 });
  await expect(tip(page)).toContainText(SO);
  await info.attach('chip', { body: await page.screenshot(), contentType: 'image/png' });
  await page.keyboard.press('Escape');
  await expect(tip(page)).toHaveCount(0);

  // a commit is asked for when it is pointed at, not before
  const commit = answer.getByTestId('ref-commit');
  const sha = (await commit.textContent()) as string;
  expect(lookups.flat()).not.toContain(sha);
  await commit.hover();
  await expect(tip(page)).toContainText('fix(upload): resume from the last part the server kept');
  await expect(tip(page)).toContainText('uploader');
  await expect(tip(page)).toBeInViewport({ ratio: 1 });
  expect(lookups.flat()).toContain(sha);
  await info.attach('commit', { body: await page.screenshot(), contentType: 'image/png' });

  // after a reload the same reply reads the same; the runs answer is kept for 20 s, and the
  // scripted row was written behind the daemon's back, so wait until it lists the dispatch
  await expect.poll(async () => {
    const { runs } = await (await request.get(`${process.env.VITE_API_URL}/api/swarm-out/runs`)).json();
    return (runs as { dispatch_id: string }[]).some((r) => r.dispatch_id === SO);
  }, { timeout: 40_000 }).toBe(true);
  await page.reload();
  const mine = tabList(page).filter({ hasText: 'name the work' }).last();
  await mine.click();
  await expect(chips).toHaveCount(5, { timeout: 30_000 });

  // a dispatch's name opens its big card
  await named('dispatch', 'chip').click();
  const card = page.getByRole('dialog');
  await expect(card).toBeVisible({ timeout: 20_000 });
  await expect(card).toBeInViewport({ ratio: 1 });
  await expect(card).toContainText('Fix the signer timeout');
  await page.keyboard.press('Escape');
  await expect(card).toHaveCount(0);
});
