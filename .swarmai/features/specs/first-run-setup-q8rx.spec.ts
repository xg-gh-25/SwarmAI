import { test, expect } from '@playwright/test';
import { freshTab, openRestored } from './chat-helpers';

test.describe('fresh install', () => {
  // Each run starts as a fresh install: the walk itself finishes the first run, and it
  // runs once per viewport against the same backend.
  test.beforeEach(async ({ request }) => {
    const reset = await request.delete(`${process.env.VITE_API_URL}/api/system/onboarding-complete`);
    expect(reset.ok()).toBeTruthy();
  });

  // @small: in the small window one of the three starter cards was once cut off
  test('setup wizard, then Configure later, then three ways to start', { tag: '@small' }, async ({ page }) => {
    await page.goto('/');
    await expect(page.getByText('Connect your AWS account')).toBeVisible();
    // The sign-in cards follow the machine: ADA and AWS SSO where Amazon's internal tools are
    // installed (ada on PATH), AWS login and AWS SSO elsewhere (a Hive, a fresh machine). Once
    // detection is done, the wizard's own Switch shows the internal set, so the walk checks the
    // same cards on every machine.
    await expect(page.getByTestId('connect-detecting')).toBeHidden();
    if (!(await page.getByTestId('connect-method-ada').isVisible())) {
      await expect(page.getByTestId('connect-method-login')).toBeVisible();
      await page.getByTestId('connect-ctx-switch').click();
    }
    await expect(page.getByTestId('connect-method-ada')).toBeVisible();
    await expect(page.getByTestId('connect-method-sso')).toBeVisible();
    await page.getByTestId('connect-later').click();
    const input = page.getByTestId('chat-input');
    await expect(input).toBeVisible();

    // The empty chat offers someone new three ways to start, whole in the window with the
    // input under them, while the banner stays the one thing to do about the account.
    await expect(page.getByTestId('credential-banner')).toBeVisible();
    for (const id of ['project', 'document', 'todo']) {
      await expect(page.getByTestId(`welcome-starter-${id}`)).toBeInViewport({ ratio: 1 });
    }
    await expect(input).toBeInViewport({ ratio: 1 });
    // From the keyboard: the sentence goes into the input, focused, and nothing is sent.
    await page.getByTestId('welcome-starter-project').press('Enter');
    await expect(input).toHaveValue(/^Look at the project in this folder .*: $/);
    await expect(input).toBeFocused();
    await expect(page.getByTestId('welcome-starters')).toBeVisible();   // a sent message replaces this screen
    // The person's own words go on from there, and another starter keeps them.
    await page.keyboard.type('~/code/app');
    await page.getByTestId('welcome-starter-document').click();
    await expect(input).toHaveValue(/: ~\/code\/app\n\nRead this .*: $/);
    await input.fill('');
  });
});

test('from the 5th chat on, the empty chat is the calm screen', { tag: '@start:home' }, async ({ page }) => {
  let chats = 4;
  await page.route((url) => url.pathname.endsWith('/chat/sessions'), (route) => route.fulfill({
    json: Array.from({ length: chats }, (_, i) => ({ id: `past-${i}`, agent_id: 'default', title: `Past chat ${i}`,
      created_at: '2026-01-01T09:00:00', last_accessed_at: '2026-01-01T09:00:00', work_dir: null })),
  }));
  await freshTab(page);
  await expect(page.getByTestId('welcome-starters')).toBeVisible();
  chats = 5;
  await openRestored(page);
  // the Needs you card has landed (its placeholder has no text), with or without an item,
  // and the page holds the five chats (All Chats lists them from the same data)
  await expect(page.getByTestId('welcome-needs')).toContainText('Needs you');
  await page.getByTestId('nav-chats').click();
  await expect(page.getByTestId('chat-name').filter({ hasText: 'Past chat 4' })).toBeVisible();
  await expect(page.getByTestId('welcome-starters')).toHaveCount(0);
});
