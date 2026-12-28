/**
 * The run audit's Autonomy Judge state: the worst verdict (any BLOCK → BLOCK, else any WARN
 * → WARN, else PASS; N/A and PENDING not counted), never an average.
 */
import { describe, it, expect } from 'vitest';
import { judgeState } from './judge';

describe('judgeState — the worst verdict, never an average', () => {
  it('all PASS → PASS', () => {
    expect(judgeState(['PASS', 'PASS', 'PASS', 'PASS', 'PASS'])).toBe('PASS');
  });
  it('N/A and PENDING do not count against the run', () => {
    expect(judgeState(['PASS', 'NA', 'PASS', 'PASS', 'PENDING'])).toBe('PASS');
  });
  it('a WARN makes it WARN', () => {
    expect(judgeState(['PASS', 'WARN', 'PASS', 'PASS', 'WARN'])).toBe('WARN');
  });
  it('one BLOCK makes the run BLOCK, whatever else passes', () => {
    expect(judgeState(['PASS', 'BLOCK', 'PASS', 'PASS', 'PASS'])).toBe('BLOCK');
  });
});
