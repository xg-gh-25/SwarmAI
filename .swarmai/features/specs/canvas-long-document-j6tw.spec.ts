import { test, expect } from '@playwright/test';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { openRestored } from './chat-helpers';

// The person's own file of about 2 MB: 6,000 list entries under 40 headings, and a last section
// whose words stand nowhere else.
const NAME = 'walk-long-document.md';
const PARTS = 40;
const PER_PART = 150;
const entry = (n: number) =>
  `- **Entry ${n}:** ${'what was decided, and why it holds for everything that comes after it, '.repeat(4)}see [the note][note] and \`file_${n}.ts\`.`;
const DOC = [
  '# A very long document',
  ...Array.from({ length: PARTS }, (_, p) => [
    `## Part ${p + 1}`, `Part ${p + 1} begins with a paragraph of its own.`,
    Array.from({ length: PER_PART }, (_x, i) => entry(p * PER_PART + i + 1)).join('\n'),
  ].join('\n\n')),
  '## Closing section', 'Here stands zanzibar-7431, once.', 'The last paragraph has a wrod to put right.',
  '[note]: https://example.com/note "The note"', '',
].join('\n\n');

test('a file of 2 MB is read, searched and edited like a small one', { tag: '@start:home' }, async ({ page }, info) => {
  const dataDir = process.env.SWARM_DATA_DIR;
  expect(dataDir, 'the app target sets SWARM_DATA_DIR').toBeTruthy();
  const FOLDER = `00 long document ${info.project.name}`;   // a folder of this run's own, first in the list
  const folder = join(dataDir!, 'SwarmWS', 'Knowledge', FOLDER);
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  expect(DOC.length).toBeGreaterThan(1_900_000);
  writeFileSync(join(folder, NAME), DOC);

  await openRestored(page);
  await page.getByTestId('nav-outputs').click();
  await page.getByTestId('outputs-kind-folders').click();
  const files = page.getByTestId('outputs-folders');
  await files.getByText(FOLDER, { exact: true }).click();
  await files.getByText(NAME, { exact: true }).click();

  // rendered: headings and links, no text of the source
  const preview = page.getByTestId('markdown-preview-box');
  await expect(preview.getByRole('heading', { name: 'A very long document' })).toBeInViewport({ ratio: 1 });
  await expect(preview.getByRole('heading', { name: 'Part 1', exact: true })).toBeInViewport({ ratio: 1 });
  await expect(preview.getByText('**Entry 1:**')).toHaveCount(0);
  await expect(preview.getByText('Entry 1:', { exact: true })).toBeInViewport({ ratio: 1 });
  await expect(preview.getByText('the note').first()).toHaveAttribute('title', 'https://example.com/note');

  // select all is the whole document and nothing round it, though little of it is on the page;
  // what is copied is read by pasting it where nothing takes it
  const pasted = async () => {
    await page.evaluate(() => {
      document.addEventListener('paste', (e) => {
        const data = e.clipboardData!;
        (window as { walked?: unknown }).walked = { text: data.getData('text/plain'), html: data.getData('text/html') };
        e.preventDefault();
        e.stopImmediatePropagation();
      }, { capture: true, once: true });
    });
    await page.getByTestId('chat-input').focus();
    await page.keyboard.press('ControlOrMeta+v');
    await page.waitForFunction(() => (window as { walked?: unknown }).walked);
    return page.evaluate(() => (window as unknown as { walked: { text: string; html: string } }).walked);
  };
  await expect(page.getByTestId('long-markdown')).toHaveAttribute('data-read', 'all', { timeout: 20_000 });
  await preview.getByRole('heading', { name: 'A very long document' }).click();
  await page.keyboard.press('ControlOrMeta+a');
  const selected = await page.evaluate(() => getSelection()!.toString());
  expect(selected).toContain('Entry 1:');
  expect(selected).not.toContain(NAME);
  await page.keyboard.press('ControlOrMeta+c');
  const { text, html } = await pasted();
  expect(text).toMatch(/^A very long document\nPart 1\nPart 1 begins with a paragraph of its own\.\n\nEntry 1: what was decided/);
  expect(text).toMatch(/\nClosing section\nHere stands zanzibar-7431, once\.\n\nThe last paragraph has a wrod to put right\.$/);
  expect(text.match(/^Entry \d+:/gm)).toHaveLength(PARTS * PER_PART);
  expect(html.match(/<h2/g)).toHaveLength(PARTS + 1);
  expect(html).toContain('<strong>Entry 6000:</strong>');
  // a click ends it
  await preview.getByRole('heading', { name: 'A very long document' }).click();
  expect(await page.evaluate(() => getSelection()!.toString())).toBe('');

  // the outline has the headings of the whole file, and goes to the last
  await page.getByRole('button', { name: 'Outline', exact: true }).click();
  const outline = page.getByRole('listbox', { name: 'Headings in this document' });
  await expect(outline.getByRole('option')).toHaveCount(PARTS + 2);
  await outline.getByRole('option', { name: /Closing section/ }).click();
  const closing = preview.getByRole('heading', { name: 'Closing section' });
  await expect(closing).toBeInViewport({ ratio: 1 });

  // find: a word at the end, then one in the middle, which is not on the page yet
  await page.keyboard.press('ControlOrMeta+f');
  const bar = page.getByTestId('search-bar');
  const field = bar.getByRole('textbox');
  await expect(field).toBeFocused();
  await field.fill('zanzibar-7431');
  await expect(bar.getByRole('status')).toHaveText('1 of 1');
  await expect(preview.getByText('Here stands zanzibar-7431, once.')).toBeInViewport({ ratio: 1 });
  await field.fill('entry 3210:');
  await expect(bar.getByRole('status')).toHaveText('1 of 1');
  await expect(preview.getByText('Entry 3210:', { exact: true })).toBeInViewport({ ratio: 1 });
  await expect(closing).not.toBeInViewport();

  // an edit at the end writes its own paragraph and nothing else
  await field.fill('wrod');
  const last = preview.getByText('The last paragraph has a wrod to put right.');
  await expect(last).toBeInViewport({ ratio: 1 });
  await field.press('Escape');
  await last.dblclick();
  const box = page.getByTestId('block-edit-input');
  await expect(box).toHaveValue('The last paragraph has a wrod to put right.');
  await box.fill('The last paragraph has a word to put right.');
  await closing.click();   // leaving the box saves
  await expect(preview.getByText('The last paragraph has a word to put right.')).toBeInViewport({ ratio: 1 });
  await expect.poll(() => readFileSync(join(folder, NAME), 'utf8') === DOC.replace('wrod', 'word')).toBe(true);
});
