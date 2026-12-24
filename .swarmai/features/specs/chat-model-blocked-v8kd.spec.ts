import { test, expect, type Page } from '@playwright/test';
import { freshTab, view } from './chat-helpers';

const MODEL = process.env.ANTHROPIC_BEDROCK_BASE_URL;

async function refusedMidway(page: Page) {
  const shown = view(page);
  const { input } = await freshTab(page);
  await input.fill('print it [fm:refused-midway]');
  await input.press('Enter');
  const card = shown('model-blocked-card');
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(card).toContainText("The model refuses requests from this network's current location");
  await expect(card).toContainText('Check your VPN or proxy.');
  await expect(shown('model-wait')).toBeVisible({ timeout: 15_000 });
  await expect(shown('model-wait-stop')).toBeVisible();
  await expect(shown('streaming-bee')).toHaveCount(0);
  await expect(card.getByText('API Error: 400')).toBeHidden();   // only under Details
  return { shown, card, panel: page.getByTestId('chat-panel') };
}

test.afterEach(async ({ request }) => { await request.post(`${MODEL}/fm/allow`); });

test('it waits, and goes on once the model accepts requests', { tag: '@start:chat' }, async ({ page, request }) => {
  const { shown, card, panel } = await refusedMidway(page);
  await shown('model-wait-try').click();
  await expect(card).toContainText("Still can't be reached.", { timeout: 60_000 });
  await request.post(`${MODEL}/fm/allow`);
  await shown('model-wait-try').click();
  const answer = panel.getByText('It went on: feature-map-marker').filter({ visible: true });
  await expect(answer).toHaveCount(1, { timeout: 60_000 });
  await expect(card).toHaveCount(0);
  await expect(shown('turn-resumed')).toHaveCount(1);
  await expect(panel.getByText('the model could not be reached from this network').filter({ visible: true })).toHaveCount(0);
  await page.reload();                                 // the record says the same
  await expect(answer).toHaveCount(1, { timeout: 30_000 });
  await expect(card).toHaveCount(0);
});

test('after Stop waiting nothing goes on', { tag: '@start:chat' }, async ({ page, request }) => {
  const { shown, card, panel } = await refusedMidway(page);
  await shown('model-wait-stop').click();
  await expect(shown('model-wait')).toHaveCount(0);
  await expect(shown('continue-button')).toBeVisible();
  await request.post(`${MODEL}/fm/allow`);
  await page.reload();
  await expect(card).toBeVisible({ timeout: 30_000 });
  await expect(shown('model-wait')).toHaveCount(0);
  await expect(panel.getByText('It went on:').filter({ visible: true })).toHaveCount(0);
});
