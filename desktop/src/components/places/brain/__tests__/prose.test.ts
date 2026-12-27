import { expect, it } from 'vitest';
import { inALine } from '../Prose';

it('a preview is words: no list marks, table rules or heading signs', () => {
  expect(inALine('- **First** thing\n- [ ] second\n\n## A head\n| A | B |\n|---|---|\n| 1 | `x` |\n3. third - and a dash'))
    .toBe('First thing [ ] second A head A · B 1 · x third - and a dash');
});
