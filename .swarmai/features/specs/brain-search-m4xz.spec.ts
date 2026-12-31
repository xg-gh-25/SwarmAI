import { test, expect } from '@playwright/test';

// The model is the stand-in: what it writes and chooses is in fixtures/model/scripts
// (tool-search_words.yaml, tool-best_notes.yaml); what is known is about an export button (fixtures/what_swarm_sees).

// the walk ends with the model refused, and the walks after it in this state talk to the same one
test.afterEach(async ({ request }) => { await request.post(`${process.env.ANTHROPIC_BEDROCK_BASE_URL}/fm/allow`); });

test('a search in Chinese finds the English entry, and nothing that stands moves', { tag: '@start:known' }, async ({ page, request }) => {
  await page.goto('/');
  await page.getByTestId('nav-brain').click();
  const panel = page.getByRole('region', { name: 'Brain' });
  const search = panel.getByTestId('brain-search');
  const fits = panel.getByTestId('brain-fits');
  const byWords = panel.getByTestId('brain-hits').getByTestId('brain-entry');
  const top = async () => (await byWords.first().boundingBox())!.y;

  // the entry with a typed word stands at once, and is opened while the rest is looked for
  await search.fill('导出按钮 jump');
  await expect(byWords.first()).toContainText('Move the file tree above the export button');
  await expect(fits).toContainText('Looking for what you mean');
  await byWords.first().getByRole('button').first().click();
  const before = await top();

  // what answers it comes above it: it did not move, and it is still open
  await expect(fits.getByTestId('brain-entry')).toHaveCount(1);
  await expect(fits).toContainText('The export button and the file tree');
  expect(await top()).toBe(before);
  await expect(byWords.first().getByTestId('entry-doc')).toBeVisible();
  await fits.getByTestId('brain-entry').getByRole('button').first().click();
  await expect(fits).toContainText('it remembers the last one');

  // the model cannot be reached: the entries of the words stay, no error
  await request.post(`${process.env.ANTHROPIC_BEDROCK_BASE_URL}/fm/refuse`);
  await search.fill('文件树在哪里 jump');
  await expect(fits).toContainText('Looking for what you mean');
  const stood = await top();
  await expect(fits).toContainText('The entries below, which have the words you typed.');
  await expect(byWords.first()).toContainText('Move the file tree above the export button');
  expect(await top()).toBe(stood);
  await expect(panel.getByRole('alert')).toHaveCount(0);
});
