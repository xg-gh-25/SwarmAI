import { expect, type APIRequestContext, type Page } from '@playwright/test';

/** The publishing Bot's own page, from the start of the app. */
export async function openPublisher(page: Page) {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-xiaohongshu').click();
  const work = page.getByTestId('bots-work');
  await expect(work.getByTestId('bot-title')).toBeVisible();
  return work;
}

/** The person's hands in the platform's window (fixtures/publish_bot/stand_in.py). */
export const inTheWindow = (request: APIRequestContext) => {
  const at = process.env.PLATFORM_URL ?? '';
  return {
    press: async (act: 'tab' | 'publish') => { await request.post(`${at}/fm/do`, { data: { act } }); },
    close: async () => { await request.post(`${at}/fm/close`); },
    form: async () => (await request.get(`${at}/fm/form`)).json() as Promise<Record<string, unknown>>,
  };
};

/** Upload the note on the page up to "you check it and press publish". */
export async function fillWindow(page: Page, request: APIRequestContext) {
  const work = page.getByTestId('bots-work');
  await work.getByTestId('publish-upload').click();
  await expect(work.getByTestId('publish-step-choose')).toHaveAttribute('data-state', 'now', { timeout: 30_000 });
  await inTheWindow(request).press('tab');
  await expect(work.getByTestId('publish-step-publish')).toHaveAttribute('data-state', 'now', { timeout: 30_000 });
}
