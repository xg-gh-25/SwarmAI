import { expect, type APIRequestContext, type Page } from '@playwright/test';

/** The Social Bot's own page, from the start of the app. */
export async function openSocial(page: Page) {
  await page.goto('/');
  await page.getByTestId('nav-bots').click();
  await page.getByTestId('bots-item-social').click();
  const work = page.getByTestId('bots-work');
  await expect(work.getByTestId('bot-title')).toBeVisible();
  return work;
}

/** What a press opened in the person's own browser: the platform's address, which the walk's stand-in
 *  received in its place (fixtures/publish_bot/serve.py). */
export async function opened(page: Page, press: () => Promise<void>): Promise<URL> {
  const [tab] = await Promise.all([page.context().waitForEvent('page'), press()]);
  await tab.waitForURL(/\/opened\//);
  const of = new URL(tab.url()).searchParams.get('of') ?? '';
  await tab.close();
  return new URL(of);
}

/** The person's hands in the window Swarm fills in (fixtures/publish_bot/stand_in.py). */
export const inTheWindow = (request: APIRequestContext) => {
  const at = process.env.PLATFORM_URL ?? '';
  return {
    press: async (act: 'tab' | 'publish') => { await request.post(`${at}/fm/do`, { data: { act } }); },
    close: async () => { await request.post(`${at}/fm/close`); },
    form: async () => (await request.get(`${at}/fm/form`)).json() as Promise<Record<string, unknown>>,
  };
};

/** Fill the platform's form with the post of its row, up to "you check it and press publish". */
export async function fillWindow(page: Page, request: APIRequestContext) {
  const work = page.getByTestId('bots-work');
  await work.getByTestId('social-go-xiaohongshu').click();
  await expect(work.getByTestId('publish-step-choose')).toHaveAttribute('data-state', 'now', { timeout: 30_000 });
  await inTheWindow(request).press('tab');
  await expect(work.getByTestId('publish-step-publish')).toHaveAttribute('data-state', 'now', { timeout: 30_000 });
}
