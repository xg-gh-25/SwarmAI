/**
 * liveWords — what a Hive's agent is doing now, in words: its own last line first, a tool
 * call named by what it does, never the raw command.
 */
import { describe, expect, it } from 'vitest';
import { liveWords } from './runNow';

const t = (k: string, o?: Record<string, unknown>) => `${k.split('.').pop()}${o?.file ? `:${o.file}` : ''}`;
const now = (tool: string | null, object: string | null = null, text: string | null = null) => ({ tool, object, text, checked_at: '' });

describe('liveWords', () => {
  it.each([
    [now('Bash', 'cd /home/swarm; timeout 115 "$X" py -m'), 'command'],
    [now('Edit', 'backend/core/x.py'), 'edit:x.py'],
    [now('Read', 'C:\\a\\b.md'), 'read:b.md'],
    [now('Read'), 'tool'],
    [now('Grep', 'foo'), 'search'],
    [now('Task', 'review'), 'agent'],
    [now('mcp__x', 'y'), 'tool'],
    [now('Bash', 'ls', '**Now** the `b.py` tests'), 'Now the b.py tests'],
    [now(null), null],
    [null, null],
  ])('%j', (n, want) => { expect(liveWords(t, n)).toBe(want); });
});
