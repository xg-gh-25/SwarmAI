import { test, expect } from '@playwright/test';
import { freshTab, openRestored, view } from './chat-helpers';

// A reply with a thought: the thought is shown with the answer, and the next turn (which
// sends the earlier thought back to the model) still gets its answer.
test('a thought, its answer, and the turn after', { tag: '@start:chat' }, async ({ page }) => {
  const shown = view(page);
  const { input, tabs } = await freshTab(page);
  await input.fill('think first [fm:think]');
  await input.press('Enter');
  await expect(shown('turn-answer').last()).toContainText('Here is the answer after thinking.', { timeout: 60_000 });
  await expect(shown('streaming-bee')).toHaveCount(0, { timeout: 30_000 });
  // it says that it thought, not what: the words open on a click
  await expect(page.getByTestId('chat-panel')).not.toContainText('First read what is asked');
  const group = shown('thinking-toggle').last();
  await expect(group).toHaveAttribute('aria-expanded', 'false', { timeout: 30_000 });
  await expect(group).toContainText(/Thought for \d+ s/);
  const said = await group.textContent();
  await openRestored(page);                                // the time is stored with the thought
  await expect(group).toHaveText(said!, { timeout: 30_000 });
  await group.click();
  const thought = shown('thought').last();
  await expect(thought).toBeVisible();
  const toggle = thought.getByTestId('thought-toggle');
  if (await toggle.count()) await toggle.click();
  await expect(thought).toContainText('First read what is asked');
  await input.fill('and then [fm:hello]');
  await input.press('Enter');
  await expect(shown('turn-answer').last()).toContainText('Hello from the scripted model.', { timeout: 60_000 });
  await expect(shown('streaming-bee')).toHaveCount(0, { timeout: 30_000 });   // closing a working tab asks first
  const same = tabs.filter({ hasText: 'think first [fm:think]' });   // an earlier walk's tab may share the title
  const n = await same.count();
  await same.last().getByRole('button', { name: /^Close / }).click();
  await expect(same).toHaveCount(n - 1);
});
