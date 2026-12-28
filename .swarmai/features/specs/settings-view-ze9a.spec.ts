import { test, expect } from '@playwright/test';

test('opens with its pages, Escape closes', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-settings').click();
  const panel = page.getByRole('region', { name: 'Settings' });
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  const pages = panel.getByTestId('settings-rail');
  // a page's name, then what is true there now
  for (const name of ['Everyday', 'Who may do what', 'Channels', 'Account and model', 'Capabilities', 'Quality', 'Usage', 'This app']) {
    await expect(pages.getByRole('button', { name: new RegExp(`^${name}(,|$)`) })).toBeVisible();
  }
  await page.getByTestId('settings-page-app').click();
  await expect(page.getByTestId('settings-page-app')).toHaveAttribute('aria-current', 'page');
  await expect(panel.getByTestId('hourly-backup')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(panel).toBeHidden();
});

test('a change is saved when it is made, and an older link opens the part it names', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-settings').click();
  const local = page.getByTestId('voice-engine-pick-sensevoice');
  await expect(local).toBeEnabled();
  await local.click();
  await expect(page.getByTestId('voice-engine-saved')).toHaveText('Saved');
  await expect(local).toHaveAttribute('aria-pressed', 'true');
  await page.getByTestId('voice-engine-pick-transcribe').click();
  await expect(page.getByTestId('voice-engine-pick-transcribe')).toHaveAttribute('aria-pressed', 'true');
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('swarm:open-settings', { detail: { tab: 'about' } })));
  await expect(page.getByTestId('settings-page-app')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('app-version')).toBeInViewport({ ratio: 1 });
});
